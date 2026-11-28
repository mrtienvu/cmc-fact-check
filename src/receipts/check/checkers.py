"""Pure checkers: claim + already-fetched CMC observation → CheckResult. No I/O here.

This is the ONLY place verdicts are decided (CLAUDE.md §4.7). The fetch step (pipeline) turns
CMC responses into an `Observation`; everything numeric shown to the user is formatted here
through formatting.py.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal

from receipts import formatting as fmt
from receipts.check.tolerances import (
    FIXED_RULES,
    Tolerance,
    grade,
    outdated,
    pct_diff,
    premium_bps,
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
    "rate_limited": "CoinMarketCap's rate limit was reached. Try again in a minute.",
    "cmc_unavailable": "CoinMarketCap didn't respond (network or server error). Try again later.",
}
RANK_PAST_RULE = (
    "CoinMarketCap's historical quotes don't include rank, and no saved snapshot covers this "
    "date, so a past rank can't be checked."
)
GRAMS_PER_OZ = Decimal("31.1034768")  # troy ounce
PER_GRAM_BAND = Decimal("0.1")  # a per-gram price * 31.1 lands within 10% of the per-oz average


@dataclass(frozen=True)
class Point:
    """One CMC value with its timestamp (ISO 8601 UTC)."""

    ts: str
    value: Decimal


@dataclass(frozen=True)
class RwaToken:
    """One issuer's token for a real-world asset (RWA quotes `tokens[]`)."""

    issuer: str
    symbol: str
    name: str
    price: Decimal | None
    volume_24h: Decimal | None


@dataclass(frozen=True)
class Observation:
    """CMC data for one claim, prepared by the fetch step."""

    points: list[Point] = field(default_factory=list)  # value(s) at D (rule A candidates)
    today: Decimal | None = None  # latest value now (for the outdated rule)
    change: Decimal | None = None  # change claims: CMC's % change for the window ending at D
    # past change: candidate (start, end) price pairs, windows ending at D and D+1 00:00
    change_windows: list[tuple[Point, Point]] = field(default_factory=list)
    classification: str | None = None  # F&G label at D
    today_classification: str | None = None
    rwa_tokens: list[RwaToken] = field(default_factory=list)  # RWA issuer tokens (latest only)
    evidence: list[Evidence] = field(default_factory=list)
    unavailable: CantCheckReason | None = None
    as_of: str | None = None  # ATH from a snapshot: when that snapshot was taken (T2.10c)
    note: str | None = None  # the resolver's note, e.g. which coin a shared ticker means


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
    if claim.type in ("fear_greed", "altseason"):
        return fmt.format_index(v)
    if claim.type == "rank":
        return fmt.format_rank(v)
    if claim.type == "btc_dominance":
        return f"{fmt.to_decimal(v).quantize(Decimal('0.01'))}%"
    if claim.type == "forecast":
        return f"{fmt.format_usd(v)} (future)"
    if claim.type == "rwa_premium":
        return f"{fmt.format_bps(_claimed_bps(claim))} ({_issuer_label(claim.issuer or '')})"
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
    if claim.type in ("fear_greed", "altseason"):
        return fmt.format_index(value)
    if claim.type == "rank":
        return fmt.format_rank(value)
    return _money(value, claim.type)


def _diff(claim: Claim, actual: Decimal) -> tuple[Decimal, str]:
    if claim.type == "rank":
        d = claim.value - actual
        return d, fmt.format_places(d)
    if claim.type in ("btc_dominance", "fear_greed", "altseason"):
        d = pts_diff(claim.value, actual)
        return d, fmt.format_pts(d)
    d = pct_diff(claim.value, actual)
    return d, fmt.format_pct(d)


def check_level(
    claim: Claim, obs: Observation, tol: Tolerance, *, day: date, is_today: bool
) -> CheckResult:
    """price, mcap, total_mcap, btc_dominance, fear_greed, rank, altseason, RWA average:
    compare a level with CMC's (the closest point of day D; outdated if today differs)."""
    best = min(obs.points, key=lambda p: abs(p.value - claim.value))
    diff, diff_text = _diff(claim, best.value)
    at_d: Verdict = grade(diff, tol, claim.approx)
    label = f" ({obs.classification})" if obs.classification else ""
    if claim.type == "rwa_avg_price":
        label = " (average tokenized price)"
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


ATH_PLAN_NOTE = " (price-performance-stats needs a Startup plan or above.)"


