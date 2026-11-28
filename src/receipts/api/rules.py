"""GET /api/rules (T3.2, Tien OK 2026-11-27): the "How claims are judged" table, built from the
same tolerance table the checkers use (settings overrides included), so the page can't drift.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, get_args

from receipts.api.page import TYPE_LABEL
from receipts.check.tolerances import FIXED_RULES, Measure, Tolerance, rule_text
from receipts.models import ClaimType

EXAMPLES: dict[str, tuple[str, str]] = {
    "price": (
        "“BTC at $97K”, “ETH hit $3,250” on 1 Nov",
        "/v3/cryptocurrency/quotes/latest, /historical",
    ),
    "change": ("“SOL up 40% this month”", "quotes/latest (24h / 7d / 30d), /historical"),
    "mcap": ("“BTC market cap $1.93T”", "/v3/cryptocurrency/quotes/latest, /historical"),
    "total_mcap": (
        "“total crypto market cap is $3.1T”",
        "/v1/global-metrics/quotes/latest, /historical",
    ),
    "btc_dominance": ("“Bitcoin dominance 56%”", "/v1/global-metrics/quotes/latest, /historical"),
    "fear_greed": ("“Fear & Greed at 72”", "/v3/fear-and-greed/latest, /historical"),
    "rank": ("“Solana is #5”", "quotes/latest (cmc_rank); past dates: saved snapshots"),
    "ath": ("“BTC's all-time high of $126K”", "price-performance-stats (Startup plan or above)"),
    "altseason": ("“Altcoin Season Index at 75”", "/v1/altcoin-season-index/latest, /historical"),
    "rwa_avg_price": (
        "“tokenized gold near $2,650”",
        "/v5/real-world-assets/quotes/latest, /historical",
    ),
    "rwa_premium": ("“Issuer H at a 2% premium”", "RWA quotes (tokens[] vs the average)"),
    "forecast": ("“BTC $150K by March”", "—"),
    "other": ("“BTC fell under $80K”, “the weekly close”", "—"),
}
NOT_CHECKED: dict[str, str] = {
    "forecast": FIXED_RULES["forecast"],
    "other": FIXED_RULES["other"],
}
PLAN_NOTES: dict[str, str] = {
    "ath": " Needs CoinMarketCap's Startup plan or above; on Basic it shows “Can't check”.",
}


def band(value: Decimal, measure: Measure) -> str:
    """'±0.5%', '±1 pt', '±25 bps', 'exact', '±1 place'."""
    n = format(value.normalize(), "f")
    if measure == "pct":
        return f"±{n}%"
    if measure == "bps":
        return f"±{n} bps"
    if value == 0:
        return "exact"
    unit = {"pts": "pt", "rank": "place"}[measure]
    return f"±{n} {unit}" + ("" if value == 1 else "s")


def rules_table(tolerances: dict[ClaimType, Tolerance]) -> list[dict[str, Any]]:
    """One row per claim type, in the order of `ClaimType`."""
    rows = []
    for claim_type in get_args(ClaimType):
        example, endpoint = EXAMPLES[claim_type]
        row: dict[str, Any] = {
            "type": claim_type,
            "label": TYPE_LABEL[claim_type],
            "example": example,
            "endpoint": endpoint,
        }
        if claim_type in NOT_CHECKED:
            rows.append(
                row
                | {"correct": None, "roughly_right": None, "rule": NOT_CHECKED[claim_type]}
                | {"checked": False}
            )
            continue
        tol = tolerances[claim_type]
        correct = band(tol.correct, tol.measure)
        if tol.approx_correct is not None:
            correct += f" ({band(tol.approx_correct, tol.measure)} if approximate)"
        rows.append(
            row
            | {
                "correct": correct,
                "roughly_right": band(tol.rough, tol.measure),
                "rule": rule_text(claim_type, tol) + PLAN_NOTES.get(claim_type, ""),
                "checked": True,
            }
        )
    return rows
