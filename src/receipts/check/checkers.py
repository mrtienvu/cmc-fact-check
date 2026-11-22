"""Pure checkers: claim + already-fetched CMC observation → CheckResult. No I/O here.

This is the ONLY place verdicts are decided (CLAUDE.md §4.7). The fetch step (pipeline) turns
CMC responses into an `Observation`; everything numeric shown to the user is formatted here
through formatting.py.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from receipts import formatting as fmt
from receipts.check.tolerances import (
    FIXED_RULES,
    Tolerance,
    grade,
    outdated,
    pct_diff,
    pts_diff,
    rule_text,
    wrong_direction,
)
from receipts.models import CantCheckReason, CheckResult, Claim, ClaimType, Evidence, Verdict

DASH = "—"
EN_DASH = "\u2013"
CMC_INDEX_NAMES = {"cmc", "coinmarketcap", "coinmarketcap.com"}
UNAVAILABLE_RULES: dict[str, str] = {
    "plan": "This needs CoinMarketCap data that the current API plan doesn't include.",
    "no_data": "CoinMarketCap has no data for this date.",
    "unknown_subject": "Couldn't tell which coin or asset this claim is about.",
}


@dataclass(frozen=True)
class Point:
    """One CMC value with its timestamp (ISO 8601 UTC)."""

    ts: str
    value: Decimal


@dataclass(frozen=True)
class Observation:
    """CMC data for one claim, prepared by the fetch step."""

    points: list[Point] = field(default_factory=list)  # value(s) at D (rule A candidates)
    today: Decimal | None = None  # latest value now (for the outdated rule)
    change: Decimal | None = None  # change claims: CMC's % change for the window ending at D
    change_from: Point | None = None  # past change: the D−W price it was computed from
    change_to: Point | None = None
    classification: str | None = None  # F&G label at D
    today_classification: str | None = None
    evidence: list[Evidence] = field(default_factory=list)
    unavailable: CantCheckReason | None = None


def _money(value: Decimal, claim_type: ClaimType) -> str:
    big = claim_type in ("mcap", "total_mcap")
    return fmt.format_usd_big(value) if big else fmt.format_usd(value)


def _when(ts: str) -> tuple[date, str]:
    moment = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return moment.date(), moment.strftime("%H:%M UTC")


def claimed_display(claim: Claim) -> str:
    """How the claim's own number is shown."""
    v = claim.value
    if claim.type == "change":
        return f"{fmt.format_pct(v)} ({claim.window})"
    if claim.type == "fear_greed":
        return fmt.format_index(v)
    if claim.type == "btc_dominance":
        return f"{fmt.to_decimal(v).quantize(Decimal('0.01'))}%"
    if claim.type == "forecast":
        return f"{fmt.format_usd(v)} (future)"
    if claim.unit == "pct":
        return fmt.format_pct(v)
    if claim.unit == "usd":
        return _money(v, claim.type)
    return str(v)


def _cant(claim: Claim, reason: CantCheckReason, rule: str, obs: Observation) -> CheckResult:
    return CheckResult(
        claim=claim,
        verdict="cant_check",
        claimed_display=claimed_display(claim),
        actual_display=DASH,
        diff_display=DASH,
        rule=rule,
        reason=reason,
        evidence=list(obs.evidence),
    )


def _value_display(claim: Claim, value: Decimal) -> str:
    if claim.type == "btc_dominance":
        return f"{value.quantize(Decimal('0.01'))}%"
    if claim.type == "fear_greed":
        return fmt.format_index(value)
    return _money(value, claim.type)


def _diff(claim: Claim, actual: Decimal) -> tuple[Decimal, str]:
    if claim.type in ("btc_dominance", "fear_greed"):
        d = pts_diff(claim.value, actual)
        return d, fmt.format_pts(d)
    d = pct_diff(claim.value, actual)
    return d, fmt.format_pct(d)


