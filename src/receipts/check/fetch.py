"""Fetch step: claim → Observation, using the CMC client, resolver and timing plans (I/O).

The counterpart of the pure checkers. It never decides a verdict: it only gathers CMC values
and evidence. Plan errors become `unavailable="plan"` (snapshot fallback arrives in T1.11);
network/server errors become `no_data`. Claims that need no data make no calls.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from receipts.check.checkers import CMC_INDEX_NAMES, Observation, Point, RwaToken
from receipts.cmc.client import CmcClient, CmcError, CmcResponse, PlanError
from receipts.models import CantCheckReason, Claim, Evidence
from receipts.resolve import timing
from receipts.resolve.entities import EntityResolver

NO_FETCH = {"forecast", "other", "ath", "rank", "altseason"}
QUOTES_LATEST = "/v3/cryptocurrency/quotes/latest"
QUOTES_HIST = "/v3/cryptocurrency/quotes/historical"
GLOBAL_LATEST = "/v1/global-metrics/quotes/latest"
GLOBAL_HIST = "/v1/global-metrics/quotes/historical"
FNG_LATEST = "/v3/fear-and-greed/latest"
FNG_HIST = "/v3/fear-and-greed/historical"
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


class _Unavailable(Exception):
    def __init__(self, reason: CantCheckReason) -> None:
        self.reason = reason


class Fetcher:
    """Builds Observations for one check; the client's cache de-duplicates repeated calls."""

    def __init__(self, client: CmcClient, resolver: EntityResolver | None = None) -> None:
        self.client = client
        self.resolver = resolver or EntityResolver(client)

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
            obs = await self._observe(claim, day, today, evidence)
        except _Unavailable as exc:
            return Observation(evidence=evidence, unavailable=exc.reason)
        except PlanError:
            return Observation(evidence=evidence, unavailable="plan")
        except CmcError:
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
        return await self._global(claim, day, today, evidence)

    async def _coin(
        self, claim: Claim, day: date, today: date, evidence: list[Evidence]
    ) -> Observation:
        if claim.subject is None:
            raise _Unavailable("unknown_subject")
        coin = await self.resolver.coin(claim.subject)
        evidence.extend(e for e in [self.resolver.last_evidence] if e is not None)
        if coin is None:
            raise _Unavailable("unknown_subject")
        cid = str(coin.id)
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
        query = self._query(plan)
        data = await self._get(evidence, QUOTES_HIST, {"id": cid} | query.params())
        entry = data.get(cid, {}) if isinstance(data, dict) else {}
        entry = entry[0] if isinstance(entry, list) and entry else entry
        quotes = entry.get("quotes", []) if isinstance(entry, dict) else []
        points = [
            Point(q["timestamp"], v)
            for q in quotes
            if (v := _dec(_usd(q.get("quote")).get(field))) is not None
            and (plan.mode == "daily" or _ts_day(q["timestamp"]) == day)
        ]
        return Observation(points=points, today=now)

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
        start = day.fromordinal(day.toordinal() - timing.WINDOW_DAYS[window])
        if start not in by_day or day not in by_day:
            raise _Unavailable("no_data")
        a, b = by_day[start], by_day[day]
        pa, pb = _dec(_usd(a.get("quote")).get("price")), _dec(_usd(b.get("quote")).get("price"))
        if pa is None or pb is None:
            raise _Unavailable("no_data")
        return Observation(
            change_from=Point(a["timestamp"], pa), change_to=Point(b["timestamp"], pb), today=now
        )

    async def _global(
        self, claim: Claim, day: date, today: date, evidence: list[Evidence]
    ) -> Observation:
        latest = await self._get(evidence, GLOBAL_LATEST) or {}
        if claim.type == "total_mcap":
            now = _dec(_usd(latest.get("quote")).get("total_market_cap"))
        else:
            now = _dec(latest.get("btc_dominance"))
        plan = timing.daily_value_plan(day, today)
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
        self._query(plan)  # raises for future / beyond_lookback
        limit = (today - day).days + 2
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
        plan = timing.daily_value_plan(day, today)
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

    @staticmethod
    def _query(plan: timing.DayPlan) -> timing.HistoryQuery:
        if plan.mode == "beyond_lookback":
            raise _Unavailable("plan")
        if plan.query is None:  # future dates
            raise _Unavailable("no_data")
        return plan.query
