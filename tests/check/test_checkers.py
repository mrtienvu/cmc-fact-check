"""Unit tests for receipts.check.checkers (100% branch gate)."""

from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest

from receipts.check import checkers as c
from receipts.check.tolerances import DEFAULTS
from receipts.models import Claim, Evidence

TODAY = date(2026, 11, 22)
EV = Evidence(
    endpoint="/v3/cryptocurrency/quotes/latest",
    params={"id": "1"},
    fetched_at="2026-11-22T12:00:00Z",
    served_from="fixture",
    credits=1,
    call_id=3,
)


def claim(**kw: Any) -> Claim:
    base: dict[str, Any] = {
        "span": "x",
        "type": "price",
        "subject": "BTC",
        "value": D("97000"),
        "unit": "usd",
    }
    return Claim(**(base | kw))


def run(cl: Claim, obs: c.Observation, day: date = TODAY) -> Any:
    return c.check_claim(cl, obs, DEFAULTS, day=day, today=TODAY)


def pts(*values: str, day: str = "2026-11-22") -> list[c.Point]:
    return [c.Point(f"{day}T{h:02d}:00:00.000Z", D(v)) for h, v in enumerate(values)]


def test_price_today_correct_with_prototype_texts() -> None:
    r = run(claim(), c.Observation(points=pts("97412.50"), evidence=[EV]))
    assert r.verdict == "correct"
    assert (r.claimed_display, r.actual_display, r.diff_display) == (
        "$97,000.00",
        "$97,412.50",
        "−0.42%",
    )
    assert r.rule == "Price within ±0.5% is correct, within ±3% is roughly right (rounding)."
    assert r.evidence == [EV]


def test_price_today_approx_and_wrong() -> None:
    near = run(claim(value=D("98500"), approx=True), c.Observation(points=pts("97412.50")))
    assert near.verdict == "correct"  # +1.12% within the approx band
    far = run(claim(value=D("250"), subject="SOL"), c.Observation(points=pts("221.40")))
    assert far.verdict == "wrong"
    assert far.diff_display == "+12.92%"


def test_price_past_rule_a_outdated() -> None:
    obs = c.Observation(
        points=pts("3193.00", "3250.33", "3250.40", day="2026-11-01"), today=D("3412.20")
    )
    r = run(claim(subject="ETH", value=D("3250")), obs, day=date(2026, 11, 1))
    assert r.verdict == "outdated"
    assert r.actual_display == (
        f"$3,250.33 at 01:00 UTC on 1 Nov 2026 (day range $3,193.00{c.EN_DASH}$3,250.40)"
    )
    assert r.today_display == "$3,412.20"
    assert "Judged at the post's date (1 Nov 2026)." in r.rule
    assert "Today it is $3,412.20" in r.rule


def test_price_past_daily_points_still_true() -> None:
    obs = c.Observation(points=pts("181.30", "181.59", day="2026-10-20"), today=D("182"))
    r = run(claim(subject="SOL", value=D("181.5")), obs, day=date(2026, 10, 20))
    assert r.verdict == "correct"
    assert r.actual_display == "$181.59 on 20 Oct 2026"
    assert r.today_display is None


def test_price_past_without_today_value() -> None:
    obs = c.Observation(points=pts("100", day="2026-11-10"))
    r = run(claim(value=D("100")), obs, day=date(2026, 11, 10))
    assert (r.verdict, r.today_display) == ("correct", None)


def test_mcap_total_dominance() -> None:
    m = run(claim(type="mcap", value=D("1.93e12")), c.Observation(points=pts("1.93e12")))
    assert (m.verdict, m.actual_display, m.claimed_display) == ("correct", "$1.93T", "$1.93T")
    t = run(
        claim(type="total_mcap", subject=None, value=D("3.1e12")),
        c.Observation(points=pts("3.12e12")),
    )
    assert (t.verdict, t.diff_display) == ("correct", "−0.64%")
    d = run(
        claim(type="btc_dominance", subject=None, value=D("56"), unit="pct"),
        c.Observation(points=pts("58.20")),
    )
    assert (d.verdict, d.claimed_display, d.actual_display, d.diff_display) == (
        "wrong",
        "56.00%",
        "58.20%",
        "−2.20 pts",
    )


def test_fear_greed_today_and_past() -> None:
    fg = claim(type="fear_greed", subject=None, value=D("72"), unit="index")
    r = run(fg, c.Observation(points=pts("38"), classification="Fear"))
    assert (r.verdict, r.claimed_display, r.actual_display) == ("wrong", "72/100", "38/100 (Fear)")
    assert "Alternative.me" in r.rule
    past = c.Observation(
        points=pts("61", day="2026-11-01"),
        classification="Greed",
        today=D("38"),
        today_classification="Fear",
    )
    r2 = run(fg.model_copy(update={"value": D("61")}), past, day=date(2026, 11, 1))
    assert r2.verdict == "outdated"
    assert r2.actual_display == "61/100 (Greed) on 1 Nov 2026"
    assert r2.today_display == "38/100 (Fear)"


