"""Timing rules (SPEC §5), pure functions only. 100% branch coverage is required.

Conventions [probe]: historical `time_start` is EXCLUSIVE; `interval=daily` points sit at
00:00Z; Basic allows 12 months of daily history and about 1 month of intraday history.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from receipts.models import Window

HOURLY_MAX_DAYS = 30  # Basic intraday window (rule A uses hourly points within it)
# Basic daily lookback: "Your plan allows 12 months", counted back from the current time
# [probe]; the query starts a day early (time_start is exclusive), so the last safe age is 363
LOOKBACK_DAYS = 363
WINDOW_DAYS: dict[Window, int] = {"24h": 1, "7d": 7, "30d": 30}

_WINDOW_PHRASES: list[tuple[re.Pattern[str], Window]] = [
    (re.compile(r"\b(24\s*h(ours?|rs?)?|today|past day|last day|daily)\b", re.I), "24h"),
    (re.compile(r"\b(7\s*d(ays?)?|seven days|(this|past|last|the) week|weekly)\b", re.I), "7d"),
    (
        re.compile(r"\b(30\s*d(ays?)?|thirty days|(this|past|last|the) month|monthly)\b", re.I),
        "30d",
    ),
]

Mode = Literal["latest", "hourly", "daily", "beyond_lookback", "future"]


@dataclass(frozen=True)
class HistoryQuery:
    """Params for a quotes/historical-style call (time_start is exclusive)."""

    interval: Literal["1h", "daily"]
    time_start: str
    count: int

    def params(self) -> dict[str, str]:
        """As request params."""
        return {"interval": self.interval, "time_start": self.time_start, "count": str(self.count)}


@dataclass(frozen=True)
class DayPlan:
    """How to get the value(s) for day D (rule A)."""

    mode: Mode
    day: date
    query: HistoryQuery | None = None


def iso_z(moment: datetime) -> str:
    """2026-11-19T23:00:00Z (UTC, seconds precision)."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(0), tzinfo=UTC)


def effective_date(written_at: date, as_of: date | None) -> date:
    """An explicit date in the claim overrides written_at."""
    return as_of if as_of is not None else written_at


def parse_window(text: str) -> Window | None:
    """'this week' → 7d, 'past month' → 30d, 'today'/'24h' → 24h; None if no window phrase."""
    for pattern, window in _WINDOW_PHRASES:
        if pattern.search(text):
            return window
    return None


def window_end(written_at: date, now: datetime) -> datetime:
    """'Today' = the 24h ending at written_at 23:59:59 UTC, or now if written today."""
    if written_at == now.astimezone(UTC).date():
        return now.astimezone(UTC)
    return datetime.combine(written_at, time(23, 59, 59), tzinfo=UTC)


def _classify(day: date, today: date) -> Mode:
    age = (today - day).days
    if age < 0:
        return "future"
    if age == 0:
        return "latest"
    if age > LOOKBACK_DAYS:
        return "beyond_lookback"
    return "hourly" if age <= HOURLY_MAX_DAYS else "daily"


def day_plan(day: date, today: date, *, hourly: bool = True) -> DayPlan:
    """Rule A points for price/mcap on day D: hourly within 30 days, else D and D+1 00:00.

    `hourly=False` asks for the daily points even within 30 days (the mcap fallback when the
    hourly points carry no `market_cap`, T1.22).
    """
    mode = _classify(day, today)
    if mode == "hourly" and not hourly:
        mode = "daily"
    if mode == "hourly":
        start = _midnight(day) - timedelta(hours=1)  # exclusive → first point D 00:00
        return DayPlan(mode, day, HistoryQuery("1h", iso_z(start), 24))
    if mode == "daily":
        start = _midnight(day) - timedelta(days=1)  # exclusive → D 00:00, then D+1 00:00
        return DayPlan(mode, day, HistoryQuery("daily", iso_z(start), 2))
    return DayPlan(mode, day)


def daily_value_plan(day: date, today: date, *, inclusive: bool = False) -> DayPlan:
    """Daily 00:00 points D and D+1 (dominance, total market cap, RWA); latest if D is today.

    Crypto and global history treat `time_start` as exclusive, RWA history as inclusive
    [probe], so RWA asks from D 00:00 (`inclusive=True`) and the others from D−1 00:00.
    """
    mode = _classify(day, today)
    if mode in ("hourly", "daily"):
        start = _midnight(day) - timedelta(days=0 if inclusive else 1)
        return DayPlan("daily", day, HistoryQuery("daily", iso_z(start), 2))
    return DayPlan(mode, day)


def change_plan(day: date, window: Window, today: date) -> DayPlan:
    """% change over `window` at D: latest percent_change_* today, else daily points.

    The time of writing within D is unknown (like rule A for prices), so a past claim is
    compared with both day-boundary windows: ending at D 00:00 and ending at D+1 00:00
    (decided in T1.20, Tien option a). One daily call fetches the points D−W … D+1.
    """
    first = day - timedelta(days=WINDOW_DAYS[window])
    mode = _classify(first, today) if day != today else "latest"
    if day > today:
        mode = "future"
    if mode in ("hourly", "daily"):
        start = _midnight(first) - timedelta(days=1)  # exclusive → first point D−W 00:00
        return DayPlan("daily", day, HistoryQuery("daily", iso_z(start), WINDOW_DAYS[window] + 2))
    return DayPlan(mode, day)
