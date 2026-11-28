"""Startup-plan harvest (T2.11): save what Basic can't fetch, before the plan ends.

Tien's key is on Startup until 10 Dec 2026 10:22 Bangkok = 03:22 UTC, then the same key is back
on Basic. Saved snapshots are what the checker falls back on after that.

  plan     (no calls) the credit budget for the rest of the plan, and what the jobs cost.
  ath      every ranked coin's all-time high (top N, default 1,000) → `ath` snapshots, the
           fallback for ATH claims on Basic. 1 credit per 250 coins per sweep. Repeats every
           `--every` minutes until `--until` (default: the expiry) or until the plan is Basic.
  history  (T2.11b) daily history older than Basic's 1-year window.

Live jobs only after Tien's yes: `CONFIRM_LIVE=yes make harvest ARGS="ath"`. They refuse to run
in MOCK_MODE (they would save fixture data with real timestamps).
"""

from __future__ import annotations

import argparse
import asyncio
import math
import sqlite3
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from receipts.cmc.client import NO_ATH_PLANS, CmcClient, build_client
from receipts.config import Settings
from receipts.snapshot import _FAILURES, MAP, RunReport, _Run
from receipts.store import db

EXPIRY = datetime(2026, 12, 10, 3, 22, tzinfo=UTC)  # 10:22 Bangkok (Tien, 2026-11-28)
DEC_START = datetime(2026, 12, 1, tzinfo=UTC)  # key/info: the monthly reset
MONTH_END = datetime(2027, 1, 1, tzinfo=UTC)
BASIC_MONTHLY = 15_000
SAFETY = 1_000  # credits kept spare in December
ATH_BATCH = 250  # price-performance-stats: 1 credit per 250 coins
DAY_S = 86_400


@dataclass(frozen=True)
class Budget:
    """December, if CMC keeps one monthly counter when the key goes back to Basic."""

    basic_days: float  # expiry → 1 Jan
    basic_credits: int  # the app's daily cap over those days
    before_expiry_days: float  # 1 Dec → expiry
    before_expiry_credits: int  # what December on Startup may spend
    per_day_before_expiry: int


def december_budget(daily_cap: int, expiry: datetime = EXPIRY) -> Budget:
    """Keep December's total under Basic's 15,000 with SAFETY to spare (pure)."""
    basic_days = (MONTH_END - expiry).total_seconds() / DAY_S
    basic = math.ceil(daily_cap * basic_days)
    before_days = (expiry - DEC_START).total_seconds() / DAY_S
    before = BASIC_MONTHLY - basic - SAFETY
    return Budget(basic_days, basic, before_days, before, int(before / before_days))


def ath_sweep_credits(coins: int, every_min: int) -> int:
    """Credits per day for sweeping `coins` all-time highs every `every_min` minutes."""
    return math.ceil(coins / ATH_BATCH) * (1440 // every_min)


def plan_text(settings: Settings, top: int, every_min: int) -> str:
    """The budget, as printed by `harvest plan`."""
    b = december_budget(settings.daily_credit_budget)
    sweep = ath_sweep_credits(top, every_min)
    return "\n".join(
        [
            "Credit plan until the Startup plan ends (10 Dec 2026 03:22 UTC; same key → Basic)",
            "",
            "1. Now → 30 Nov (Startup, November's 450,000; resets 1 Dec 00:00 UTC):",
            "   spend freely: the one-time history backfill and ATH sweeps don't touch December.",
            "2. 1 Dec → 10 Dec 03:22 UTC (Startup, December's allowance):",
            f"   CMC may keep one December counter after the downgrade, so stay within "
            f"{b.before_expiry_credits:,} credits over {b.before_expiry_days:.1f} days "
            f"(≈ {b.per_day_before_expiry} credits/day).",
            f"3. 10 Dec 03:22 → 31 Dec (Basic, {BASIC_MONTHLY:,}/month): the app's cap "
            f"DAILY_CREDIT_BUDGET={settings.daily_credit_budget}/day for {b.basic_days:.1f} days = "
            f"{b.basic_credits:,}, plus {SAFETY:,} spare.",
            "",
            f"ATH sweep of the top {top:,} coins every {every_min} min: "
            f"{sweep} credits/day ({math.ceil(top / ATH_BATCH)} per sweep).",
            "The hourly snapshot job: ~5 credits/run on Startup (~120/day), ~4 on Basic (~96/day).",
            "Keep DAILY_CREDIT_BUDGET at or below 450 for all of December.",
        ]
    )


def _taken_at(now: datetime) -> str:
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:00Z")


async def sweep_ath(
    client: CmcClient, conn: sqlite3.Connection, top: int, now: datetime
) -> RunReport:
    """One sweep: the top `top` ranked coins' all-time highs, saved as `ath` snapshots."""
    run = _Run(client, conn, _taken_at(now))
    plan = await client.plan()
    if plan in NO_ATH_PLANS:
        run.report.errors.append(f"ath: the key's plan ({plan}) has no all-time-high data")
        return run.report
    try:
        rows = (await run.get(MAP, {"sort": "cmc_rank", "limit": str(top)})).data or []
        ranked = sorted((r for r in rows if r.get("rank") is not None), key=lambda r: r["rank"])
        ids = [str(r["id"]) for r in ranked[:top]]
        for start in range(0, len(ids), ATH_BATCH):
            await run.ath(ids[start : start + ATH_BATCH])
    except _FAILURES as exc:
        run.report.errors.append(f"ath: {exc}")
    return run.report


async def ath_until(
    client: CmcClient,
    conn: sqlite3.Connection,
    *,
    top: int,
    until: datetime,
    every_min: int,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    log: Callable[[str], None] = print,
) -> list[RunReport]:
    """Sweep, then every `every_min` minutes, until `until` or until the plan is Basic."""
    reports: list[RunReport] = []
    while True:
        report = await sweep_ath(client, conn, top, now())
        reports.append(report)
        log(f"ath {report.taken_at}: saved {report.saved['ath']}, credits {report.credits}")
        plan = await client.plan()
        if plan in NO_ATH_PLANS:
            log(f"harvest: the key is back on {plan}; sweeps stop (the saved highs stay).")
            return reports
        left = (until - now()).total_seconds()
        if left <= 0:
            return reports
        await sleep(min(every_min * 60.0, left))
        if now() >= until:
            return reports


def main(argv: list[str] | None = None) -> int:
    """CLI: `python -m receipts.harvest {plan,ath} [...]`."""
    parser = argparse.ArgumentParser(description="Save Startup-only data before the plan ends")
    sub = parser.add_subparsers(dest="job", required=True)
    plan = sub.add_parser("plan", help="the credit budget (no calls)")
    ath = sub.add_parser("ath", help="sweep all-time highs until the plan ends")
    for p in (plan, ath):
        p.add_argument("--top", type=int, default=1000, help="coins by CMC rank")
        p.add_argument("--every", type=int, default=60, help="minutes between sweeps")
    ath.add_argument("--until", type=datetime.fromisoformat, default=EXPIRY)
    args = parser.parse_args(argv)
    settings = Settings()
    if args.job == "plan":
        print(plan_text(settings, args.top, args.every))
        return 0
    if settings.mock_mode:
        print("harvest: MOCK_MODE is on; this job saves live data. Run with MOCK_MODE=false.")
        return 2
    conn = db.connect(settings.db_path)
    client = build_client(settings, conn)

    async def go() -> None:
        try:
            await ath_until(client, conn, top=args.top, until=args.until, every_min=args.every)
        finally:
            await client.aclose()

    asyncio.run(go())
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