def test_fear_greed_other_provider_and_cmc_named() -> None:
    other = claim(
        type="fear_greed", subject=None, value=D("10"), unit="index", index_source="Alternative.me"
    )
    r = run(other, c.Observation(points=pts("13")))
    assert (r.verdict, r.reason) == ("cant_check", "different_index")
    assert "Alternative.me's Fear & Greed index" in r.rule
    cmc = other.model_copy(update={"index_source": "CoinMarketCap"})
    assert run(cmc, c.Observation(points=pts("13"))).verdict == "correct"


def test_change_today_wrong_direction_and_bands() -> None:
    ch = claim(type="change", unit="pct", value=D("5"), subject="XRP", window="24h")
    r = run(ch, c.Observation(change=D("-2.05")))
    assert (r.verdict, r.claimed_display, r.actual_display, r.diff_display) == (
        "wrong",
        "+5.00% (24h)",
        "−2.05% (24h)",
        "+7.05 pts",
    )
    near = run(ch.model_copy(update={"value": D("-3")}), c.Observation(change=D("-4.6")))
    assert near.verdict == "roughly_right"


def test_change_past_from_points_never_outdated() -> None:
    ch = claim(type="change", unit="pct", value=D("-3.51"), window="24h")
    obs = c.Observation(
        change_windows=[
            (
                c.Point("2026-11-12T00:00:00Z", D("73925.19")),
                c.Point("2026-11-13T00:00:00Z", D("71371.76")),
            ),
            (
                c.Point("2026-11-13T00:00:00Z", D("71371.76")),
                c.Point("2026-11-14T00:00:00Z", D("72000")),
            ),
        ],
        today=D("0.47"),
    )
    r = run(ch, obs, day=date(2026, 11, 13))
    assert r.verdict == "correct"  # the window ending 13 Nov 00:00 (−3.45%) is the closest
    assert r.actual_display == "−3.45% (24h) to 13 Nov 2026 00:00 UTC"
    assert (
        "Computed from $73,925.19 (12 Nov 2026 00:00 UTC) to $71,371.76 (13 Nov 2026 00:00 UTC)."
        in r.rule
    )
    assert "the window to 14 Nov 2026 00:00 UTC gives +0.88%" in r.rule


def test_change_past_reported_change_and_missing() -> None:
    ch = claim(type="change", unit="pct", value=D("-1"), window="7d")
    r = run(ch, c.Observation(change=D("-1.2")), day=date(2026, 11, 13))
    assert r.verdict == "correct"
    assert "Computed from" not in r.rule
    missing = run(ch, c.Observation(change_windows=[]), day=date(2026, 11, 13))
    assert (missing.verdict, missing.reason) == ("cant_check", "no_data")


@pytest.mark.parametrize(
    ("kw", "reason", "claimed"),
    [
        ({"type": "forecast", "value": D("150000")}, "forecast", "$150,000.00 (future)"),
        ({"type": "other", "value": D("80000")}, "unsupported_claim", "$80,000.00"),
        (
            {"type": "other", "unit": "pct", "value": D("-5.3"), "subject": None},
            "unsupported_claim",
            "−5.30%",
        ),
    ],
)
def test_fixed_cant_check(kw: dict[str, Any], reason: str, claimed: str) -> None:
    r = run(claim(**kw), c.Observation(points=pts("1"), evidence=[EV]))
    assert (r.verdict, r.reason, r.claimed_display) == ("cant_check", reason, claimed)
    assert (r.actual_display, r.diff_display) == (c.DASH, c.DASH)
    assert r.evidence == [EV]


@pytest.mark.parametrize("reason", ["plan", "no_data", "unknown_subject"])
def test_unavailable(reason: Any) -> None:
    r = run(claim(), c.Observation(unavailable=reason))
    assert (r.verdict, r.reason) == ("cant_check", reason)
    assert r.rule == c.UNAVAILABLE_RULES[reason]


def test_unavailable_reason_without_sentence_falls_back() -> None:
    r = run(claim(), c.Observation(unavailable="forecast"))
    assert r.rule == c.UNAVAILABLE_RULES["no_data"]


def test_no_points_is_no_data() -> None:
    r = run(claim(), c.Observation())
    assert (r.verdict, r.reason) == ("cant_check", "no_data")


def test_claimed_display_index_unit_fallback() -> None:
    other = claim(type="other", unit="index", subject=None, value=D("75"))
    assert c.claimed_display(other) == "75"


def rank(value: str, **kw: Any) -> Claim:
    return claim(type="rank", unit="rank", subject="SOL", value=D(value), **kw)


@pytest.mark.parametrize(
    ("claimed", "verdict", "diff"),
    [("5", "correct", "0 places"), ("4", "roughly_right", "−1 place"), ("8", "wrong", "+3 places")],
)
def test_rank_today(claimed: str, verdict: str, diff: str) -> None:
    r = run(rank(claimed), c.Observation(points=pts("5"), evidence=[EV]))
    assert (r.verdict, r.claimed_display, r.actual_display, r.diff_display) == (
        verdict,
        f"#{claimed}",
        "#5",
        diff,
    )
    assert "Rank must match exactly" in r.rule


