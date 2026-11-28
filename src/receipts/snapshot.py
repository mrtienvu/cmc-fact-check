"""Snapshot job (SPEC §9): save CMC "latest" data every SNAPSHOT_INTERVAL_MIN minutes.

Snapshots are the fallback when a plan error blocks historical data (CLAUDE.md §4.12). One run:
  - coins: top 50 by CMC rank (map, 0 credits) or TRACKED_SYMBOLS → v3 quotes/latest (1 credit)
  - global metrics latest (1 credit) · Fear & Greed latest (1 credit)
  - RWA quotes latest for the demo assets (1 credit)
  - while the key's plan has it (Startup+): every coin's all-time high, price-performance-stats
    (1 credit per 250 coins), the fallback for ATH claims once the plan is back on Basic (T2.10c)
≈ 4 credits per run on Basic (5 on Startup), ≈ 96 per day hourly on Basic (SPEC §11: ≤ 100/day).
A failure in one part is reported and the rest still runs; the job never crashes on a CMC error.

Live use: `CONFIRM_LIVE=yes make snapshot` (ask Tien first). In MOCK_MODE it snapshots fixtures.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from receipts.cmc.client import (
    ATH_PERF,
    NO_ATH_PLANS,
    CmcClient,
    CmcError,
    CmcResponse,
    build_client,
)
from receipts.config import Settings
from receipts.resolve.entities import pick_by_rank
from receipts.store import db

COIN, GLOBAL, FEAR_GREED, RWA, ATH = "coin", "global", "fear_greed", "rwa", "ath"
_KINDS = (COIN, GLOBAL, FEAR_GREED, RWA, ATH)
# CMC errors and malformed responses are reported per part, never raised (review B2)
_FAILURES = (CmcError, KeyError, TypeError, ValueError, AttributeError, IndexError)
TOP_N = 50
CREDITS_PER_RUN = 4
DAILY_BUDGET = 100  # SPEC §11
RWA_SYMBOLS = ("GOLD", "SILVER", "NVDA")  # the demo assets; unknown ones are skipped
MAP = "/v1/cryptocurrency/map"
QUOTES_LATEST = "/v3/cryptocurrency/quotes/latest"
GLOBAL_LATEST = "/v1/global-metrics/quotes/latest"
FNG_LATEST = "/v3/fear-and-greed/latest"
RWA_MAP = "/v5/real-world-assets/map"
RWA_LATEST = "/v5/real-world-assets/quotes/latest"


@dataclass
class RunReport:
    """What one run saved, cost and failed on."""

    taken_at: str
    saved: dict[str, int] = field(default_factory=lambda: dict.fromkeys(_KINDS, 0))
    credits: int = 0
    errors: list[str] = field(default_factory=list)
    source: str = "live"  # "fixture" in MOCK_MODE: simulated credits, no live calls

    def summary(self) -> dict[str, Any]:
        """JSON-friendly form (printed by the CLI)."""
        return {
            "taken_at": self.taken_at,
            "saved": self.saved,
            "credits": self.credits,
            "errors": self.errors,
            "source": self.source,
        }


def _usd(quote: Any) -> dict[str, Any]:
    if isinstance(quote, list):
        return next((q for q in quote if isinstance(q, dict) and q.get("symbol") == "USD"), {})
    usd = quote.get("USD") if isinstance(quote, dict) else None
    return usd if isinstance(usd, dict) else {}


class _Run:
    def __init__(self, client: CmcClient, conn: Any, taken_at: str) -> None:
        self.client, self.conn = client, conn
        self.report = RunReport(taken_at)

    async def get(self, path: str, params: dict[str, str] | None = None) -> CmcResponse:
        # paid data is always fetched fresh: a cached value would be saved under a new time
        resp = await self.client.get(path, params, fresh=path not in (MAP, RWA_MAP))
        self.report.credits += resp.evidence.credits
        if resp.evidence.served_from == "fixture":
            self.report.source = "fixture"
        return resp

    def save(self, kind: str, subject: str, data: Any, resp: CmcResponse) -> None:
        payload = {"data": data, "evidence": resp.evidence.model_dump()}
        if db.save_snapshot(self.conn, kind, subject, self.report.taken_at, payload):
            self.report.saved[kind] += 1

    async def coins(self, symbols: Sequence[str], top: int) -> list[str]:
        """Save the coins' latest quotes; return the ids that were saved."""
        if symbols:
            ids = []
            for symbol in symbols:
                rows = (await self.get(MAP, {"symbol": symbol})).data or []
                rows = [r for r in rows if str(r.get("symbol", "")).upper() == symbol]
                if not rows:
                    self.report.errors.append(f"coins: unknown symbol {symbol}")
                    continue
                ids.append(str(pick_by_rank(symbol, rows)[0]["id"]))
        else:
            rows = (await self.get(MAP, {"sort": "cmc_rank", "limit": str(top)})).data or []
            ranked = sorted((r for r in rows if r.get("rank") is not None), key=lambda r: r["rank"])
            ids = [str(r["id"]) for r in ranked[:top]]
        if not ids:
            return []
        resp = await self.get(QUOTES_LATEST, {"id": ",".join(ids)})
        saved = []
        for item in resp.data or []:
            usd = _usd(item.get("quote"))
            if usd:
                data = {k: v for k, v in item.items() if k != "quote"} | {"usd": usd}
                self.save(COIN, str(item["id"]), data, resp)
                saved.append(str(item["id"]))
        return saved

    async def ath(self, ids: Sequence[str]) -> None:
        """Every coin's all-time high, only while the key's plan has the endpoint."""
        if await self.client.plan() in NO_ATH_PLANS:
            return
        resp = await self.get(ATH_PERF, {"id": ",".join(ids)})
        for cid, item in (resp.data or {}).items():
            usd = item["periods"]["all_time"]["quote"]["USD"]
            if usd.get("high") is not None and usd.get("high_timestamp"):
                data = {"symbol": item.get("symbol")} | {
                    k: usd[k] for k in ("high", "high_timestamp")
                }
                self.save(ATH, str(cid), data, resp)

    async def market(self) -> None:
        for kind, path in ((GLOBAL, GLOBAL_LATEST), (FEAR_GREED, FNG_LATEST)):
            try:
                resp = await self.get(path)
                self.save(kind, "", resp.data, resp)
            except _FAILURES as exc:
                self.report.errors.append(f"{kind}: {exc}")

    async def rwa(self) -> None:
        found = (await self.get(RWA_MAP, {"symbol": ",".join(RWA_SYMBOLS)})).data
        assets = found.get("rwa_assets", []) if isinstance(found, dict) else []
        ids = [str(a["rwa_id"]) for a in assets if a.get("rwa_id") is not None]
        if not ids:
            return
        resp = await self.get(RWA_LATEST, {"rwa_id": ",".join(ids)})
        rows = resp.data.get("rwa_assets", []) if isinstance(resp.data, dict) else []
        for asset in rows:
            self.save(RWA, str(asset["rwa_id"]), asset, resp)


