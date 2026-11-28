"""Tests for receipts.resolve.timing (100% branch gate)."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from receipts.resolve import timing as t

TODAY = date(2026, 11, 22)


def test_effective_date() -> None:
    assert t.effective_date(date(2026, 11, 9), date(2026, 11, 8)) == date(2026, 11, 8)
    assert t.effective_date(date(2026, 11, 9), None) == date(2026, 11, 9)


@pytest.mark.parametrize(
    ("text", "window"),
    [
        ("down 3% in the last 24 hours", "24h"),
        ("XRP up 5% today", "24h"),
        ("24h volume", "24h"),
        ("up 15% this week", "7d"),
        ("down 5.78% over seven days", "7d"),
        ("BTC +3.4% 7d", "7d"),
        ("up 40% this month", "30d"),
        ("down 32% over the past month", "30d"),
        ("over the last 30 days", "30d"),
        ("over 35 hours", None),
        ("this year", None),
    ],
)
def test_parse_window(text: str, window: str | None) -> None:
    assert t.parse_window(text) == window


def test_window_end() -> None:
    now = datetime(2026, 11, 22, 14, 5, tzinfo=UTC)
    assert t.window_end(TODAY, now) == now
    assert t.window_end(date(2026, 11, 13), now) == datetime(2026, 11, 13, 23, 59, 59, tzinfo=UTC)
    bkk = now.astimezone(timezone(timedelta(hours=7)))  # 21:05 Bangkok, same UTC day
    assert t.window_end(TODAY, bkk) == now


def test_day_plan_latest_future_beyond() -> None:
    assert t.day_plan(TODAY, TODAY).mode == "latest"
    assert t.day_plan(TODAY + timedelta(days=1), TODAY).mode == "future"
    beyond = t.day_plan(TODAY - timedelta(days=366), TODAY)
    assert (beyond.mode, beyond.query) == ("beyond_lookback", None)


def test_day_plan_hourly_starts_one_hour_before_midnight() -> None:
    plan = t.day_plan(date(2026, 11, 17), TODAY)
    assert plan.mode == "hourly"
    assert plan.query is not None
    assert plan.query.params() == {
        "interval": "1h",
        "time_start": "2026-11-16T23:00:00Z",
        "count": "24",
    }
    assert t.day_plan(TODAY - timedelta(days=30), TODAY).mode == "hourly"


def test_day_plan_daily_beyond_30_days() -> None:
    plan = t.day_plan(date(2026, 10, 20), TODAY)  # 33 days back
    assert plan.mode == "daily"
    assert plan.query == t.HistoryQuery("daily", "2026-10-19T00:00:00Z", 2)
    assert t.day_plan(TODAY - timedelta(days=363), TODAY).mode == "daily"


@pytest.mark.parametrize("age", [364, 365])
def test_last_days_of_the_12_months_go_to_snapshots(age: int) -> None:
    # #4: at age 364 the query would start at D−1 00:00, 365 days before today 00:00, which
    # is before "now − 12 months" at any time of day, so CMC answers 400 "plan allows"
    day = TODAY - timedelta(days=age)
    assert t.day_plan(day, TODAY).mode == "beyond_lookback"
    assert t.daily_value_plan(day, TODAY).mode == "beyond_lookback"
    assert t.change_plan(day + timedelta(days=1), "24h", TODAY).mode == "beyond_lookback"


def test_daily_value_plan() -> None:
    plan = t.daily_value_plan(date(2026, 11, 16), TODAY)
    assert plan.mode == "daily"
    assert plan.query == t.HistoryQuery("daily", "2026-11-15T00:00:00Z", 2)
    assert t.daily_value_plan(date(2026, 10, 1), TODAY).mode == "daily"
    assert t.daily_value_plan(TODAY, TODAY).mode == "latest"
    assert t.daily_value_plan(date(2024, 1, 1), TODAY).mode == "beyond_lookback"


def test_change_plan() -> None:
    assert t.change_plan(TODAY, "7d", TODAY).mode == "latest"
    assert t.change_plan(TODAY + timedelta(days=2), "24h", TODAY).mode == "future"
    # T1.20 (Tien: option a): windows ending at D 00:00 and at D+1 00:00 are both candidates,
    # so the points D−W … D+1 are fetched: 7d on 10 Nov = 3 Nov … 11 Nov (9 points)
    p = t.change_plan(date(2026, 11, 10), "7d", TODAY)
    assert (p.mode, p.query) == ("daily", t.HistoryQuery("daily", "2026-11-02T00:00:00Z", 9))
    p30 = t.change_plan(date(2026, 11, 18), "30d", TODAY)
    assert p30.query == t.HistoryQuery("daily", "2026-10-18T00:00:00Z", 32)
    yesterday = t.change_plan(TODAY - timedelta(days=1), "24h", TODAY)  # up to today 00:00
    assert yesterday.query == t.HistoryQuery("daily", "2026-11-19T00:00:00Z", 3)
    # D itself within 365 days, but D − 30d is beyond the lookback window
    assert t.change_plan(TODAY - timedelta(days=350), "30d", TODAY).mode == "beyond_lookback"


def test_iso_z_converts_to_utc() -> None:
    local = datetime(2026, 11, 22, 7, 0, tzinfo=timezone(timedelta(hours=7)))
    assert t.iso_z(local) == "2026-11-22T00:00:00Z"


def test_daily_value_plan_inclusive_start_for_rwa() -> None:
    plan = t.daily_value_plan(date(2026, 11, 16), TODAY, inclusive=True)
    assert plan.query is not None
    assert (plan.query.time_start, plan.query.count) == ("2026-11-16T00:00:00Z", 2)


def test_day_plan_daily_on_request_within_30_days() -> None:
    plan = t.day_plan(date(2026, 11, 17), TODAY, hourly=False)
    assert plan.mode == "daily"
    assert plan.query is not None
    assert (plan.query.interval, plan.query.count) == ("daily", 2)
    assert plan.query.time_start == "2026-11-16T00:00:00Z"
