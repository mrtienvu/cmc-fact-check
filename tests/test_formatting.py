"""Tests for receipts.formatting (100% branch coverage gate)."""

from datetime import date
from decimal import Decimal

import pytest

from receipts import formatting as f

M = f.MINUS


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("97412.5"), "$97,412.50"),
        (97000, "$97,000.00"),
        (3412.2, "$3,412.20"),
        (Decimal("10"), "$10.00"),
        (Decimal("9.99999"), "$10.00"),  # rounds up into the 2-dp band
        (1.42, "$1.42"),
        (1.351, "$1.351"),
        (Decimal("1.35049"), "$1.3505"),
        (Decimal("0.5"), "$0.50"),
        (0, "$0.00"),
        (Decimal("-5"), f"{M}$5.00"),
        (Decimal("-0.00001"), "\u2212$0.00001"),  # sub-cent: 4 significant digits (T1.19)
    ],
)
def test_format_usd(value: f.Number, expected: str) -> None:
    assert f.format_usd(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1.93e12, "$1.93T"),
        (Decimal("3.12e12"), "$3.12T"),
        (411.0e9, "$411.0B"),
        (Decimal("1e9"), "$1.0B"),
        (81.4e6, "$81.4M"),
        (Decimal("999999999"), "$1000.0M"),
    ],
)
def test_format_usd_big(value: f.Number, expected: str) -> None:
    assert f.format_usd_big(value) == expected


@pytest.mark.parametrize(
    ("func", "value", "expected"),
    [
        (f.format_pct, 3.4, "+3.40%"),
        (f.format_pct, Decimal("-0.4235"), f"{M}0.42%"),
        (f.format_pct, 0, "0.00%"),
        (f.format_pct, Decimal("-0.001"), "0.00%"),  # sign from the rounded value
        (f.format_pts, Decimal("-2.2"), f"{M}2.20 pts"),
        (f.format_pts, 11.6, "+11.60 pts"),
        (f.format_bps, Decimal("189.3"), "+189 bps"),
        (f.format_bps, Decimal("-12.8"), f"{M}13 bps"),
        (f.format_bps, Decimal("0.4"), "0 bps"),
        (f.format_bps, Decimal("2.5"), "+3 bps"),  # half up
    ],
)
def test_signed_formats(func: object, value: f.Number, expected: str) -> None:
    assert callable(func)
    assert func(value) == expected


def test_index_rank_date() -> None:
    assert f.format_index(38) == "38/100"
    assert f.format_index(Decimal("61.4")) == "61/100"
    assert f.format_rank(2) == "#2"
    assert f.format_date(date(2026, 11, 1)) == "1 Nov 2026"
    assert f.format_date(date(2026, 11, 22)) == "22 Nov 2026"


def test_to_decimal_avoids_float_noise() -> None:
    assert f.to_decimal(0.1) == Decimal("0.1")
    d = Decimal("1.5")
    assert f.to_decimal(d) is d
    assert f.to_decimal(3) == Decimal(3)


@pytest.mark.parametrize(
    "value",
    [Decimal("97412.50"), Decimal("1.42"), Decimal("1.3505"), Decimal("-5.00"), Decimal("0.00")],
)
def test_usd_round_trip(value: Decimal) -> None:
    assert f.parse_usd(f.format_usd(value)) == value


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$1.93T", Decimal("1.93e12")),
        ("$411.0B", Decimal("4.11e11")),
        ("$81.4M", Decimal("8.14e7")),
    ],
)
def test_parse_usd_big(text: str, expected: Decimal) -> None:
    assert f.parse_usd(text) == expected


@pytest.mark.parametrize(
    ("value", "func"),
    [
        (Decimal("3.40"), f.format_pct),
        (Decimal("-0.42"), f.format_pct),
        (Decimal("0.00"), f.format_pts),
        (Decimal("-13"), f.format_bps),
        (Decimal("189"), f.format_bps),
    ],
)
def test_signed_round_trip(value: Decimal, func: object) -> None:
    assert callable(func)
    assert f.parse_signed(func(value)) == value


@pytest.mark.parametrize("bad", ["3.4", "-3.40%", "+%", "1.0 points"])
def test_parse_signed_rejects(bad: str) -> None:
    with pytest.raises(ValueError, match="not a signed value"):
        f.parse_signed(bad)


@pytest.mark.parametrize(
    ("value", "text"),
    [
        ("0.00001234", "$0.00001234"),
        ("0.000012345678", "$0.00001235"),
        ("0.0099", "$0.0099"),
        ("0.01", "$0.01"),
        ("-0.00000052", "−$0.00000052"),
    ],
)
def test_sub_cent_prices_keep_four_significant_digits(value: str, text: str) -> None:
    assert f.format_usd(value) == text
    assert f.parse_usd(text) == Decimal(text.replace("−", "-").replace("$", ""))


@pytest.mark.parametrize(
    ("value", "text"),
    [(0, "0 places"), (1, "+1 place"), (-1, "−1 place"), (3, "+3 places"), (-2, "−2 places")],
)
def test_format_places(value: int, text: str) -> None:
    assert f.format_places(value) == text


def test_format_datetime_is_utc_with_the_date_style() -> None:
    """T3.14: '25 Nov 2026 09:30 UTC', like the web UI's reply text."""
    from datetime import datetime, timedelta, timezone

    aware = datetime(2026, 11, 25, 16, 30, 59, tzinfo=timezone(timedelta(hours=7)))
    assert f.format_datetime(aware) == "25 Nov 2026 09:30 UTC"
    assert f.format_datetime(datetime(2026, 11, 1, 0, 5)) == "1 Nov 2026 00:05 UTC"  # naive = UTC
