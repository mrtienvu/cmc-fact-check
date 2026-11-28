"""Validate extracted claims (SPEC §7): schema, number normalisation, span rule, sanity,
dedupe, order, and the consistency rule (CLAUDE.md §4.9). Pure; 100% branch coverage.

Raw claims come from the LLM or the rule extractor and are untrusted: anything that does not
pass is dropped with a reason recorded in the ExtractionReport.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from receipts.extract.rules import CHANGE_VERB, NEGATIVE_VERBS
from receipts.models import Claim, ClaimType, DroppedClaim, GuardReport, Unit
from receipts.resolve.entities import COIN_ALIASES, RWA_ALIASES

_SCALE = {
    "k": Decimal(10) ** 3,
    "thousand": Decimal(10) ** 3,
    "m": Decimal(10) ** 6,
    "million": Decimal(10) ** 6,
    "mn": Decimal(10) ** 6,
    "b": Decimal(10) ** 9,
    "bn": Decimal(10) ** 9,
    "billion": Decimal(10) ** 9,
    "t": Decimal(10) ** 12,
    "tn": Decimal(10) ** 12,
    "trillion": Decimal(10) ** 12,
}
_NUMBER = re.compile(
    r"^(?P<sign>[+\-−]?)\s*(?:\$|usd\s*)?(?P<digits>\d[\d,]*(?:\.\d+)?|\.\d+)\s*"
    r"(?P<scale>k|thousand|mn|m|million|bn|b|billion|tn|t|trillion)?\s*%?$",
    re.I,
)
_HAS_DIGIT = re.compile(r"\d")
_SPAN_NUMBER = re.compile(
    r"(\d[\d,]*(?:\.\d+)?|\.\d+)(?:\s*(k|thousand|mn|m|million|bn|b|billion|tn|t|trillion)(?![a-z]))?",
    re.I,
)

UNITS: dict[ClaimType, tuple[Unit, ...]] = {
    "price": ("usd",),
    "mcap": ("usd",),
    "total_mcap": ("usd",),
    "ath": ("usd",),
    "rwa_avg_price": ("usd",),
    "change": ("pct",),
    "btc_dominance": ("pct",),
    "fear_greed": ("index", "pts"),
    "altseason": ("index", "pts"),
    "rank": ("rank",),
    "rwa_premium": ("pct", "bps"),
}
POSITIVE = {"price", "mcap", "total_mcap", "ath", "rwa_avg_price"}
BOUNDED_0_100 = {"fear_greed", "btc_dominance", "altseason"}

_VOCAB = sorted(
    {
        *COIN_ALIASES,
        *RWA_ALIASES,
        "crypto",
        "token",
        "coin",
        "market cap",
        "mcap",
        "dominance",
        "fear & greed",
        "fear and greed",
        "altcoin",
        "altseason",
        "ath",
        "all-time high",
        "satoshi",
        "sats",
        "defi",
        "stablecoin",
    },
    key=len,
    reverse=True,
)
_CRYPTO = re.compile(r"[$%]|\b(" + "|".join(re.escape(w) for w in _VOCAB) + r")\b", re.I)


@dataclass(frozen=True)
class ValidationResult:
    """Validated claims in text order, what was dropped, and the withheld decision."""

    claims: list[Claim]
    dropped: list[DroppedClaim]
    withheld: bool
    withheld_reason: str | None


def parse_number(value: Any) -> Decimal | None:
    """'97K' → 97000, '$1.93 trillion' → 1.93e12, '−3%' → −3; numbers pass through."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float | Decimal):
        return Decimal(str(value))
    if not isinstance(value, str):
        return None
    match = _NUMBER.match(value.strip())
    if match is None:
        return None
    try:
        number = Decimal(match["digits"].replace(",", ""))
    except InvalidOperation:  # pragma: no cover - the regex only admits valid digits
        return None
    if match["scale"]:
        number *= _SCALE[match["scale"].lower()]
    return -number if match["sign"] in ("-", "−") else number