def check_ath(
    claim: Claim, obs: Observation, tol: Tolerance, *, day: date, is_today: bool
) -> CheckResult:
    """All-time high: CMC's ATH now (one point). If it was set before the post's date it was
    also the ATH then; if it was set after, the high as of that date isn't available."""
    high = obs.points[0]
    set_day, _ = _when(high.ts)
    if set_day > day:
        return _cant(
            claim,
            "no_data",
            f"CoinMarketCap's all-time high ({fmt.format_usd(high.value)}) was set on "
            f"{fmt.format_date(set_day)}, after this post, so the high as of the post's date "
            "isn't available.",
            obs,
        )
    if obs.as_of is not None and obs.today is not None and obs.today > high.value:
        return _cant(
            claim,
            "no_data",
            f"Receipts' saved all-time high ({fmt.format_usd(high.value)}, snapshot of "
            f"{_stamp(obs.as_of)}) is below CoinMarketCap's price now "
            f"({fmt.format_usd(obs.today)}), so a newer high was set since and this API plan "
            "can't show it.",
            obs,
        )
    diff, diff_text = _diff(claim, high.value)
    rule = rule_text(claim.type, tol, claim.approx)
    if not is_today:
        rule += f" Judged at the post's date ({fmt.format_date(day)}): the high was set before it."
    if obs.as_of is not None:
        rule += (
            " From Receipts' snapshot of CoinMarketCap's all-time high "
            f"({_stamp(obs.as_of)}), because this API plan doesn't include it"
        )
        rule += (
            f"; the price now ({fmt.format_usd(obs.today)}) is below it."
            if obs.today is not None
            else "; a newer high since then can't be ruled out."
        )
    return CheckResult(
        claim=claim,
        verdict=grade(diff, tol, claim.approx),
        claimed_display=claimed_display(claim),
        actual_display=f"{fmt.format_usd(high.value)} (set {fmt.format_date(set_day)})",
        diff_display=diff_text,
        rule=rule,
        evidence=list(obs.evidence),
    )


def _stamp(ts: str) -> str:
    when_day, when_time = _when(ts)
    return f"{fmt.format_date(when_day)} {when_time}"


def check_change(
    claim: Claim, obs: Observation, tol: Tolerance, *, day: date, is_today: bool
) -> CheckResult:
    """% change over a window at D (never 'outdated').

    Past claims: the time of writing within D is unknown, so the candidate windows (ending at
    D 00:00 and at D+1 00:00) are all computed and the one closest to the claim is used, like
    rule A for prices; the receipt names the other window too.
    """
    rule = rule_text("change", tol)
    if obs.change is not None:
        actual = obs.change
        actual_text = f"{fmt.format_pct(actual)} ({claim.window})"
        if not is_today:
            actual_text += f" to {fmt.format_date(day)}"
    elif obs.change_windows:
        options = [(a, b, pct_diff(b.value, a.value)) for a, b in obs.change_windows]
        start, end, actual = min(options, key=lambda o: abs(claim.value - o[2]))
        actual_text = f"{fmt.format_pct(actual)} ({claim.window}) to {_stamp(end.ts)}"
        rule += (
            f" Computed from {fmt.format_usd(start.value)} ({_stamp(start.ts)}) to "
            f"{fmt.format_usd(end.value)} ({_stamp(end.ts)})."
        )
        for _, other_end, other in options:
            if other_end is not end:
                rule += (
                    " The time of writing is unknown, so both day-boundary windows were "
                    f"checked; the window to {_stamp(other_end.ts)} gives {fmt.format_pct(other)}."
                )
    else:
        return _cant(claim, "no_data", UNAVAILABLE_RULES["no_data"], obs)
    d = pts_diff(claim.value, actual)
    verdict: Verdict = "wrong" if wrong_direction(claim.value, actual) else grade(d, tol)
    return CheckResult(
        claim=claim,
        verdict=verdict,
        claimed_display=claimed_display(claim),
        actual_display=actual_text,
        diff_display=fmt.format_pts(d),
        rule=rule,
        evidence=list(obs.evidence),
    )


# ---------------------------------------------------------------- RWA issuer premium


def _claimed_bps(claim: Claim) -> Decimal:
    return claim.value * 100 if claim.unit == "pct" else claim.value


def _issuer_label(issuer: str) -> str:
    """Single-letter issuers read as "Issuer H" (prototype wording); names are kept."""
    text = issuer.strip()
    return f"Issuer {text}" if len(text) <= 2 else text


def issuer_key(text: str) -> str:
    """Normalise an issuer name for matching: "Issuer H's" → "h"."""
    key = " ".join(text.lower().replace("\u2019", "'").split())
    key = key.removesuffix("'s")
    return key.removeprefix("issuer ").strip()


