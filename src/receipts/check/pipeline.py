"""The check pipeline (SPEC §4): guard → extract → validate → resolve/fetch → check → receipt.

The extractor (LLM or rules) only proposes claims; validation decides which survive, and the
pure checkers decide every verdict. In MOCK_MODE "today" is the fixture set's date.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any

from receipts.check.checkers import DASH, Observation, check_claim, claimed_display
from receipts.check.fetch import Fetcher
from receipts.check.tolerances import load_tolerances
from receipts.cmc.client import CmcClient
from receipts.config import Settings
from receipts.extract import rules
from receipts.extract.llm import Extraction, LlmExtractor, build_extractor
from receipts.extract.validate import validate
from receipts.formatting import format_date
from receipts.guard.sanitize import GuardResult, sanitize
from receipts.models import (
    CheckResult,
    Claim,
    ExtractionReport,
    GuardReport,
    Receipt,
    Verdict,
    summarize,
)
from receipts.resolve.timing import effective_date
from receipts.store import db

logger = logging.getLogger(__name__)

Extractor = Callable[[str, date], Sequence[Mapping[str, Any]]]
# The CMC stage stops this long before CHECK_TIMEOUT_S (at most a tenth of it), leaving time to
# read the plan and save the receipt.
RECEIPT_MARGIN_S = 3.0
NO_LLM_KEY = "no LLM key configured"
GUARD_OFF_NOTE = "Demo: the guard layer was switched off for this check."


class DailyBudgetReached(Exception):
    """Today's live CMC credits reached DAILY_CREDIT_BUDGET: no new checks until 00:00 UTC."""

    def __init__(self, budget: int) -> None:
        super().__init__(
            f"Receipts has used today's CoinMarketCap credit budget ({budget} credits), so it "
            "can't run new checks right now. Checks resume at 00:00 UTC."
        )


class CheckTimedOut(Exception):
    """The whole check exceeded CHECK_TIMEOUT_S: answer now instead of leaving the UI hanging."""

    def __init__(self, seconds: float) -> None:
        super().__init__(
            f"This check took longer than {seconds:g} seconds, so it was stopped. "
            "CoinMarketCap or the AI model may be slow right now; try again in a minute."
        )


FAILED_RULE = (
    "This claim couldn't be checked because of an unexpected problem with the data; "
    "the other claims are not affected."
)


def cmc_slow_note(n: int) -> str:
    """The receipt note when the CMC stage ran out of time with `n` claims left."""
    claims = "claim was" if n == 1 else "claims were"
    return (
        f"CoinMarketCap was too slow to answer in time, so {n} {claims} not checked. "
        "Try again in a minute."
    )


def failed_result(claim: Claim) -> CheckResult:
    """The result for a claim whose check raised: never fail the whole receipt (review B2)."""
    return CheckResult(
        claim=claim,
        verdict="cant_check",
        claimed_display=claimed_display(claim),
        actual_display=DASH,
        diff_display=DASH,
        rule=FAILED_RULE,
        reason="no_data",
        evidence=[],
    )


def new_receipt_id() -> str:
    """Short url-safe id, e.g. r_7Kq2mXa1."""
    return "r_" + secrets.token_urlsafe(6)


def headline(summary: Mapping[Verdict, int], n: int) -> str:
    """The prototype's headline() (wording kept, CLAUDE.md §4.16)."""
    if n == 0:
        return "No number-based crypto claims found."
    good = summary["correct"] + summary["roughly_right"]
    wrong, old, na = summary["wrong"], summary["outdated"], summary["cant_check"]
    if wrong == 0 and old == 0 and good > 0:
        return f"Holds up: {good} of {n} claims check out."
    if old > 0 and wrong == 0 and good == 0:
        tail = f"; {na} can't be checked." if na else "."
        return (
            f"True when written, but outdated now: {old} of {n} claims no longer match "
            f"today's data{tail}"
        )
    if wrong >= n / 2:
        return f"Mostly wrong: {wrong} of {n} claims don't match CoinMarketCap data."
    parts = [f"{good} of {n} check out"]
    parts += [f"{wrong} wrong"] if wrong else []
    parts += [f"{old} outdated"] if old else []
    parts += [f"{na} can't be checked"] if na else []
    return "Mixed: " + ", ".join(parts) + "."