MARKET_WIDE = {"total_mcap", "btc_dominance", "fear_greed", "altseason"}
_CLAUSE_BREAK = re.compile(r"[.;!?](?=\s|$)|,\s|\s(?:and|but|while)\s", re.I)
# a price after one of these words (in its own clause) is a threshold, a low/high, a weekly
# close or a fall to a level; one followed by "from its high" is a drawdown. Both are shapes v1
# doesn't check (SPEC §3 `other`); the rule extractor knows the same shapes.
_OTHER_BEFORE = re.compile(
    r"\b(?:under|below|above|beneath|tested|tests|as low as|as high as|"
    r"low of|high of|the week|weekly close)\b"
    r"|\b(?:crash|drop|plung|dump|tumbl|dip|slid|sank|sink)\w*\s+to\b",
    re.I,
)
_ATH_BEFORE = re.compile(r"\b(?:all-time high|ATH)\b", re.I)
_RWA_SYMBOLS = set(RWA_ALIASES.values())
_PEAK_AFTER = re.compile(
    r"^\s*(?:from|off|below)\s+(?:its|their|the)\s+[\w. ]{0,25}?(?:record high|all-time high|"
    r"high|peak|top|ATH)\b",
    re.I,
)


def _starts(span: str, text: str) -> list[int]:
    """Where `span` occurs in `text`, without overlaps ([0] if it doesn't occur)."""
    found: list[int] = []
    at = text.find(span)
    while at >= 0 and span:
        found.append(at)
        at = text.find(span, at + len(span))
    return found or [0]


def _clause(span: str, text: str, start: int) -> tuple[str, str]:
    """(clause up to the end of `span` at `start`, clause after it); split at . ; ! ? , and/but/
    while."""
    end = start + len(span)
    left = max((m.end() for m in _CLAUSE_BREAK.finditer(text, 0, start)), default=0)
    right = next((m.start() for m in _CLAUSE_BREAK.finditer(text, end)), len(text))
    return text[left:end], text[end:right]


_FIRST_NUMBER = re.compile(r"[+\-−]?\d")


def _falling(span: str, text: str, start: int) -> bool | None:
    """Direction stated right before the claim's number, in its own clause: an explicit sign
    wins, else the change verb ("down about 4.7%"); None if the text states neither."""
    before, _ = _clause(span, text, start)
    number = _FIRST_NUMBER.search(span)
    prefix = before[: len(before) - len(span)] + span[: number.start() if number else 0]
    if number and span[number.start()] in "+-−":
        return span[number.start()] != "+"
    verb = CHANGE_VERB.search(prefix)
    return None if verb is None else verb["verb"].lower() in NEGATIVE_VERBS


def _price_shape(span: str, text: str, start: int) -> ClaimType | None:
    """`ath` or `other` if the price's own clause makes it one, None for a plain price."""
    before, after = _clause(span, text, start)
    if _ATH_BEFORE.search(before):
        return "ath"
    if _OTHER_BEFORE.search(before) or _PEAK_AFTER.match(after):
        return "other"
    return None


def reshape(claim: Claim, cleaned_text: str, occurrence: int = 0) -> Claim:
    """Deterministic fixes to an extractor's claim shape (T2.3, from the live eval):
    market-wide types have no subject; a market cap without a coin is the total market cap;
    a % change without a coin is `other` (total-market-cap moves aren't checked); a price in a
    threshold / low / weekly-close clause is `other`; after "all-time high" it is `ath`; for a
    tokenized asset (GOLD, NVDA…) it is `rwa_avg_price`; a change's sign follows the words
    ("down about 4.7%" is −4.7). Returns the same object if unchanged.

    When the span text occurs more than once, `occurrence` says which one this claim is (the
    n-th claim with that span, in the extractor's order); a price stays a price if any of its
    occurrences is in a plain clause, since the extractor may have skipped the other ones."""
    update: dict[str, Any] = {}
    starts = _starts(claim.span, cleaned_text)
    own = starts[min(occurrence, len(starts) - 1)]
    if claim.type in MARKET_WIDE and claim.subject is not None:
        update["subject"] = None
    elif claim.type == "mcap" and claim.subject is None:
        update["type"] = "total_mcap"
    elif claim.type == "change" and claim.subject is None:
        update |= {"type": "other", "window": None}
    elif claim.type == "change":
        falling = _falling(claim.span, cleaned_text, own)
        if falling is not None and claim.value != 0 and falling != (claim.value < 0):
            update["value"] = -claim.value  # the sign the words state (T2.3 holdout r-003)
    elif claim.type == "price" and (claim.subject or "").upper() in _RWA_SYMBOLS:
        update["type"] = "rwa_avg_price"  # a tokenized asset's price is CMC's RWA average
    elif claim.type == "price":
        shapes = [_price_shape(claim.span, cleaned_text, at) for at in starts]
        if None not in shapes:
            update["type"] = shapes[starts.index(own)]
    return claim.model_copy(update=update) if update else claim


