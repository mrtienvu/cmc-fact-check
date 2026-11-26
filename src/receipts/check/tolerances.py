"""Tolerance table (SPEC §6), rule sentences and pure grading primitives.

Values are Decimals. `TOLERANCE_OVERRIDES` (JSON in settings) can change them, e.g.
`{"price": {"correct": 0.4}}`. Rule sentences are generated from the table, using the
prototype's wording where it has one (CLAUDE.md §4.16).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from receipts.models import ClaimType, Verdict

Measure = Literal["pct", "pts", "bps", "rank"]
CHANGE_DIRECTION_MIN = Decimal("0.5")  # |actual| above this: a wrong direction is wrong


@dataclass(frozen=True)
class Tolerance:
    """Bands for one claim type. `approx_correct` widens 'correct' for approximate claims."""

    correct: Decimal
    rough: Decimal
    measure: Measure
    approx_correct: Decimal | None = None


def _t(correct: str, rough: str, measure: Measure, approx: str | None = None) -> Tolerance:
    return Tolerance(
        Decimal(correct), Decimal(rough), measure, None if approx is None else Decimal(approx)
    )


DEFAULTS: dict[ClaimType, Tolerance] = {
    "price": _t("0.5", "3", "pct", approx="1.5"),
    "change": _t("1", "3", "pts"),
    "mcap": _t("2", "8", "pct"),
    "total_mcap": _t("2", "8", "pct"),
    "btc_dominance": _t("0.5", "2", "pts"),
    "fear_greed": _t("3", "8", "pts"),
    "rank": _t("0", "1", "rank"),
    "ath": _t("0.5", "3", "pct"),
    "altseason": _t("3", "8", "pts"),
    "rwa_avg_price": _t("0.5", "2", "pct"),
    "rwa_premium": _t("25", "75", "bps"),
}
_FIELDS = {"correct", "rough", "approx_correct"}


def load_tolerances(
    overrides: Mapping[str, Mapping[str, float | int | str]] | None = None,
) -> dict[ClaimType, Tolerance]:
    """DEFAULTS with overrides applied and validated."""
    table = dict(DEFAULTS)
    for ctype, fields in (overrides or {}).items():
        if ctype not in table:
            raise ValueError(f"unknown claim type in tolerance overrides: {ctype}")
        unknown = set(fields) - _FIELDS
        if unknown:
            raise ValueError(f"unknown tolerance fields for {ctype}: {sorted(unknown)}")
        values = {k: Decimal(str(v)) for k, v in fields.items()}
        old = table[ctype]
        table[ctype] = Tolerance(
            correct=values.get("correct", old.correct),
            rough=values.get("rough", old.rough),
            measure=old.measure,
            approx_correct=values.get("approx_correct", old.approx_correct),
        )
    for ctype, tol in table.items():
        approx = tol.approx_correct if tol.approx_correct is not None else tol.correct
        if min(tol.correct, tol.rough, approx) < 0:
            raise ValueError(f"negative tolerance for {ctype}")
        if tol.correct > tol.rough or approx > tol.rough:
            raise ValueError(f"'correct' band wider than 'roughly right' for {ctype}")
    return table


# ---------------------------------------------------------------- grading primitives


def grade(diff: Decimal, tol: Tolerance, approx: bool = False) -> Verdict:
    """correct / roughly_right / wrong for a signed difference in the tolerance's measure."""
    size = abs(diff)
    correct = tol.approx_correct if approx and tol.approx_correct is not None else tol.correct
    if size <= correct:
        return "correct"
    if size <= tol.rough:
        return "roughly_right"
    return "wrong"


def pct_diff(claimed: Decimal, actual: Decimal) -> Decimal:
    """(claimed / actual - 1) * 100. Raises on a non-positive actual."""
    if actual <= 0:
        raise ValueError("actual must be positive for a % difference")
    return (claimed / actual - 1) * 100


def pts_diff(claimed: Decimal, actual: Decimal) -> Decimal:
    """claimed − actual (points)."""
    return claimed - actual


def premium_bps(token_price: Decimal, average: Decimal) -> Decimal:
    """Token premium over the average, in basis points."""
    return pct_diff(token_price, average) * 100


def wrong_direction(claimed: Decimal, actual: Decimal) -> bool:
    """Up vs down mismatch, counted only when the actual move is meaningful (> 0.5).

    A claimed 0% ("flat") has no direction; the bands judge it.
    """
    return claimed != 0 and abs(actual) > CHANGE_DIRECTION_MIN and (claimed > 0) != (actual > 0)


def outdated(
    at_date: Verdict, today_diff: Decimal, tol: Tolerance, claim_type: ClaimType
) -> Verdict:
    """True then, misleading now: right at D but beyond 'roughly right' today. Never for change."""
    if claim_type != "change" and at_date != "wrong" and abs(today_diff) > tol.rough:
        return "outdated"
    return at_date


# ---------------------------------------------------------------- rule sentences


def _n(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    return text


def rule_text(claim_type: ClaimType, tol: Tolerance, approx: bool = False) -> str:
    """The human rule shown on every receipt (prototype wording where it exists)."""
    c, r = _n(tol.correct), _n(tol.rough)
    if claim_type == "price":
        if approx and tol.approx_correct is not None:
            return (
                f"Price within ±{_n(tol.approx_correct)}% is correct for an approximate "
                f'claim ("about", "~"), within ±{r}% is roughly right.'
            )
        return f"Price within ±{c}% is correct, within ±{r}% is roughly right (rounding)."
    if claim_type == "change":
        return (
            f"% change within ±{c} points is correct, within ±{r} points roughly right. "
            "A wrong direction (up vs down) is always wrong."
        )
    sentences: dict[str, str] = {
        "mcap": f"Market cap within ±{c}% is correct, within ±{r}% roughly right.",
        "total_mcap": f"Total market cap within ±{c}% is correct, within ±{r}% roughly right.",
        "btc_dominance": f"Dominance within ±{c} points is correct, within ±{r} points roughly "
        "right.",
        "fear_greed": f"Index within ±{c} points is correct, within ±{r} roughly right.",
        "rank": f"Rank must match exactly to be correct; off by {r} is roughly right.",
        "ath": f"All-time high within ±{c}% is correct, within ±{r}% roughly right.",
        "altseason": f"Altcoin Season Index within ±{c} points is correct, within ±{r} roughly "
        "right.",
        "rwa_avg_price": f"Within ±{c}% of CMC's average tokenized price is correct, within "
        f"±{r}% roughly right.",
        "rwa_premium": f"Premium within ±{c} bps is correct, within ±{r} bps roughly right.",
    }
    return sentences[claim_type]


FIXED_RULES: dict[str, str] = {
    "not_yet": "CMC rank and Altcoin Season claims aren't checked yet.",
    "forecast": "Forecasts are opinions about the future. No data can confirm them yet.",
    "other": "This kind of claim (a threshold, an intraday low or high, a weekly close or an "
    "unusual time window) isn't checked yet.",
}