async def take_snapshot(
    client: CmcClient,
    conn: Any,
    symbols: Sequence[str],
    now: datetime,
    *,
    top: int = TOP_N,
) -> RunReport:
    """One snapshot run at `now` (truncated to the minute). Never raises on CMC errors."""
    taken_at = now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:00Z")
    run = _Run(client, conn, taken_at)
    ids: list[str] = []
    try:
        ids = await run.coins([s.upper() for s in symbols], top)
    except _FAILURES as exc:
        run.report.errors.append(f"coins: {exc}")
    if ids:
        try:
            await run.ath(ids)
        except _FAILURES as exc:
            run.report.errors.append(f"ath: {exc}")
    await run.market()
    try:
        await run.rwa()
    except _FAILURES as exc:
        run.report.errors.append(f"rwa: {exc}")
    return run.report


def budget_warning(interval_min: int) -> str | None:
    """A warning when the interval would spend more than the daily snapshot budget."""
    per_day = CREDITS_PER_RUN * 24 * 60 // interval_min
    if per_day <= DAILY_BUDGET:
        return None
    return (
        f"WARNING: SNAPSHOT_INTERVAL_MIN={interval_min} spends ~{per_day} credits/day "
        f"(budget {DAILY_BUDGET}); use 60 for ~{CREDITS_PER_RUN * 24}/day."
    )


async def _loop(settings: Settings, runs: int | None) -> None:
    warning = budget_warning(settings.snapshot_interval_min)
    if warning:
        print(warning, flush=True)
    conn = db.connect(settings.db_path)
    client = build_client(settings, conn)
    done = 0
    try:
        while True:
            report = await take_snapshot(
                client, conn, settings.tracked_symbol_list(), datetime.now(UTC)
            )
            saved = sum(report.saved.values())
            note = (
                " (FIXTURE data (MOCK_MODE), no live calls)" if report.source == "fixture" else ""
            )
            print(f"snapshot {report.taken_at}: saved {saved}, credits {report.credits}{note}")
            print(json.dumps(report.summary()), flush=True)
            done += 1
            if runs is not None and done >= runs:
                return
            await asyncio.sleep(settings.snapshot_interval_min * 60.0)
    finally:
        await client.aclose()


def main(argv: list[str] | None = None) -> int:
    """CLI: `python -m receipts.snapshot [--once | --runs N]` (default: run until stopped)."""
    parser = argparse.ArgumentParser(description="Receipts snapshot job")
    parser.add_argument("--once", action="store_true", help="one run, then exit")
    parser.add_argument("--runs", type=int, default=None, help="stop after N runs")
    parser.add_argument("--live", action="store_true", help="refuse to run in MOCK_MODE")
    args = parser.parse_args(argv)
    settings = Settings()
    if args.live and settings.mock_mode:
        print(
            "snapshot: MOCK_MODE is on, so this would save demo fixture data with real "
            "timestamps. Run with MOCK_MODE=false for live snapshots."
        )
        return 2
    asyncio.run(_loop(settings, 1 if args.once else args.runs))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