def test_rank_past_from_snapshots_can_be_outdated() -> None:
    obs = c.Observation(points=pts("4", "4", day="2026-11-20"), today=D("6"), evidence=[EV])
    r = run(rank("4"), obs, day=date(2026, 11, 20))
    assert (r.verdict, r.today_display) == ("outdated", "#6")


def test_rank_past_without_snapshot_explains_why() -> None:
    r = run(rank("4"), c.Observation(unavailable="no_data"), day=date(2026, 11, 20))
    assert (r.verdict, r.reason) == ("cant_check", "no_data")
    assert r.rule == c.RANK_PAST_RULE
    today = run(rank("4"), c.Observation(unavailable="no_data"))
    assert today.rule == c.UNAVAILABLE_RULES["no_data"]


@pytest.mark.parametrize(
    ("claimed", "verdict", "diff"),
    [
        ("43", "correct", "0.00 pts"),
        ("50", "roughly_right", "+7.00 pts"),
        ("75", "wrong", "+32.00 pts"),
    ],
)
def test_altseason_today(claimed: str, verdict: str, diff: str) -> None:
    alt = claim(type="altseason", unit="index", subject=None, value=D(claimed))
    r = run(alt, c.Observation(points=pts("43"), evidence=[EV]))
    assert (r.verdict, r.claimed_display, r.actual_display, r.diff_display) == (
        verdict,
        f"{claimed}/100",
        "43/100",
        diff,
    )
    assert "Altcoin Season Index" in r.rule


def test_altseason_past_uses_the_closest_daily_point() -> None:
    alt = claim(type="altseason", unit="index", subject=None, value=D("50"))
    obs = c.Observation(points=pts("44", "53", day="2026-11-16"), today=D("43"), evidence=[EV])
    r = run(alt, obs, day=date(2026, 11, 16))
    assert r.verdict == "correct"  # 53 is closest: 3 pts off, inside the inclusive ±3 band
    assert r.actual_display.startswith("53/100")
    assert r.today_display is None  # today 43 is 7 pts off: within roughly right, not outdated


# ------------------------------------------------------------------ T2.10b all-time high

ATH = [c.Point("2025-10-06T19:00:00.000Z", D("126198.0696"))]


def test_ath_correct_wrong_and_display() -> None:
    r = run(claim(type="ath", value=D("126000")), c.Observation(points=ATH, evidence=[EV]))
    assert (r.verdict, r.actual_display, r.diff_display) == (
        "correct",
        "$126,198.07 (set 6 Oct 2025)",
        "−0.16%",
    )
    assert r.rule.startswith("All-time high within ±0.5% is correct")
    assert r.evidence == [EV]
    assert run(claim(type="ath", value=D("124000")), c.Observation(points=ATH)).verdict == (
        "roughly_right"
    )
    assert run(claim(type="ath", value=D("100000")), c.Observation(points=ATH)).verdict == "wrong"


def test_ath_past_post_before_the_high_was_set() -> None:
    r = run(claim(type="ath", value=D("110000")), c.Observation(points=ATH), day=date(2025, 9, 1))
    assert (r.verdict, r.reason) == ("cant_check", "no_data")
    assert "set on 6 Oct 2025, after this post" in r.rule


def test_ath_past_post_after_the_high_is_judged() -> None:
    r = run(claim(type="ath", value=D("126000")), c.Observation(points=ATH), day=date(2026, 1, 5))
    assert r.verdict == "correct"
    assert "Judged at the post's date (5 Jan 2026)" in r.rule


def test_ath_plan_error_names_the_startup_plan() -> None:
    r = run(claim(type="ath", value=D("126000")), c.Observation(unavailable="plan"))
    assert (r.verdict, r.reason) == ("cant_check", "plan")
    assert r.rule.endswith("(price-performance-stats needs a Startup plan or above.)")


def test_ath_zero_high_is_no_data() -> None:
    zero = [c.Point("2025-10-06T19:00:00.000Z", D("0"))]
    r = run(claim(type="ath", value=D("126000")), c.Observation(points=zero))
    assert (r.verdict, r.reason) == ("cant_check", "no_data")


def test_ath_from_a_snapshot_says_so() -> None:
    obs = c.Observation(points=ATH, today=D("59858.79"), as_of="2026-12-10T03:00:00Z")
    r = run(claim(type="ath", value=D("126000")), obs)
    assert r.verdict == "correct"
    assert "Receipts' snapshot of CoinMarketCap's all-time high (10 Dec 2026 03:00 UTC)" in r.rule
    assert "price now ($59,858.79) is below it" in r.rule
    no_price = run(
        claim(type="ath", value=D("126000")),
        c.Observation(points=ATH, as_of="2026-12-10T03:00:00Z"),
    )
    assert "a newer high since then can't be ruled out" in no_price.rule


def test_ath_snapshot_overtaken_by_the_price_now() -> None:
    obs = c.Observation(points=ATH, today=D("130000"), as_of="2026-12-10T03:00:00Z")
    r = run(claim(type="ath", value=D("126000")), obs)
    assert (r.verdict, r.reason) == ("cant_check", "no_data")
    assert "a newer high was set since" in r.rule