def match_issuer(issuer: str, tokens: list[RwaToken]) -> list[RwaToken]:
    """Tokens whose issuer, symbol or name matches; "Tether" also matches "Tether Holdings"."""
    key = issuer_key(issuer)
    return [
        t
        for t in tokens
        if key in (issuer_key(t.issuer), t.symbol.lower(), t.name.lower())
        or issuer_key(t.issuer).startswith(key + " ")
    ]


def token_problem(token: RwaToken) -> str | None:
    """Why a token's price can't stand for the market (CMC_API_NOTES §4: nulls, proxies)."""
    if token.price is None or token.price <= 0:
        return "no price"
    if "derivative" in token.issuer.lower():
        return "a derivative proxy"
    if token.volume_24h is None or token.volume_24h <= 0:
        return "no trading volume"
    return None


def per_oz(price: Decimal, average: Decimal) -> tuple[Decimal, bool]:
    """Unit hygiene: a token priced per gram next to a per-ounce average is converted."""
    if abs(price / average - 1) <= PER_GRAM_BAND:
        return price, False
    converted = price * GRAMS_PER_OZ
    if abs(converted / average - 1) <= PER_GRAM_BAND:
        return converted, True
    return price, False


def check_rwa_premium(claim: Claim, obs: Observation, tol: Tolerance) -> CheckResult:
    """An issuer token's premium (or discount) over CMC's average tokenized price, in bps."""
    average = obs.points[0].value
    who = _issuer_label(claim.issuer or "")
    matches = match_issuer(claim.issuer or "", obs.rwa_tokens)
    if not matches:
        rule = f"Couldn't find {who}'s token among CoinMarketCap's tokens for {claim.subject}."
        return _cant(claim, "unknown_subject", rule, obs)
    usable = [t for t in matches if token_problem(t) is None]
    if not usable:
        why = token_problem(matches[0])
        rule = f"{who}'s token has {why}, so its price can't be compared with the average."
        return _cant(claim, "no_data", rule, obs)
    claimed = _claimed_bps(claim)
    priced = [(t, *per_oz(t.price or Decimal(0), average)) for t in usable]
    token, price, converted = min(priced, key=lambda x: abs(claimed - premium_bps(x[1], average)))
    actual = premium_bps(price, average)
    diff = claimed - actual
    rule = rule_text("rwa_premium", tol)
    if len(usable) > 1:
        symbols = ", ".join(t.symbol for t in usable)
        rule += f" {who} matches {len(usable)} tokens ({symbols}); using {token.symbol}."
    if converted:
        rule += (
            f" {token.symbol} is priced per gram, so its price was converted to troy ounces "
            f"(1 troy oz = {GRAMS_PER_OZ.normalize()} g)."
        )
    return CheckResult(
        claim=claim,
        verdict=grade(diff, tol),
        claimed_display=claimed_display(claim),
        actual_display=(
            f"{fmt.format_bps(actual)}: {fmt.format_usd(price)} vs {fmt.format_usd(average)} avg"
        ),
        diff_display=fmt.format_bps(diff),
        rule=rule,
        evidence=list(obs.evidence),
    )


POSITIVE_TYPES = {"price", "mcap", "total_mcap", "rwa_avg_price", "rwa_premium", "ath"}


def usable(claim: Claim, obs: Observation) -> Observation:
    """Drop CMC values a % difference can't use (zero or negative): they mean "no data"."""
    if claim.type == "change":
        windows = [(a, b) for a, b in obs.change_windows if a.value > 0]
        return obs if windows == obs.change_windows else replace(obs, change_windows=windows)
    if claim.type not in POSITIVE_TYPES:
        return obs
    today = obs.today if obs.today is not None and obs.today > 0 else None
    return replace(obs, points=[p for p in obs.points if p.value > 0], today=today)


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
    if obs.unavailable is not None:
        rule = UNAVAILABLE_RULES.get(obs.unavailable, UNAVAILABLE_RULES["no_data"])
        if claim.type == "ath" and obs.unavailable == "plan":
            rule += ATH_PLAN_NOTE
        if claim.type == "rank" and obs.unavailable == "no_data" and day != today:
            rule = RANK_PAST_RULE
        return _cant(claim, obs.unavailable, rule, obs)
    obs = usable(claim, obs)
    tol = tolerances[claim.type]
    is_today = day == today
    if claim.type == "change":
        return check_change(claim, obs, tol, day=day, is_today=is_today)
    if not obs.points:
        return _cant(claim, "no_data", UNAVAILABLE_RULES["no_data"], obs)
    if claim.type == "rwa_premium":
        return check_rwa_premium(claim, obs, tol)
    if claim.type == "ath":
        return check_ath(claim, obs, tol, day=day, is_today=is_today)
    return check_level(claim, obs, tol, day=day, is_today=is_today)
