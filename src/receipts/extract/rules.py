"""Rule-based claim extractor: fallback when no LLM is available, and a test oracle.

A hardened port of the prototype's extract(). Works sentence by sentence on the CLEANED text
(after the guard) and returns raw claim dicts; validate.py decides what survives. Spans are
always slices of the text, so the span rule holds by construction.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from typing import Any

from receipts.guard.sanitize import split_sentences
from receipts.models import Window
from receipts.resolve.entities import COIN_ALIASES, RWA_ALIASES
from receipts.resolve.timing import parse_window

Raw = dict[str, Any]
MINUS = "−"
_NUM = r"\d[\d,]*(?:\.\d+)?"
_SCALE = r"(?:trillion|billion|million|thousand|tn|bn|mn|[kKmMbBtT])\b"
MONEY = re.compile(rf"(?:\$\s?|\bUSD\s?)(?P<num>{_NUM})(?:\s?(?P<scale>{_SCALE}))?", re.I)
BARE_K = re.compile(rf"\b(?P<num>{_NUM})(?P<scale>[kK])\b")
PCT = re.compile(
    rf"(?:(?P<sign>[+\-{MINUS}])\s?)?(?P<num>\d+(?:\.\d+)?)\s?(?:%|percent\b|per cent\b)", re.I
)
APPROX = re.compile(
    r"\b(about|around|roughly|nearly|almost|near|approximately|approx|"
    r"circa)\b|~",
    re.I,
)
# A month is a full name or an exact abbreviation ("Nov.", "Sept"), never a word that merely
# starts like one ("declined", "markets"); "May" only capitalised ("may" is a verb).
MONTH = (
    r"(?:january|february|march|april|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec|(?-i:May))\b\.?"
)
FUTURE = re.compile(
    rf"\b(will|next stop|target|soon|by {MONTH}|by (summer|winter|spring|autumn|fall|"
    r"year[- ]end|end of|next|q[1-4]|20\d\d)\b)",
    re.I,
)
_COIN_WORDS = sorted(COIN_ALIASES, key=len, reverse=True)
COIN = re.compile(r"(?<![\w$])\$?(" + "|".join(re.escape(w) for w in _COIN_WORDS) + r")\b", re.I)
_RWA_WORDS = sorted((w for w in RWA_ALIASES if w != "xau"), key=len, reverse=True)
RWA = re.compile(r"\b(" + "|".join(re.escape(w) for w in _RWA_WORDS) + r")\b", re.I)
ISSUER = re.compile(r"\bIssuer ([A-Z])\b")

FNG = re.compile(r"fear\s*(?:&|and)\s*greed(?:\s+index)?\D{0,40}?(?P<num>\d{1,3})\b", re.I)
FNG_READING = re.compile(r"(?:fear|greed)\W{0,3}\s+reading of\s+(?P<num>\d{1,3})\b", re.I)
FNG_SOURCES = re.compile(r"\b(alternative\.me|alternative me|cnn)\b", re.I)
DOMINANCE = re.compile(rf"(?:bitcoin|btc)(?:'s)?\s+dominance\D{{0,25}}?(?P<num>{_NUM})\s?%", re.I)
MCAP = re.compile(
    r"\b(?P<lead>(?:total\s+)?(?:crypto(?:currency)?\s+|global\s+)?)"
    r"(?:market\s+)?cap(?:italization)?\b(?P<gap>[^$\d.]{0,30}?)$",
    re.I,
)
RANK = re.compile(r"(?:ranked\s+)?#\s?(?P<num>\d{1,4})\b")
ALTSEASON = re.compile(r"altcoin season(?: index)?\D{0,15}?(?P<num>\d{1,3})\b", re.I)
ATH = re.compile(r"(all-time high|\bATH\b)[^$]{0,15}$", re.I)
PREMIUM = re.compile(
    r"premium of\s+(?:\w+\s+)?(?P<num>\d+(?:\.\d+)?)\s?%|"
    r"(?P<num2>\d+(?:\.\d+)?)\s?%\s+(?P<dir>above|below) the average|"
    r"(?P<num3>\d+(?:\.\d+)?)\s?%\s+discount",
    re.I,
)
CHANGE_VERB = re.compile(
    r"\b(?P<verb>up|down|gained|gains|lost|loses|rose|rises|fell|falls|increased|increases|"
    r"decreased|decreases|"
    r"dropped|drops|climbed|climbs|slipped|jumped|surged|plunged|sank|"
    r"declined|rallied)\s+(?:by\s+)?(?:\w+\s+)?$",
    re.I,
)
NEGATIVE_VERBS = {
    "down",
    "lost",
    "loses",
    "fell",
    "falls",
    "dropped",
    "drops",
    "slipped",
    "plunged",
    "sank",
    "declined",
    "decreased",
    "decreases",
}
THRESHOLD = re.compile(
    r"\b(under|below|above|beneath|tested|as low as|as high as|low of|"
    r"high of)\s+(?:\w+\s+)?$",
    re.I,
)
# T1.8c: numbers v1 doesn't check, extracted as `other` so they are shown (and not withheld)
NON_PRICE = re.compile(r"\b(volume|liquidat\w*|in-?flows?|out-?flows?|open interest)\b", re.I)
NON_PRICE_AFTER = re.compile(
    r"^\s+(?:in|of)\s+(?:\w+\s+){0,3}?(liquidat\w*|volume|in-?flows?|out-?flows?)\b", re.I
)
FROM_PEAK = re.compile(
    r"^\s*(?:from|below|off)\s+(?:its|their|the)\s+(?:[\w.]+\s+){0,3}?"
    r"(?:record high|all-time high|high|peak|top|ATH)\b",
    re.I,
)
DOWN_BEFORE = re.compile(rf"\b(?P<verb>down|off)\s*[-{MINUS}]?\s*$", re.I)
MOVE_TO = re.compile(
    r"\b(?P<verb>crash\w*|drop\w*|plung\w*|dump\w*|tumbl\w*|dip\w*|slid\w*|sank|sink\w*)"
    r"\s+to\s+(?:\w+\s+)?$",
    re.I,
)
PEAK_TO = re.compile(  # "from its Nov. 4 high to $62,081": the low after a fall from a peak
    r"\b(?:from|off)\s+(?:its|their|the)\s+(?:[\w.]+\s+){0,3}?"
    r"(?:record high|all-time high|high|peak|top|ATH)\s+(?P<to>to)\s+(?:\w+\s+)?$",
    re.I,
)
RANGE_TAIL = re.compile(rf"^\s?[-\u2013{MINUS}]\s?\$?{_NUM}")
WEEKLY = re.compile(r"\b(the week|weekly close)\b", re.I)
ODD_WINDOW = re.compile(r"^\s*(?:over|in)\s+(?:the\s+(?:past|last)\s+)?\d+\s+(hours?|days?)", re.I)
MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}
DATE_MD = re.compile(
    rf"\b(?P<mon>{MONTH})\s+(?P<day>\d{{1,2}})(?:,?\s+(?P<year>20\d\d))?\b(?!\s*%)", re.I
)
DATE_DM = re.compile(
    rf"\b(?:\d{{1,2}}\s+and\s+)?(?P<day>\d{{1,2}})\s+(?P<mon>{MONTH})(?:\s+(?P<year>20\d\d))?",
    re.I,
)


def _num(text: str, scale: str | None = None) -> str:
    return f"{text.replace(',', '')}{scale or ''}"


def explicit_date(sentence: str, written_at: date | None) -> date | None:
    """'As of November 8' / 'on 3 November 2026' / 'Nov. 16' → a date.

    Without a year, the year is written_at's, or the year before if that date would come after
    written_at (a post written on 3 Jan about "Dec 30" means last December)."""
    for rx in (DATE_MD, DATE_DM):
        m = rx.search(sentence)
        if m:
            year = int(m["year"]) if m["year"] else (written_at.year if written_at else None)
            if year is None:
                return None
            month, day = MONTHS[m["mon"][:3].lower()], int(m["day"])
            try:
                found = date(year, month, day)
                if not m["year"] and written_at is not None and found > written_at:
                    found = date(year - 1, month, day)
            except ValueError:
                return None
            return found
    return None


class _Sentence:
    """Extraction state for one sentence: claims plus consumed character ranges."""

    def __init__(self, text: str, carried: str | None, as_of: date | None) -> None:
        self.text, self.carried, self.as_of = text, carried, as_of
        self.claims: list[Raw] = []
        self.used: list[tuple[int, int]] = []

    def free(self, start: int, end: int) -> bool:
        return all(end <= a or start >= b for a, b in self.used)

    def coin_before(self, pos: int) -> tuple[str | None, int | None]:
        mentions = [
            (COIN_ALIASES[m.group(1).lower()], m.start()) for m in COIN.finditer(self.text, 0, pos)
        ]
        if not mentions:
            return self.carried, None
        subject, last = mentions[-1]
        first = min(p for sym, p in mentions if sym == subject and last - p <= 20)
        return subject, first

    def lead(self, end_of_lead: int, subject_pos: int | None, words: int = 3) -> int:
        if subject_pos is not None and end_of_lead - subject_pos <= 60:
            return subject_pos
        before = self.text[:end_of_lead]
        starts = [m.start() for m in re.finditer(r"\S+", before)]
        return starts[-words] if len(starts) >= words else (starts[0] if starts else 0)

    def add(self, start: int, end: int, ctype: str, value: str, unit: str, **kw: Any) -> None:
        span = self.text[start:end].strip(" ,;:(")
        if not span or not self.free(start, end):
            return
        claim: Raw = {
            "span": span,
            "type": ctype,
            "subject": kw.pop("subject", None),
            "value": value,
            "unit": unit,
            "approx": bool(APPROX.search(self.text[max(0, start - 12) : end])),
        }
        if self.as_of is not None and ctype not in ("forecast",):
            claim["as_of"] = self.as_of.isoformat()
        claim.update(kw)
        self.claims.append(claim)
        self.used.append((start, end))


def _market_wide(s: _Sentence) -> None:
    source = FNG_SOURCES.search(s.text)
    for rx in (FNG, FNG_READING):
        for m in rx.finditer(s.text):
            extra = {"index_source": source.group(1)} if source else {}
            s.add(m.start(), m.end("num"), "fear_greed", m["num"], "index", **extra)
    for m in DOMINANCE.finditer(s.text):
        s.add(m.start(), m.end(), "btc_dominance", m["num"], "pct")
    for m in ALTSEASON.finditer(s.text):
        s.add(m.start(), m.end("num"), "altseason", m["num"], "index")


def _rwa(s: _Sentence) -> str | None:
    asset_m = (
        None
        if COIN.search(s.text) and not re.search(r"tokeni[sz]ed", s.text, re.I)
        else RWA.search(s.text)
    )
    if asset_m is None:
        return None
    asset = RWA_ALIASES[asset_m.group(1).lower()]
    for m in PREMIUM.finditer(s.text):
        issuers = list(ISSUER.finditer(s.text, 0, m.start()))
        num = m["num"] or m["num2"] or m["num3"]
        negative = m["dir"] == "below" or m["num3"] is not None
        if issuers:
            nearest = issuers[-1]
            s.add(
                m.start(),
                m.end(),
                "rwa_premium",
                ("-" if negative else "") + num,
                "pct",
                subject=asset,
                issuer=nearest.group(1),
            )
    return asset


def _money(s: _Sentence, asset: str | None) -> None:
    future = FUTURE.search(s.text)
    matches = [(m.start(), m.end(), _num(m["num"], m["scale"])) for m in MONEY.finditer(s.text)]
    matches += [
        (m.start(), m.end(), _num(m["num"], m["scale"]))
        for m in BARE_K.finditer(s.text)
        if COIN.search(s.text, 0, m.start())
    ]
    for start, end, value in sorted(matches):
        before = s.text[:start]
        subject, spos = s.coin_before(start)
        mcap = MCAP.search(before)
        if mcap:
            ctype = (
                "mcap"
                if subject and not mcap["lead"].strip() and spos is not None
                else "total_mcap"
            )
            s.add(
                mcap.start(), end, ctype, value, "usd", subject=subject if ctype == "mcap" else None
            )
            continue
        if ATH.search(before):
            s.add(s.lead(start, spos), end, "ath", value, "usd", subject=subject)
            continue
        if _non_price(s, start, end, value, subject if spos is not None else None):
            continue
        if asset is not None and (subject is None or spos is None):
            s.add(s.lead(start, None, 4), end, "rwa_avg_price", value, "usd", subject=asset)
            continue
        if subject is None:
            if re.search(r"\btokens?\b", s.text, re.I):
                s.add(s.lead(start, None, 4), end, "price", value, "usd")
            continue
        ctype = "price"
        if future and future.start() < end + 40:
            ctype = "forecast"
        elif THRESHOLD.search(before[-30:]) or (WEEKLY.search(before[-40:]) is not None):
            ctype = "other"
        elif (
            low_at := _low_start(before, start)
        ) is not None:  # "crashing to $55,181": a low, not the price
            rng = RANGE_TAIL.match(s.text[end:])
            s.add(low_at, end + (rng.end() if rng else 0), "other", value, "usd", subject=subject)
            continue
        s.add(s.lead(start, spos), end, ctype, value, "usd", subject=subject)


def _low_start(before: str, start: int) -> int | None:
    """Where a "move to a level" phrase starts ("crashing to", "from its high to"), or None."""
    if move := MOVE_TO.search(before, max(0, start - 30)):
        return move.start()
    if peak := PEAK_TO.search(before, max(0, start - 60)):
        return peak.start("to")
    return None


def _non_price(s: _Sentence, start: int, end: int, value: str, subject: str | None) -> bool:
    """Volume, liquidations, flows and drawdowns from a peak: `other` (not CMC price data)."""
    before, after = s.text[:start], s.text[end:]
    if NON_PRICE.search(before[-25:]):
        s.add(
            s.lead(start, None if subject is None else s.coin_before(start)[1]),
            end,
            "other",
            value,
            "usd",
            subject=subject,
        )
        return True
    if tail := NON_PRICE_AFTER.match(after):
        s.add(start, end + tail.end(), "other", value, "usd", subject=subject)
        return True
    if peak := FROM_PEAK.match(after):
        down = DOWN_BEFORE.search(before)
        lead = down.start() if down else start
        s.add(
            lead, end + peak.end(), "other", ("-" if down else "") + value, "usd", subject=subject
        )
        return True
    return False


def _percentages(s: _Sentence) -> None:
    compact = re.search(r"\|\s*[+\-−]?\d", s.text)
    compact_windows: Iterator[Window] = iter(("24h", "7d", "30d"))
    for m in PCT.finditer(s.text):
        start, end = m.start(), m.end()
        if not s.free(start, end):
            continue
        before, after = s.text[:start], s.text[end : end + 45]
        if re.match(r"\s*of\b", after):  # "50% of holders" is not a claim
            continue
        verb = CHANGE_VERB.search(before)
        signed = m["sign"] is not None
        if verb is None and not signed:
            continue
        subject, spos = s.coin_before(start)
        sign = (
            -1
            if (verb and verb["verb"].lower() in NEGATIVE_VERBS) or (m["sign"] in ("-", MINUS))
            else 1
        )
        value = ("-" if sign < 0 else "") + m["num"]
        lead = verb.start() if verb else start
        if re.search(r"market cap(italization)?\b", before, re.I) and (
            spos is None or "total" in before.lower()
        ):
            s.add(s.lead(lead, None, 5), end, "other", value, "pct")
            continue
        if subject is None:
            continue
        odd = ODD_WINDOW.match(after)
        odd_end = odd.end() if odd and parse_window(odd.group(0)) is None else 0
        peak = FROM_PEAK.match(after)
        if peak:
            odd_end = peak.end()
        if odd_end or re.match(r"\s*from\s+\$", after) or WEEKLY.search(before[-40:]):
            s.add(lead, end + odd_end, "other", value, "pct", subject=subject)
            continue
        window = parse_window(after) or parse_window(s.text)
        if compact:
            window = next(compact_windows, "30d")
        span_start = lead if verb else (spos if spos is not None and start - spos <= 8 else start)
        span_end = end
        if verb:
            span_end = end + _window_tail(after)
        s.add(span_start, span_end, "change", value, "pct", subject=subject, window=window or "24h")


def _window_tail(after: str) -> int:
    """Length of the shortest run of words after a % that names a window ('this week')."""
    clause = re.match(r"[^.,;!?|/)]{0,45}", after)
    words = list(re.finditer(r"\S+", clause.group(0) if clause else ""))
    for w in words[:8]:
        if parse_window(after[: w.end()]):
            return w.end()
    return 0


def _rank(s: _Sentence) -> None:
    for m in RANK.finditer(s.text):
        subject, spos = s.coin_before(m.start())
        if subject is not None and spos is not None:
            s.add(spos, m.end(), "rank", m["num"], "rank", subject=subject)


def extract(cleaned_text: str, written_at: date | None = None) -> list[Raw]:
    """Raw claims (unvalidated) from the cleaned text, in sentence order."""
    claims: list[Raw] = []
    carried: str | None = None
    for sentence in split_sentences(cleaned_text):
        s = _Sentence(sentence, carried, explicit_date(sentence, written_at))
        _market_wide(s)
        asset = _rwa(s)
        _rank(s)
        _money(s, asset)
        _percentages(s)
        claims.extend(s.claims)
        mentions = list(COIN.finditer(sentence))
        if mentions:
            carried = COIN_ALIASES[mentions[-1].group(1).lower()]
    return claims
