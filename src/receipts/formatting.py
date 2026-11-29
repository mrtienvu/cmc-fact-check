"""The ONE place where numbers become display strings (web, bot, receipts, MCP).

Mirrors the prototype's fmtP / fmtBig / fmtPct / fmtPP / fmtBps / fmtDate:
- money: 2 decimals, or 2 to 4 decimals under $10; thousands separators
- big money: $1.93T (2 dp), $411.0B (1 dp), $81.4M (1 dp)
- signed values use U+2212 (−) for minus and "+" for plus; zero has no sign
- the sign comes from the *rounded* value, so a tiny negative never shows as "−0.00%"
Parse helpers invert the formatters (for round-trip tests).
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal

Number = Decimal | int | float

MINUS = "−"
_TRILLION = Decimal(10) ** 12
_BILLION = Decimal(10) ** 9
_MILLION = Decimal(10) ** 6


def to_decimal(value: Number) -> Decimal:
    """Convert to Decimal without float noise (floats go through `str`)."""
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _q(value: Decimal, places: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _sign(rounded: Decimal) -> str:
    if rounded > 0:
        return "+"
    if rounded < 0:
        return MINUS
    return ""


def _money_body(value: Decimal) -> str:
    """Absolute money amount without the $ sign (sub-cent: 4 significant digits)."""
    if 0 < value < Decimal("0.01"):
        text = f"{_q(value, 3 - value.adjusted()):f}".rstrip("0")
        whole, _, frac = text.partition(".")
        return f"{whole}.{frac.ljust(2, '0')}"
    if value < 10:
        text = f"{_q(value, 4):,.4f}".rstrip("0")
        whole, _, frac = text.partition(".")
        return f"{whole}.{frac.ljust(2, '0')}"
    return f"{_q(value, 2):,.2f}"


def format_usd(value: Number) -> str:
    """$97,412.50 · $1.42 · $1.3505 (2 dp; up to 4 dp under $10)."""
    v = to_decimal(value)
    body = _money_body(abs(v))
    return f"{MINUS}${body}" if v < 0 and body.strip("0.,") else f"${body}"


def format_usd_big(value: Number) -> str:
    """$1.93T · $411.0B · $81.4M."""
    v = to_decimal(value)
    if v >= _TRILLION:
        return f"${_q(v / _TRILLION, 2)}T"
    if v >= _BILLION:
        return f"${_q(v / _BILLION, 1)}B"
    return f"${_q(v / _MILLION, 1)}M"


def _signed(value: Number, places: int, suffix: str) -> str:
    rounded = _q(to_decimal(value), places)
    return f"{_sign(rounded)}{abs(rounded)}{suffix}"


def format_pct(value: Number) -> str:
    """Signed percent: +3.40% · −0.42% · 0.00%."""
    return _signed(value, 2, "%")


def format_pts(value: Number) -> str:
    """Signed points: +1.25 pts · −2.20 pts."""
    return _signed(value, 2, " pts")


def format_bps(value: Number) -> str:
    """Signed basis points, whole numbers: +189 bps · −13 bps."""
    return _signed(value, 0, " bps")


def format_index(value: Number) -> str:
    """Index points out of 100: 38/100."""
    return f"{_q(to_decimal(value), 0)}/100"


def format_rank(value: Number) -> str:
    """Market-cap rank: #2."""
    return f"#{_q(to_decimal(value), 0)}"


def format_places(value: Number) -> str:
    """A signed rank difference: 0 places · +1 place · −3 places."""
    n = _q(to_decimal(value), 0)
    unit = "place" if abs(n) == 1 else "places"
    return f"0 {unit}" if n == 0 else f"{_sign(n)}{abs(n)} {unit}"


def format_date(value: date) -> str:
    """22 Nov 2026 (UTC calendar date, en-GB order, no leading zero)."""
    return f"{value.day} {value.strftime('%b %Y')}"


def format_datetime(value: datetime) -> str:
    """25 Nov 2026 09:30 UTC (converted to UTC; a naive value is taken as UTC)."""
    utc = value.astimezone(UTC) if value.tzinfo else value
    return f"{format_date(utc.date())} {utc.strftime('%H:%M')} UTC"


# ---------------------------------------------------------------- parse helpers (tests)

_SUFFIX = {"T": _TRILLION, "B": _BILLION, "M": _MILLION}
_SIGNED_RE = re.compile(r"^([+−]?)(\d+(?:\.\d+)?)(%| pts| bps)$")


def parse_usd(text: str) -> Decimal:
    """Inverse of format_usd / format_usd_big: "−$1,234.50" → Decimal("-1234.50")."""
    negative = text.startswith(MINUS)
    body = text.removeprefix(MINUS).removeprefix("$").replace(",", "")
    scale = Decimal(1)
    if body and body[-1] in _SUFFIX:
        scale, body = _SUFFIX[body[-1]], body[:-1]
    value = Decimal(body) * scale
    return -value if negative else value


def parse_signed(text: str) -> Decimal:
    """Inverse of format_pct / format_pts / format_bps: "−0.42%" → Decimal("-0.42")."""
    match = _SIGNED_RE.match(text)
    if match is None:
        raise ValueError(f"not a signed value: {text!r}")
    sign, digits, _ = match.groups()
    value = Decimal(digits)
    return -value if sign == MINUS else value