def check_level(
    claim: Claim, obs: Observation, tol: Tolerance, *, day: date, is_today: bool
) -> CheckResult:
    """price, mcap, total_mcap, btc_dominance, fear_greed: compare a level with CMC's."""
    best = min(obs.points, key=lambda p: abs(p.value - claim.value))
    diff, diff_text = _diff(claim, best.value)
    at_d: Verdict = grade(diff, tol, claim.approx)
    label = f" ({obs.classification})" if obs.classification else ""
    actual = _value_display(claim, best.value) + label
    rule = rule_text(claim.type, tol, claim.approx)
    if claim.type == "fear_greed":
        rule += (
            " If the post meant another provider's index (e.g. Alternative.me), the "
            "numbers may differ."
        )
    if is_today:
        return CheckResult(
            claim=claim,
            verdict=at_d,
            claimed_display=claimed_display(claim),
            actual_display=actual,
            diff_display=diff_text,
            rule=rule,
            evidence=list(obs.evidence),
        )
    when_day, when_time = _when(best.ts)
    actual += f" on {fmt.format_date(when_day)}"
    if len(obs.points) > 2:  # rule A hourly points
        low, high = min(p.value for p in obs.points), max(p.value for p in obs.points)
        actual = (
            f"{_value_display(claim, best.value)} at {when_time} on "
            f"{fmt.format_date(when_day)} (day range {_value_display(claim, low)}{EN_DASH}"
            f"{_value_display(claim, high)})"
        )
    verdict = at_d
    today_display = None
    if obs.today is not None:
        verdict = outdated(at_d, _diff(claim, obs.today)[0], tol, claim.type)
    rule += f" Judged at the post's date ({fmt.format_date(day)})."
    if verdict == "outdated" and obs.today is not None:
        today_label = f" ({obs.today_classification})" if obs.today_classification else ""
        today_display = _value_display(claim, obs.today) + today_label
        rule += f" Today it is {today_display}, so anyone reading it now would be misled."
    return CheckResult(
        claim=claim,
        verdict=verdict,
        claimed_display=claimed_display(claim),
        actual_display=actual,
        diff_display=diff_text,
        today_display=today_display,
        rule=rule,
        evidence=list(obs.evidence),
    )


def check_change(
    claim: Claim, obs: Observation, tol: Tolerance, *, day: date, is_today: bool
) -> CheckResult:
    """% change over a window ending at D (never 'outdated')."""
    actual = obs.change
    if actual is None and obs.change_from is not None and obs.change_to is not None:
        actual = pct_diff(obs.change_to.value, obs.change_from.value)
    if actual is None:
        return _cant(claim, "no_data", UNAVAILABLE_RULES["no_data"], obs)
    d = pts_diff(claim.value, actual)
    verdict: Verdict = "wrong" if wrong_direction(claim.value, actual) else grade(d, tol)
    actual_text = f"{fmt.format_pct(actual)} ({claim.window})"
    rule = rule_text("change", tol)
    if not is_today:
        actual_text += f" to {fmt.format_date(day)}"
        if obs.change_from is not None and obs.change_to is not None:
            rule += (
                f" Computed from {fmt.format_usd(obs.change_from.value)} to "
                f"{fmt.format_usd(obs.change_to.value)} (daily 00:00 UTC prices)."
            )
    return CheckResult(
        claim=claim,
        verdict=verdict,
        claimed_display=claimed_display(claim),
        actual_display=actual_text,
        diff_display=fmt.format_pts(d),
        rule=rule,
        evidence=list(obs.evidence),
    )


def check_claim(
    claim: Claim,
    obs: Observation,
    tolerances: Mapping[ClaimType, Tolerance],
    *,
    day: date,
    today: date,
) -> CheckResult:
    """Dispatch one claim to its checker. Every path returns a CheckResult; none raises."""
    if claim.type == "forecast":
        return _cant(claim, "forecast", FIXED_RULES["forecast"], obs)
    if claim.type == "other":
        return _cant(claim, "unsupported_claim", FIXED_RULES["other"], obs)
    if (
        claim.type == "fear_greed"
        and claim.index_source is not None
        and (claim.index_source.strip().lower() not in CMC_INDEX_NAMES)
    ):
        return _cant(
            claim,
            "different_index",
            f"This quotes {claim.index_source}'s Fear & Greed index, not "
            "CoinMarketCap's, so the numbers aren't comparable.",
            obs,
        )
    if claim.type == "ath":
        return _cant(
            claim,
            "plan",
            UNAVAILABLE_RULES["plan"] + " (price-performance-stats needs a Startup plan or above.)",
            obs,
        )
    if obs.unavailable is not None:
        rule = UNAVAILABLE_RULES.get(obs.unavailable, UNAVAILABLE_RULES["no_data"])
        return _cant(claim, obs.unavailable, rule, obs)
    if claim.type not in ("change", "price", "mcap", "total_mcap", "btc_dominance", "fear_greed"):
        return _cant(claim, "unsupported_claim", FIXED_RULES["other"], obs)
    tol = tolerances[claim.type]
    is_today = day == today
    if claim.type == "change":
        return check_change(claim, obs, tol, day=day, is_today=is_today)
    if not obs.points:
        return _cant(claim, "no_data", UNAVAILABLE_RULES["no_data"], obs)
    return check_level(claim, obs, tol, day=day, is_today=is_today)
