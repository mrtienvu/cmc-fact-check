"""Tests for receipts.check.tolerances (100% branch gate)."""

from decimal import Decimal as D

import pytest

from receipts.check import tolerances as t

PRICE = t.DEFAULTS["price"]


def test_defaults_match_spec_table() -> None:
    expect = {
        "price": ("0.5", "3"),
        "change": ("1", "3"),
        "mcap": ("2", "8"),
        "total_mcap": ("2", "8"),
        "btc_dominance": ("0.5", "2"),
        "fear_greed": ("3", "8"),
        "rank": ("0", "1"),
        "ath": ("0.5", "3"),
        "altseason": ("3", "8"),
        "rwa_avg_price": ("0.5", "2"),
        "rwa_premium": ("25", "75"),
    }
    assert {k: (str(v.correct), str(v.rough)) for k, v in t.DEFAULTS.items()} == expect
    assert PRICE.approx_correct == D("1.5")


def test_load_tolerances_overrides_and_validation() -> None:
    assert t.load_tolerances() == t.DEFAULTS
    table = t.load_tolerances({"price": {"correct": 0.4}, "fear_greed": {"rough": "10"}})
    assert table["price"].correct == D("0.4")
    assert table["price"].approx_correct == D("1.5")
    assert table["fear_greed"].rough == D("10")
    with pytest.raises(ValueError, match="unknown claim type"):
        t.load_tolerances({"forecast": {"correct": 1}})
    with pytest.raises(ValueError, match="unknown tolerance fields"):
        t.load_tolerances({"price": {"wide": 1}})
    with pytest.raises(ValueError, match="negative"):
        t.load_tolerances({"price": {"correct": -1}})
    with pytest.raises(ValueError, match="wider"):
        t.load_tolerances({"mcap": {"correct": 9}})
    with pytest.raises(ValueError, match="wider"):
        t.load_tolerances({"price": {"approx_correct": 4}})


@pytest.mark.parametrize(
    ("diff", "approx", "verdict"),
    [
        (D("0"), False, "correct"),
        (D("0.5"), False, "correct"),
        (D("-0.5"), False, "correct"),
        (D("0.51"), False, "roughly_right"),
        (D("1.5"), True, "correct"),
        (D("1.51"), True, "roughly_right"),
        (D("3"), False, "roughly_right"),
        (D("-3.01"), False, "wrong"),
    ],
)
def test_grade_bands(diff: D, approx: bool, verdict: str) -> None:
    assert t.grade(diff, PRICE, approx) == verdict


def test_grade_approx_ignored_without_approx_band() -> None:
    assert t.grade(D("1.5"), t.DEFAULTS["mcap"], approx=True) == "correct"
    assert t.grade(D("2.5"), t.DEFAULTS["mcap"], approx=True) == "roughly_right"


def test_diffs() -> None:
    assert t.pct_diff(D("97000"), D("97412.5")).quantize(D("0.0001")) == D("-0.4235")
    assert t.pts_diff(D("56"), D("58.2")) == D("-2.2")
    assert t.premium_bps(D("2702"), D("2651.8")).quantize(D("0.1")) == D("189.3")
    with pytest.raises(ValueError, match="positive"):
        t.pct_diff(D("1"), D("0"))


@pytest.mark.parametrize(
    ("claimed", "actual", "wrong"),
    [
        (D("5"), D("-2.05"), True),
        (D("-3"), D("4"), True),
        (D("5"), D("-0.4"), False),
        (D("-1"), D("-1.25"), False),
        (D("0"), D("2"), False),  # a claimed 0% has no direction (M1 review N10)
    ],
)
def test_wrong_direction(claimed: D, actual: D, wrong: bool) -> None:
    assert t.wrong_direction(claimed, actual) is wrong


def test_outdated_rule() -> None:
    assert t.outdated("correct", D("-4.75"), PRICE, "price") == "outdated"
    assert t.outdated("roughly_right", D("4"), PRICE, "price") == "outdated"
    assert t.outdated("correct", D("2.9"), PRICE, "price") == "correct"
    assert t.outdated("wrong", D("50"), PRICE, "price") == "wrong"
    change = t.DEFAULTS["change"]
    assert t.outdated("correct", D("10"), change, "change") == "correct"  # never for change


def test_rule_texts_use_prototype_wording() -> None:
    assert t.rule_text("price", PRICE) == (
        "Price within ±0.5% is correct, within ±3% is roughly right (rounding)."
    )
    assert t.rule_text("price", PRICE, approx=True).startswith("Price within ±1.5% is correct")
    assert t.rule_text("change", t.DEFAULTS["change"]) == (
        "% change within ±1 points is correct, within ±3 points roughly right. "
        "A wrong direction (up vs down) is always wrong."
    )
    assert t.rule_text("btc_dominance", t.DEFAULTS["btc_dominance"]) == (
        "Dominance within ±0.5 points is correct, within ±2 points roughly right."
    )
    assert t.rule_text("rwa_premium", t.DEFAULTS["rwa_premium"]) == (
        "Premium within ±25 bps is correct, within ±75 bps roughly right."
    )
    for ctype, tol in t.DEFAULTS.items():
        assert t.rule_text(ctype, tol)
    custom = t.load_tolerances({"price": {"correct": "0.40", "approx_correct": 2}})["price"]
    assert "±0.4%" in t.rule_text("price", custom)
    no_approx = t.load_tolerances({"price": {"approx_correct": "0.5"}})["price"]
    assert t.rule_text("price", no_approx, approx=True).startswith("Price within ±0.5% is correct")
    assert "Forecasts" in t.FIXED_RULES["forecast"]


def test_overrides_from_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from receipts.config import Settings

    monkeypatch.setenv("TOLERANCE_OVERRIDES", '{"price": {"correct": 0.4}}')
    table = t.load_tolerances(Settings(_env_file=None).tolerance_overrides)
    assert table["price"].correct == D("0.4")


def test_boundaries_exactly_at_the_limits() -> None:
    from decimal import Decimal as Dec

    assert not t.wrong_direction(Dec(1), Dec("-0.5"))  # |actual| must be > 0.5
    assert t.wrong_direction(Dec(1), Dec("-0.51"))
    assert not t.wrong_direction(Dec(0), Dec(-5))  # a claimed 0% is not "down"
    assert not t.wrong_direction(Dec(0), Dec(5))
    price = t.DEFAULTS["price"]
    assert t.outdated("correct", price.rough, price, "price") == "correct"  # must exceed rough
    assert t.outdated("correct", price.rough + Dec("0.01"), price, "price") == "outdated"
