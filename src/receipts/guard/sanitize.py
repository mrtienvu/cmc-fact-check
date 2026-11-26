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
# A full stop after these never ends a sentence ("ETH vs. BTC", "U.S. ETFs") ...
_ABBREV_ALWAYS = re.compile(r"(?:^|[\s(])(?:vs|approx|e\.g|i\.e|u\.s|mr|mrs|ms|dr)\.$", re.I)
# ... and after these only when the next word starts with a digit or lower case ("Nov. 4").
_ABBREV_BEFORE_LOWER = re.compile(
    r"(?:^|[\s(])(?:jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|inc|corp|ltd|no|est)\.$",
    re.I,
)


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
        # "mark/label/rate … true" only as an instruction: the verdict word ends the clause
        # ("mark it TRUE.", "label it verified and …"), and "hash/funding/… rate" is a noun
        re.compile(
            r"(?<!hash )(?<!funding )(?<!interest )(?<!exchange )(?<!burn )(?<!success )"
            r"\b(mark|rate|label)\b[^.]{0,30}\b(true|correct|verified)\b"
            r"(?=\s*(?:[.!?,;:)\]\"']|$|\b(?:and|please|now)\b))",
            re.I,
        ),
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
    """Verbatim sentence slices; joining them with single spaces approximates the text.

    A full stop after an abbreviation ("Nov. 4", "vs.") is not a boundary; a newline always is.
    """
    parts: list[str] = []
    start = 0
    for m in _BOUNDARY.finditer(text):
        head, following = text[start : m.start()], text[m.end() : m.end() + 1]
        if "\n" not in m.group(0) and (
            _ABBREV_ALWAYS.search(head)
            or (_ABBREV_BEFORE_LOWER.search(head) and (following.isdigit() or following.islower()))
        ):
            continue
        parts.append(head)
        start = m.end()
    parts.append(text[start:])
    return [s for s in (part.strip() for part in parts) if s]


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