class Pipeline:
    """Runs checks. One instance per app; safe to reuse across checks (CMC cache shared)."""

    def __init__(
        self,
        settings: Settings,
        client: CmcClient,
        *,
        conn: sqlite3.Connection | None = None,
        extractor: LlmExtractor | Extractor | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        id_factory: Callable[[], str] = new_receipt_id,
    ) -> None:
        self.settings, self.client, self.conn = settings, client, conn
        self.extractor = extractor or build_extractor(settings) or rules.extract
        self.clock, self.id_factory = clock, id_factory
        self.fetcher = Fetcher(client, conn=conn)
        self.tolerances = load_tolerances(settings.tolerance_overrides)

    async def extract(self, cleaned_text: str, written: date) -> Extraction:
        """Raw claims from the LLM extractor (it falls back itself) or a plain rule function.

        The LLM extractor keeps its own time budget (LLM_BUDGET_S), then the rules answer.
        """
        if isinstance(self.extractor, LlmExtractor):
            return await self.extractor.extract(cleaned_text, written)
        raw = [dict(c) for c in self.extractor(cleaned_text, written)]
        reason = None if self.settings.mock_mode else NO_LLM_KEY
        return Extraction(raw, "rules", fallback_reason=reason)

    def today(self) -> date:
        """The fixture set's date in MOCK_MODE, else today's UTC date."""
        fixture_today = getattr(self.client.fixtures, "today", None)
        if self.settings.mock_mode and isinstance(fixture_today, date):
            return fixture_today
        return self.clock().astimezone(UTC).date()

    def _check_budget(self, today: date) -> None:
        """Refuse a new check once today's live credits reach the budget (live mode only)."""
        budget = self.settings.daily_credit_budget
        if self.settings.mock_mode or self.conn is None or budget == 0:
            return
        if db.live_credits_on(self.conn, today) >= budget:
            raise DailyBudgetReached(budget)

    def _written(self, written: date, today: date) -> tuple[date, list[str]]:
        """A written date after today: the demo day in MOCK_MODE; +1 day (time zones) → today."""
        if written <= today:
            return written, []
        if self.settings.mock_mode:
            return today, [
                f"Demo mode: CoinMarketCap data is frozen at {format_date(today)}, so the post "
                "was checked as of that day."
            ]
        if (written - today).days == 1:
            return today, [
                f"The post's date ({format_date(written)}) is ahead of UTC, probably a time "
                f"zone; it was checked as of {format_date(today)}."
            ]
        raise ValueError(f"written_at {written.isoformat()} is in the future")

    async def check(
        self,
        text: str,
        written_at: date | None = None,
        source: str | None = None,
        *,
        guard: bool = True,
    ) -> Receipt:
        """Check one text and return (and store, if a DB is attached) its Receipt.

        The whole pipeline is bounded by CHECK_TIMEOUT_S. The CMC stage stops a little before
        it, and the claims it didn't reach become "can't check" (cmc_unavailable); only a hang
        elsewhere raises `CheckTimedOut`, so the API can answer before the web UI's 60 s abort.
        `guard=False` (the demo switch; the API allows it only with DEMO_TOGGLES) skips the
        guard. Verdicts are still computed by code, and the consistency rule still applies.
        """
        limit = self.settings.check_timeout_s
        deadline = asyncio.get_running_loop().time() + limit
        try:
            async with asyncio.timeout_at(deadline) as cm:
                return await self._check(text, written_at, source, guard=guard, deadline=deadline)
        except TimeoutError:
            if not cm.expired():  # raised inside, not our deadline
                raise
            logger.warning("check timed out after %g s (CHECK_TIMEOUT_S)", limit)
            raise CheckTimedOut(limit) from None

    async def _observe_all(
        self, claims: Sequence[Claim], written: date, today: date, deadline: float
    ) -> tuple[list[CheckResult], list[str]]:
        """Check each claim against CMC until `deadline`; the rest are cmc_unavailable."""
        results: list[CheckResult] = []
        notes: list[str] = []
        for i, claim in enumerate(claims):
            day = effective_date(written, claim.as_of)
            try:
                async with asyncio.timeout_at(deadline) as cm:
                    obs = await self.fetcher.observe(claim, day, today)
                result = check_claim(claim, obs, self.tolerances, day=day, today=today)
                if obs.note and obs.note not in notes:  # e.g. which coin a ticker means
                    notes.append(obs.note)
            except TimeoutError:
                if not cm.expired():  # raised inside the fetch, not our deadline
                    result = failed_result(claim)
                else:
                    left = claims[i:]
                    logger.warning(
                        "CoinMarketCap stage ran out of time; %d claim(s) not checked", len(left)
                    )
                    slow = Observation(unavailable="cmc_unavailable")
                    for rest in left:
                        d = effective_date(written, rest.as_of)
                        results.append(check_claim(rest, slow, self.tolerances, day=d, today=today))
                    return results, [*notes, cmc_slow_note(len(left))]
            except Exception:  # one bad claim must not fail the receipt (review B2)
                result = failed_result(claim)
            results.append(result)
        return results, notes

    async def _check(
        self,
        text: str,
        written_at: date | None,
        source: str | None,
        *,
        guard: bool,
        deadline: float,
    ) -> Receipt:
        """The work of one check (see `check`, which adds the deadline)."""
        if not text.strip():
            raise ValueError("text is empty")
        if len(text) > self.settings.max_text_chars:
            raise ValueError(f"text is longer than {self.settings.max_text_chars} characters")
        today = self.today()
        self._check_budget(today)
        written, notes = self._written(written_at or today, today)
        guarded = sanitize(text) if guard else GuardResult(cleaned_text=text, report=GuardReport())
        if not guard:
            notes = [*notes, GUARD_OFF_NOTE]
        extraction = await self.extract(guarded.cleaned_text, written)
        validated = validate(extraction.claims, guarded.cleaned_text, guarded.report)
        results: list[CheckResult] = []
        if not validated.withheld:
            margin = min(RECEIPT_MARGIN_S, self.settings.check_timeout_s / 10)
            results, found = await self._observe_all(
                validated.claims, written, today, deadline - margin
            )
            notes = [*notes, *(n for n in found if n not in notes)]
        summary = summarize(results)
        title = (
            f"Result withheld: {validated.withheld_reason}"
            if validated.withheld
            else headline(summary, len(results))
        )
        receipt = Receipt(
            id=self.id_factory(),
            text=text,
            cleaned_text=guarded.cleaned_text,
            written_at=written,
            source=source,
            checked_at=self.clock().astimezone(UTC).isoformat(timespec="seconds"),
            plan=await self.client.plan(),
            guard=guarded.report,
            extraction=ExtractionReport(
                extractor=extraction.extractor,
                model=extraction.model,
                fallback_reason=extraction.fallback_reason,
                dropped=validated.dropped,
            ),
            withheld=validated.withheld,
            withheld_reason=validated.withheld_reason,
            results=results,
            summary=summary,
            headline=title,
            notes=notes,
        )
        if self.conn is not None:
            db.save_receipt(self.conn, receipt)
        return receipt
