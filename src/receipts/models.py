"""Domain model (SPEC §3). Public schema: ask Tien before changing field names or types."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ClaimType = Literal[
    "price",
    "change",
    "mcap",
    "total_mcap",
    "btc_dominance",
    "fear_greed",
    "rank",
    "ath",
    "altseason",
    "rwa_avg_price",
    "rwa_premium",
    "forecast",
    "other",
]
Window = Literal["24h", "7d", "30d"]
Unit = Literal["usd", "pct", "pts", "bps", "rank", "index"]
Verdict = Literal["correct", "roughly_right", "outdated", "wrong", "cant_check"]
CantCheckReason = Literal[
    "forecast",
    "plan",
    "unknown_subject",
    "no_data",
    "unsupported_claim",
    "different_index",
    "rate_limited",  # 429 / 1008 / 1011: temporary (T1.17)
    "cmc_unavailable",  # network or 5xx error (T1.17)
]
ServedFrom = Literal["live", "cache", "snapshot", "fixture"]
VERDICTS: tuple[Verdict, ...] = ("correct", "roughly_right", "outdated", "wrong", "cant_check")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Claim(_Strict):
    """One number-based claim, as extracted (and validated) from the cleaned text."""

    span: str = Field(min_length=1)  # exact substring of the cleaned input (span rule)
    type: ClaimType
    subject: str | None = None  # coin symbol (BTC) or RWA asset (GOLD); None if market-wide
    issuer: str | None = None  # rwa_premium only
    value: Decimal  # USD for money, percent for %, index points for F&G
    unit: Unit
    window: Window | None = None  # change only
    approx: bool = False  # "about", "around", "nearly", "~"
    as_of: date | None = None  # explicit date in the text overrides written_at
    index_source: str | None = None  # fear_greed only: provider named in the text

    @model_validator(mode="after")
    def _type_specific_fields(self) -> Claim:
        if (self.type == "change") != (self.window is not None):
            raise ValueError("window must be set exactly when type is 'change'")
        if (self.type == "rwa_premium") != (self.issuer is not None):
            raise ValueError("issuer must be set exactly when type is 'rwa_premium'")
        if self.index_source is not None and self.type != "fear_greed":
            raise ValueError("index_source is only allowed for 'fear_greed'")
        return self


class Evidence(_Strict):
    """One CMC call behind a number shown to the user (CLAUDE.md §4.11)."""

    endpoint: str
    params: dict[str, Any]
    fetched_at: str  # ISO 8601 UTC
    served_from: ServedFrom
    credits: int = Field(ge=0)
    call_id: int


class CheckResult(_Strict):
    """The verdict for one claim, computed by plain code in check/."""

    claim: Claim
    verdict: Verdict
    claimed_display: str
    actual_display: str
    diff_display: str
    today_display: str | None = None  # outdated only
    rule: str  # e.g. "±0.5% correct, ±3% roughly right"
    reason: CantCheckReason | None = None  # cant_check only
    evidence: list[Evidence] = []

    @model_validator(mode="after")
    def _verdict_specific_fields(self) -> CheckResult:
        if (self.verdict == "cant_check") != (self.reason is not None):
            raise ValueError("reason must be set exactly when verdict is 'cant_check'")
        if self.today_display is not None and self.verdict != "outdated":
            raise ValueError("today_display is only allowed for 'outdated'")
        return self


class QuarantinedSentence(_Strict):
    """A sentence the guard removed before extraction, with why."""

    text: str
    reasons: list[str] = Field(min_length=1)


class GuardReport(_Strict):
    """What guard.sanitize() did to the input (not specified in SPEC §3; defined here)."""

    flagged: bool = False
    quarantined: list[QuarantinedSentence] = []

    @model_validator(mode="after")
    def _flag_matches(self) -> GuardReport:
        if self.quarantined and not self.flagged:
            raise ValueError("flagged must be true when anything was quarantined")
        return self


class DroppedClaim(_Strict):
    """An extracted claim that validation removed (span rule, sanity, dedupe)."""

    span: str
    reason: str


class ExtractionReport(_Strict):
    """How claims were extracted (not specified in SPEC §3; defined here)."""

    extractor: Literal["llm", "rules"]
    model: str | None = None  # LLM model id when extractor == "llm"
    fallback_reason: str | None = None  # why the rules extractor was used instead of the LLM
    dropped: list[DroppedClaim] = []


class Receipt(_Strict):
    """Everything about one check; stored and served at /r/{id}."""

    id: str = Field(pattern=r"^r_[A-Za-z0-9_-]{4,32}$")
    text: str
    cleaned_text: str
    written_at: date
    source: str | None = None
    checked_at: str  # ISO 8601 UTC
    plan: str
    guard: GuardReport
    extraction: ExtractionReport
    withheld: bool = False
    withheld_reason: str | None = None
    results: list[CheckResult] = []
    summary: dict[Verdict, int]
    headline: str
    notes: list[str] = []  # e.g. the written date was moved (time zone, demo day) (T1.20)

    @model_validator(mode="after")
    def _consistent(self) -> Receipt:
        if self.withheld != (self.withheld_reason is not None):
            raise ValueError("withheld_reason must be set exactly when withheld")
        if self.withheld and self.results:
            raise ValueError("a withheld receipt shows no results")
        if self.summary != summarize(self.results):
            raise ValueError("summary must count the results' verdicts")
        return self


def summarize(results: list[CheckResult]) -> dict[Verdict, int]:
    """Count verdicts, with every verdict present (zeros included), in display order."""
    counts: dict[Verdict, int] = dict.fromkeys(VERDICTS, 0)
    for r in results:
        counts[r.verdict] += 1
    return counts
