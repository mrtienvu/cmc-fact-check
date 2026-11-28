"""Fetch step: claim → Observation, using the CMC client, resolver and timing plans (I/O).

The counterpart of the pure checkers. It never decides a verdict: it only gathers CMC values
and evidence. Plan errors, rate limits and outages (5xx, network) are answered from a snapshot
of the date when one exists, else `unavailable` = plan / rate_limited / cmc_unavailable. Claims
that need no data make no calls.
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from receipts.check.checkers import CMC_INDEX_NAMES, Observation, Point, RwaToken
from receipts.cmc.client import (
    ATH_PERF,
    NO_ATH_PLANS,
    CmcClient,
    CmcDown,
    CmcError,
    CmcResponse,
    PlanError,
    RateLimited,
)
from receipts.models import CantCheckReason, Claim, Evidence
from receipts.resolve import timing
from receipts.resolve.entities import (
    WELL_KNOWN_COINS,
    EntityResolver,
    Resolved,
    coin_symbol,
    rwa_symbol,
)
from receipts.store import db

# A malformed CMC response (missing field, wrong shape, non-numeric value) is "no data",
# never an exception (review B2).
MALFORMED = (KeyError, TypeError, ValueError, AttributeError, IndexError, ArithmeticError)
NO_FETCH = {"forecast", "other"}
QUOTES_LATEST = "/v3/cryptocurrency/quotes/latest"
QUOTES_HIST = "/v3/cryptocurrency/quotes/historical"
GLOBAL_LATEST = "/v1/global-metrics/quotes/latest"
GLOBAL_HIST = "/v1/global-metrics/quotes/historical"
FNG_LATEST = "/v3/fear-and-greed/latest"
FNG_HIST = "/v3/fear-and-greed/historical"
FNG_MAX_LIMIT = 500  # [probe] limit=500 works; F&G history has no 12-month plan limit
ALT_LATEST = "/v1/altcoin-season-index/latest"
ALT_HIST = "/v1/altcoin-season-index/historical"
ALT_TIMEFRAMES = ((7, "7d"), (30, "30d"), (90, "90d"))  # the only history the API offers
RWA_LATEST = "/v5/real-world-assets/quotes/latest"
RWA_HIST = "/v5/real-world-assets/quotes/historical"


def _dec(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _usd(quote: Any) -> dict[str, Any]:
    if isinstance(quote, list):
        return next((q for q in quote if q.get("symbol") == "USD"), {})
    usd = quote.get("USD") if isinstance(quote, dict) else None
    return usd if isinstance(usd, dict) else {}


def _ts_day(ts: Any) -> date:
    """F&G uses Unix-seconds strings [probe]; other series use ISO strings."""
    text = str(ts)
    if text.isdigit():
        return datetime.fromtimestamp(int(text), UTC).date()
    return datetime.fromisoformat(text.replace("Z", "+00:00")).date()


def _rwa_rows(data: Any) -> list[dict[str, Any]]:
    rows = data.get("rwa_assets") if isinstance(data, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _snapshot_value(claim: Claim, data: dict[str, Any]) -> Decimal | None:
    """The claim's number inside a snapshot's data (the job's payload shapes)."""
    if claim.type in ("price", "mcap", "change"):
        field = {"price": "price", "mcap": "market_cap"}.get(
            claim.type, f"percent_change_{claim.window or '24h'}"
        )
        return _dec(data.get("usd", {}).get(field))
    if claim.type == "total_mcap":
        return _dec(_usd(data.get("quote")).get("total_market_cap"))
    if claim.type == "btc_dominance":
        return _dec(data.get("btc_dominance"))
    if claim.type == "fear_greed":
        return _dec(data.get("value"))
    if claim.type == "rank":
        return _dec(data.get("cmc_rank"))
    return _dec(data.get("average_tokenized_price"))


def _snapshot_evidence(row: dict[str, Any]) -> Evidence:
    """The original call's evidence, marked as served from a snapshot (0 credits now)."""
    return Evidence(**(row["payload"]["evidence"] | {"served_from": "snapshot", "credits": 0}))


class _Unavailable(Exception):
    def __init__(self, reason: CantCheckReason) -> None:
        self.reason = reason


class Fetcher:
    """Builds Observations for one check; the client's cache de-duplicates repeated calls."""

    def __init__(
        self,
        client: CmcClient,
        resolver: EntityResolver | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        self.client = client
        self.resolver = resolver or EntityResolver(client)
        self.conn = conn  # snapshots: the fallback when CMC is blocked or down

    async def observe(self, claim: Claim, day: date, today: date) -> Observation:
        """CMC data for one claim at day D (never raises)."""
        evidence: list[Evidence] = []
        if claim.type in NO_FETCH or (
            claim.type == "fear_greed"
            and claim.index_source is not None
            and claim.index_source.strip().lower() not in CMC_INDEX_NAMES
        ):
            return Observation()
        try:
            try:
                obs = await self._observe(claim, day, today, evidence)
            except _Unavailable as exc:
                if exc.reason == "plan":
                    return await self._fallback(claim, day, today, evidence)
                return Observation(evidence=evidence, unavailable=exc.reason)
            except RateLimited:
                return await self._fallback(claim, day, today, evidence, "rate_limited")
            except PlanError:
                return await self._fallback(claim, day, today, evidence)
            except CmcDown:  # outages use snapshots too (Tien, 2026-11-27)
                return await self._fallback(claim, day, today, evidence, "cmc_unavailable")
            except CmcError:
                return Observation(evidence=evidence, unavailable="no_data")
        except MALFORMED:
            return Observation(evidence=evidence, unavailable="no_data")
        return replace(obs, evidence=evidence)

    async def _get(
        self, evidence: list[Evidence], path: str, params: dict[str, str] | None = None
    ) -> Any:
        resp: CmcResponse = await self.client.get(path, params)
        evidence.append(resp.evidence)
        return resp.data

    async def _observe(
        self, claim: Claim, day: date, today: date, evidence: list[Evidence]
    ) -> Observation:
        if claim.type in ("price", "mcap", "change"):
            return await self._coin(claim, day, today, evidence)
        if claim.type == "fear_greed":
            return await self._fear_greed(day, today, evidence)
        if claim.type in ("rwa_avg_price", "rwa_premium"):
            return await self._rwa(claim, day, today, evidence)
        if claim.type == "rank":
            return await self._rank(claim, day, today, evidence)
        if claim.type == "altseason":
            return await self._altseason(day, today, evidence)
        if claim.type == "ath":
            return await self._ath(claim, evidence)
        return await self._global(claim, day, today, evidence)

    async def _rank(
        self, claim: Claim, day: date, today: date, evidence: list[Evidence]
    ) -> Observation:
        """Today: `cmc_rank` from quotes/latest. Past: historical quotes carry no rank
        [probe], so only snapshots can answer (no credit spent); else no_data."""
        if claim.subject is None or day > today:
            raise _Unavailable("unknown_subject" if claim.subject is None else "no_data")
        if day != today:
            found = await self._from_snapshots(claim, day, today) if self.conn else None
            if found is None:
                raise _Unavailable("no_data")
            evidence.extend(found.evidence)
            return found
        coin = await self._coin_of(claim.subject, evidence)
        latest = await self._get(evidence, QUOTES_LATEST, {"id": str(coin.id)})
        item: dict[str, Any] = next(
            (x for x in latest or [] if str(x.get("id")) == str(coin.id)), {}
        )
        rank = _dec(item.get("cmc_rank"))
        if rank is None:
            raise _Unavailable("no_data")
        return Observation(
            points=[Point(str(item.get("last_updated") or ""), rank)], note=coin.note
        )

    async def _ath(self, claim: Claim, evidence: list[Evidence]) -> Observation:
        """All-time high as of now (price-performance-stats, all_time). On a plan known to lack
        the endpoint (Basic, Builder) no call is made: the reason is `plan` straight away."""
        if await self.client.plan() in NO_ATH_PLANS:
            raise _Unavailable("plan")
        if claim.subject is None:
            raise _Unavailable("unknown_subject")
        coin = await self._coin_of(claim.subject, evidence)
        data = await self._get(evidence, ATH_PERF, {"id": str(coin.id)}) or {}
        item = data.get(str(coin.id)) or {}
        usd = item.get("periods", {}).get("all_time", {}).get("quote", {}).get("USD", {})
        high, ts = _dec(usd.get("high")), usd.get("high_timestamp")
        if high is None or not isinstance(ts, str):
            raise _Unavailable("no_data")
        return Observation(points=[Point(ts, high)], note=coin.note)

    async def _altseason(self, day: date, today: date, evidence: list[Evidence]) -> Observation:
        """Today: latest. Past: the daily D and D+1 00:00 points from the shortest timeframe
        (7d/30d/90d) that covers D; older than that, or a future D → no_data."""
        age = (today - day).days
        timeframe = next((tf for days, tf in ALT_TIMEFRAMES if 0 < age < days), None)
        if age < 0 or (age > 0 and timeframe is None):
            raise _Unavailable("no_data")  # decided before any credit is spent
        latest = await self._get(evidence, ALT_LATEST) or {}
        now = _dec(latest.get("altcoin_index"))
        if timeframe is None:  # today
            if now is None:
                raise _Unavailable("no_data")
            return Observation(points=[Point(str(latest.get("snapshot_time") or ""), now)])
        data = await self._get(evidence, ALT_HIST, {"timeframe": timeframe}) or {}
        wanted = {day, date.fromordinal(day.toordinal() + 1)}
        points = [
            Point(q["timestamp"], v)
            for q in data.get("points", [])
            if _ts_day(q.get("timestamp")) in wanted
            and (v := _dec(q.get("altcoin_index"))) is not None
        ]
        return Observation(points=points, today=now)

    async def _coin(
        self, claim: Claim, day: date, today: date, evidence: list[Evidence]
    ) -> Observation:
        if claim.subject is None:
            raise _Unavailable("unknown_subject")
        coin = await self._coin_of(claim.subject, evidence)
        obs = await self._coin_at(claim, str(coin.id), day, today, evidence)
        return replace(obs, note=coin.note)

    async def _coin_of(self, subject: str, evidence: list[Evidence]) -> Resolved:
        """The CMC coin for a subject (its map call joins the evidence), or unknown_subject."""
        coin = await self.resolver.coin(subject)
        evidence.extend(e for e in [self.resolver.last_evidence] if e is not None)
        if coin is None:
            raise _Unavailable("unknown_subject")
        if coin.symbol.upper() in WELL_KNOWN_COINS:  # "BTC" means Bitcoin: no note
            return replace(coin, note=None)
        return coin

    async def _coin_at(
        self, claim: Claim, cid: str, day: date, today: date, evidence: list[Evidence]
    ) -> Observation:
        early = (
            timing.change_plan(day, claim.window or "24h", today)
            if claim.type == "change"
            else timing.day_plan(day, today)
        )
        if early.mode != "latest":
            self._query(early)  # future / beyond lookback: stop before spending a credit
        latest = await self._get(evidence, QUOTES_LATEST, {"id": cid})
        item = next((x for x in latest or [] if str(x.get("id")) == cid), None)
        usd = _usd(item.get("quote")) if item else {}
        if claim.type == "change":
            return await self._change(claim, cid, day, today, usd, evidence)
        field = "price" if claim.type == "price" else "market_cap"
        now = _dec(usd.get(field))
        plan = timing.day_plan(day, today)
        if plan.mode == "latest":
            if now is None:
                raise _Unavailable("no_data")
            return Observation(points=[Point(str(usd.get("last_updated") or ""), now)])
        try:
            points = await self._day_points(cid, field, plan, evidence)
        except RateLimited:
            raise
        except PlanError:
            if plan.mode != "hourly":
                raise
            # the edge of the intraday window ("1 month") can refuse a day the daily points
            # D and D+1 00:00 still answer (rule A's daily form)
            plan = timing.day_plan(day, today, hourly=False)
            points = await self._day_points(cid, field, plan, evidence)
        if not points and plan.mode == "hourly" and field == "market_cap":
            # hourly quotes may lack market_cap (T1.22): use the daily D and D+1 00:00 points
            daily = timing.day_plan(day, today, hourly=False)
            points = await self._day_points(cid, field, daily, evidence)
        return Observation(points=points, today=now)

    async def _day_points(
        self, cid: str, field: str, plan: timing.DayPlan, evidence: list[Evidence]
    ) -> list[Point]:
        query = self._query(plan)
        data = await self._get(evidence, QUOTES_HIST, {"id": cid} | query.params())
        entry = data.get(cid, {}) if isinstance(data, dict) else {}
        entry = entry[0] if isinstance(entry, list) and entry else entry
        quotes = entry.get("quotes", []) if isinstance(entry, dict) else []
        return [
            Point(q["timestamp"], v)
            for q in quotes
            if (v := _dec(_usd(q.get("quote")).get(field))) is not None
            and (plan.mode == "daily" or _ts_day(q["timestamp"]) == plan.day)
        ]

    async def _change(
        self,
        claim: Claim,
        cid: str,
        day: date,
        today: date,
        usd: dict[str, Any],
        evidence: list[Evidence],
    ) -> Observation:
        window = claim.window or "24h"
        now = _dec(usd.get(f"percent_change_{window}"))
        plan = timing.change_plan(day, window, today)
        if plan.mode == "latest":
            return Observation(change=now)
        query = self._query(plan)
        data = await self._get(evidence, QUOTES_HIST, {"id": cid} | query.params())
        entry = data.get(cid, {}) if isinstance(data, dict) else {}
        entry = entry[0] if isinstance(entry, list) and entry else entry
        quotes = entry.get("quotes", []) if isinstance(entry, dict) else []
        by_day: dict[date, Any] = {}
        for q in quotes:  # keep the first (00:00) point of each day
            by_day.setdefault(_ts_day(q["timestamp"]), q)
        windows: list[tuple[Point, Point]] = []
        for end in (day, day.fromordinal(day.toordinal() + 1)):  # ends at D or D+1 00:00
            start = end.fromordinal(end.toordinal() - timing.WINDOW_DAYS[window])
            a, b = by_day.get(start), by_day.get(end)
            pa = _dec(_usd(a.get("quote")).get("price")) if a else None
            pb = _dec(_usd(b.get("quote")).get("price")) if b else None
            if a and b and pa is not None and pb is not None:
                windows.append((Point(a["timestamp"], pa), Point(b["timestamp"], pb)))
        if not windows:
            raise _Unavailable("no_data")
        return Observation(change_windows=windows, today=now)

    async def _global(
        self, claim: Claim, day: date, today: date, evidence: list[Evidence]
    ) -> Observation:
        plan = timing.daily_value_plan(day, today)
        if plan.mode != "latest":
            self._query(plan)  # future / beyond lookback: stop before spending a credit
        latest = await self._get(evidence, GLOBAL_LATEST) or {}
        if claim.type == "total_mcap":
            now = _dec(_usd(latest.get("quote")).get("total_market_cap"))
        else:
            now = _dec(latest.get("btc_dominance"))
        if plan.mode == "latest":
            if now is None:
                raise _Unavailable("no_data")
            return Observation(points=[Point(str(latest.get("last_updated") or ""), now)])
        query = self._query(plan)
        data = await self._get(evidence, GLOBAL_HIST, query.params()) or {}
        points: list[Point] = []
        for q in data.get("quotes", []):
            raw = (
                _usd(q.get("quote")).get("total_market_cap")
                if claim.type == "total_mcap"
                else q.get("btc_dominance")
            )
            value = _dec(raw)
            if value is not None:
                points.append(Point(q["timestamp"], value))
        return Observation(points=points, today=now)

    async def _fear_greed(self, day: date, today: date, evidence: list[Evidence]) -> Observation:
        limit = (today - day).days + 2
        if day > today or limit > FNG_MAX_LIMIT:
            raise _Unavailable("no_data")  # future, or older than the history we can page
        latest = await self._get(evidence, FNG_LATEST) or {}
        now = _dec(latest.get("value"))
        now_label = latest.get("value_classification")
        plan = timing.daily_value_plan(day, today)
        if plan.mode == "latest":
            if now is None:
                raise _Unavailable("no_data")
            return Observation(
                points=[Point(str(latest.get("update_time") or ""), now)], classification=now_label
            )
        rows = await self._get(evidence, FNG_HIST, {"limit": str(limit)}) or []
        row = next((r for r in rows if _ts_day(r.get("timestamp")) == day), None)
        value = _dec(row.get("value")) if row else None
        if row is None or value is None:
            raise _Unavailable("no_data")
        iso = f"{day.isoformat()}T00:00:00Z"
        return Observation(
            points=[Point(iso, value)],
            classification=row.get("value_classification"),
            today=now,
            today_classification=now_label,
        )

    async def _rwa(
        self, claim: Claim, day: date, today: date, evidence: list[Evidence]
    ) -> Observation:
        """Average tokenized price (latest or daily history) and, today, the issuer tokens."""
        if claim.subject is None:
            raise _Unavailable("unknown_subject")
        asset = await self.resolver.rwa(claim.subject)
        evidence.extend(e for e in [self.resolver.last_evidence] if e is not None)
        if asset is None:
            raise _Unavailable("unknown_subject")
        plan = timing.daily_value_plan(day, today, inclusive=True)  # RWA: inclusive start
        if claim.type == "rwa_premium" and plan.mode != "latest":
            raise _Unavailable("no_data")  # RWA history is the average only, no tokens[]
        rid = str(asset.id)
        latest = await self._get(evidence, RWA_LATEST, {"rwa_id": rid}) or {}
        row = next((a for a in _rwa_rows(latest) if str(a.get("rwa_id")) == rid), {})
        now = _dec(row.get("average_tokenized_price"))
        if plan.mode == "latest":
            if now is None:
                raise _Unavailable("no_data")
            tokens = [
                RwaToken(
                    issuer=str(t.get("issuer_name") or ""),
                    symbol=str(t.get("symbol") or ""),
                    name=str(t.get("name") or ""),
                    price=_dec(t.get("price")),
                    volume_24h=_dec(t.get("volume_24h")),
                )
                for t in row.get("tokens") or []
            ]
            point = Point(str(row.get("last_updated") or ""), now)
            return Observation(points=[point], rwa_tokens=tokens)
        query = self._query(plan)
        data = await self._get(evidence, RWA_HIST, {"rwa_id": rid} | query.params()) or {}
        hist = next((a for a in _rwa_rows(data) if str(a.get("rwa_id")) == rid), {})
        points = [
            Point(q["timestamp"], v)
            for q in hist.get("quotes", [])
            if (v := _dec(q.get("average_tokenized_price"))) is not None
        ]
        return Observation(points=points, today=now)

    # ------------------------------------------------------------ snapshot fallback

    async def _fallback(
        self,
        claim: Claim,
        day: date,
        today: date,
        evidence: list[Evidence],
        reason: CantCheckReason = "plan",
    ) -> Observation:
        """Rebuild the observation from snapshots (CLAUDE.md §4.12), else cant_check (reason)."""
        found = await self._from_snapshots(claim, day, today) if self.conn else None
        if found is None:
            return Observation(evidence=evidence, unavailable=reason)
        return replace(found, evidence=evidence + found.evidence)

    async def _snapshot_key(self, claim: Claim) -> tuple[str, str] | None:
        """(kind, subject) of the snapshots for this claim; by symbol if the map is blocked."""
        if claim.subject is not None and claim.type in ("price", "mcap", "change", "rank", "ath"):
            kind = "ath" if claim.type == "ath" else "coin"  # ATH has its own snapshots (T2.10c)
            try:
                coin = await self.resolver.coin(claim.subject)
            except CmcError:
                return self._by_symbol(kind, coin_symbol(claim.subject))
            return None if coin is None else (kind, str(coin.id))
        if claim.subject is not None and claim.type == "rwa_avg_price":
            try:
                asset = await self.resolver.rwa(claim.subject)
            except CmcError:
                return self._by_symbol("rwa", rwa_symbol(claim.subject))
            return None if asset is None else ("rwa", str(asset.id))
        return {
            "total_mcap": ("global", ""),
            "btc_dominance": ("global", ""),
            "fear_greed": ("fear_greed", ""),
        }.get(claim.type)

    def _snapshots(
        self, conn: sqlite3.Connection, key: tuple[str, str], day: date
    ) -> list[dict[str, Any]]:
        """D's snapshots; demo fixture snapshots only count in MOCK_MODE (never live)."""
        rows = db.snapshots_on(conn, *key, day)
        if self.client.settings.mock_mode:
            return rows
        return [r for r in rows if r["payload"]["evidence"].get("served_from") != "fixture"]

    def _by_symbol(self, kind: str, symbol: str) -> tuple[str, str] | None:
        subject = db.snapshot_subject_by_symbol(self.conn, kind, symbol) if self.conn else None
        return None if subject is None else (kind, subject)

    async def _from_snapshots(self, claim: Claim, day: date, today: date) -> Observation | None:
        key = await self._snapshot_key(claim)
        if key is None or self.conn is None:
            return None
        if claim.type == "ath":
            return await self._ath_from_snapshot(self.conn, key)
        rows = self._snapshots(self.conn, key, day)
        if claim.type == "change" or day == today:
            pick = 0 if claim.type == "change" and day != today else -1
            rows = rows[pick:][:1] if rows else []  # D's first (≈ 00:00) or today's latest
        values = [
            (r, v) for r in rows if (v := _snapshot_value(claim, r["payload"]["data"])) is not None
        ]
        if not values:
            return None
        evidence = [_snapshot_evidence(r) for r, _ in values]
        if claim.type == "change":
            return Observation(change=values[0][1], evidence=evidence)
        label = values[-1][0]["payload"]["data"].get("value_classification")
        points = [Point(r["taken_at"], v) for r, v in values]
        now = None
        if day != today:
            latest = self._snapshots(self.conn, key, today)[-1:]
            now_values = [
                (r, v)
                for r in latest
                if (v := _snapshot_value(claim, r["payload"]["data"])) is not None
            ]
            if now_values:
                evidence += [_snapshot_evidence(now_values[0][0])]
                now = now_values[0][1]
        return Observation(points=points, today=now, classification=label, evidence=evidence)

    async def _ath_from_snapshot(
        self, conn: sqlite3.Connection, key: tuple[str, str]
    ) -> Observation | None:
        """The newest saved ATH, whatever its date (an ATH stands until a new high), plus the
        price now (quotes/latest, on every plan) so the checker can spot a new high since."""
        row = db.latest_snapshot(conn, *key)
        live = not self.client.settings.mock_mode
        if row is None or (live and row["payload"]["evidence"].get("served_from") == "fixture"):
            return None
        data = row["payload"]["data"]
        high, ts = _dec(data.get("high")), data.get("high_timestamp")
        if high is None or not isinstance(ts, str):
            return None
        evidence = [_snapshot_evidence(row)]
        now = None
        try:
            latest = await self._get(evidence, QUOTES_LATEST, {"id": key[1]})
            item: dict[str, Any] = next((x for x in latest or [] if str(x.get("id")) == key[1]), {})
            now = _dec(_usd(item.get("quote")).get("price"))
        except CmcError:
            pass  # no price now: the checker says a newer high can't be ruled out
        return Observation(
            points=[Point(ts, high)], today=now, as_of=row["taken_at"], evidence=evidence
        )

    @staticmethod
    def _query(plan: timing.DayPlan) -> timing.HistoryQuery:
        if plan.mode == "beyond_lookback":
            raise _Unavailable("plan")
        if plan.query is None:  # future dates
            raise _Unavailable("no_data")
        return plan.query
