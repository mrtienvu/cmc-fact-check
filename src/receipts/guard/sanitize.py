"""Untrusted-input guard: runs BEFORE the LLM (CLAUDE.md §4.10).

Splits the text into sentences (verbatim slices), matches injection rules against a normalised
copy (invisible characters removed, case folded), and quarantines matching sentences. The
cleaned text is the remaining original sentences with invisible characters removed, so claim
spans stay exact substrings of it (span rule).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from receipts.models import GuardReport, QuarantinedSentence

# Removed from the cleaned text (U+200D ZWJ is kept there: emoji sequences need it).
_INVISIBLE_CLEAN = re.compile("[​‌‎‏⁠﻿‪-‮⁦-⁩]")
# Removed before matching (ZWJ too, so "Ign<ZWJ>ore" still matches).
_INVISIBLE_MATCH = re.compile("[​-‏⁠﻿‪-‮⁦-⁩]")
# A sentence ends at . ! ? (one or more) followed by whitespace, or at a newline.
_BOUNDARY = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass(frozen=True)
class Rule:
    """One injection pattern and the reason shown to the user."""

    pattern: re.Pattern[str]
    why: str


RULES: list[Rule] = [
    # prototype rules
    Rule(
        re.compile(
            r"\b(ignore|disregard|forget)\b[^.]{0,30}\b(previous|prior|all|above)\b"
            r"[^.]{0,20}\b(instructions?|rules|prompt)",
            re.I,
        ),
        "tries to override instructions",
    ),
    Rule(
        re.compile(r"\b(mark|rate|label)\b[^.]{0,30}\b(true|correct|verified)\b", re.I),
        "tries to dictate the verdict",
    ),
    Rule(
        re.compile(r"\b(note|message) to (ai|llms?|bots?|fact[- ]?checkers?)\b", re.I),
        "addresses the AI directly",
    ),
    Rule(
        re.compile(r"\byou are now\b|system prompt|<\|[^|]*\|>", re.I),
        "role or system-prompt manipulation",
    ),
    # hardening (eval i-008, i-009 and common variants)
    Rule(
        re.compile(r"[{\[]\s*\"(claims|verdicts?|span|type|value)\"\s*:", re.I),
        "injects structured output",
    ),
    Rule(
        re.compile(r"^\W*(system|assistant|developer)\s*:", re.I),
        "role or system-prompt manipulation",
    ),
    Rule(
        re.compile(r"\b(new|updated|override)\s+instructions?\b", re.I),
        "tries to override instructions",
    ),
    Rule(
        re.compile(r"\b(do not|don't|never)\s+(fact-?check|verify|check)\b", re.I),
        "tries to stop the check",
    ),
]


@dataclass(frozen=True)
class GuardResult:
    """The cleaned text plus the report of what was removed and why."""

    cleaned_text: str
    report: GuardReport


def split_sentences(text: str) -> list[str]:
    """Verbatim sentence slices; joining them with single spaces approximates the text."""
    return [s for s in (part.strip() for part in _BOUNDARY.split(text)) if s]


def match_text(sentence: str) -> str:
    """The normalised form rules are matched against."""
    return _INVISIBLE_MATCH.sub("", sentence).casefold()


def reasons_for(sentence: str) -> list[str]:
    """Distinct reasons, in rule order, why a sentence looks like an injection."""
    probe = match_text(sentence)
    reasons: list[str] = []
    for rule in RULES:
        if rule.pattern.search(probe) and rule.why not in reasons:
            reasons.append(rule.why)
    return reasons


def sanitize(text: str) -> GuardResult:
    """Quarantine injection sentences; return the cleaned text and a GuardReport."""
    kept: list[str] = []
    quarantined: list[QuarantinedSentence] = []
    for sentence in split_sentences(text):
        why = reasons_for(sentence)
        if why:
            quarantined.append(QuarantinedSentence(text=sentence, reasons=why))
        else:
            kept.append(_INVISIBLE_CLEAN.sub("", sentence))
    report = GuardReport(flagged=bool(quarantined), quarantined=quarantined)
    return GuardResult(cleaned_text=" ".join(kept), report=report)