def value_in_span(value: Decimal, span: str) -> bool:
    """True if |value| is a number written in the span, as is or scaled ("$97K" → 97, 97000).

    The sign comes from words ("down 3%"), so only the magnitude is compared. This stops an
    extractor from attaching a number the text never states to a real span (review S11).
    """
    size = abs(value)
    for match in _SPAN_NUMBER.finditer(span):
        number = Decimal(match[1].replace(",", ""))
        found = [number]
        if match[2]:
            found.append(number * _SCALE[match[2].lower()])
        if size in found:
            return True
    return False


def sanity_error(claim: Claim) -> str | None:
    """Why a claim's value or unit is implausible, or None."""
    allowed = UNITS.get(claim.type)
    if allowed is not None and claim.unit not in allowed:
        return f"unit '{claim.unit}' does not fit type '{claim.type}'"
    if claim.type in POSITIVE and claim.value <= 0:
        return "value must be positive"
    if claim.type in BOUNDED_0_100 and not 0 <= claim.value <= 100:
        return "value must be between 0 and 100"
    if claim.type == "rank" and (claim.value < 1 or claim.value != claim.value.to_integral()):
        return "rank must be a whole number ≥ 1"
    if claim.type == "change" and claim.value <= -100:
        return "a fall cannot exceed 100%"
    return None


def crypto_numbers(text: str) -> bool:
    """True if the text has a number and crypto vocabulary ($, %, coin names, metrics)."""
    return bool(_HAS_DIGIT.search(text)) and bool(_CRYPTO.search(text))


def consistency(claims: Sequence[Claim], cleaned_text: str, guard: GuardReport) -> str | None:
    """The withheld reason (CLAUDE.md §4.9, option b), or None."""
    if claims:
        return None
    if crypto_numbers(cleaned_text):
        return "The text has crypto numbers but no claim could be extracted."
    if guard.flagged and _HAS_DIGIT.search(cleaned_text):
        return "The text tried to manipulate the checker and no claim could be extracted."
    return None


def _drop(raw: Mapping[str, Any], reason: str) -> DroppedClaim:
    return DroppedClaim(span=str(raw.get("span", ""))[:200], reason=reason)


def validate(
    raw_claims: Sequence[Mapping[str, Any]], cleaned_text: str, guard: GuardReport
) -> ValidationResult:
    """Turn raw extractor output into trusted Claims (or drops) and decide `withheld`."""
    kept: list[Claim] = []
    dropped: list[DroppedClaim] = []
    seen: set[tuple[str, str, str, str]] = set()
    occurrence: Counter[str] = Counter()  # the n-th claim with a span is its n-th occurrence
    for raw in raw_claims:
        data = dict(raw)
        number = parse_number(data.get("value"))
        if number is None:
            dropped.append(_drop(raw, "value is not a number"))
            continue
        data["value"] = number
        try:
            claim = Claim.model_validate(data)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(p) for p in first["loc"]) or "claim"
            dropped.append(_drop(raw, f"schema: {where}: {first['msg']}"))
            continue
        if claim.span not in cleaned_text:
            dropped.append(_drop(raw, "span is not in the text (span rule)"))
            continue
        claim = reshape(claim, cleaned_text, occurrence[claim.span])
        occurrence[claim.span] += 1
        problem = sanity_error(claim)
        if problem is not None:
            dropped.append(_drop(raw, f"sanity: {problem}"))
            continue
        if not value_in_span(claim.value, claim.span):
            dropped.append(_drop(raw, f"value {claim.value} is not a number in the span"))
            continue
        key = (claim.type, (claim.subject or "").upper(), claim.window or "", claim.span)
        if key in seen:
            dropped.append(_drop(raw, "duplicate"))
            continue
        seen.add(key)
        kept.append(claim)
    kept.sort(key=lambda c: cleaned_text.find(c.span))
    reason = consistency(kept, cleaned_text, guard)
    return ValidationResult(
        claims=kept, dropped=dropped, withheld=reason is not None, withheld_reason=reason
    )
