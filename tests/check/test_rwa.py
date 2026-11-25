"""Pure RWA checkers: rwa_avg_price (via check_level) and rwa_premium (issuer token vs average)."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from receipts.check import checkers as c
from receipts.check.tolerances import DEFAULTS
from receipts.models import Claim

D = date(2026, 11, 22)
TS = "2026-11-22T14:30:00.000Z"


def claim(**kw: Any) -> Claim:
    base: dict[str, Any] = {
        "span": "x",
        "type": "rwa_premium",
        "subject": "GOLD",
        "issuer": "H",
        "value": 2,
        "unit": "pct",
    }
    return Claim(**(base | kw))


def tok(issuer: str, price: Any, volume: Any = 1000, symbol: str = "T", name: str = "") -> Any:
    return c.RwaToken(
        issuer=issuer,
        symbol=symbol,
        name=name or f"{issuer} token",
        price=None if price is None else Decimal(str(price)),
        volume_24h=None if volume is None else Decimal(str(volume)),
    )


def obs(avg: Any = "2651.80", tokens: list[Any] | None = None) -> c.Observation:
    return c.Observation(points=[c.Point(TS, Decimal(avg))], rwa_tokens=tokens or [])


def run(cl: Claim, o: c.Observation, day: date = D) -> Any:
    return c.check_claim(cl, o, DEFAULTS, day=day, today=D)


DEMO_GOLD = [tok("Issuer F", "2648.40"), tok("Issuer G", "2653.10"), tok("Issuer H", "2702.00")]


def test_prototype_premium_issuer_h() -> None:
    r = run(claim(), obs(tokens=DEMO_GOLD))
    assert r.verdict == "correct"
    assert r.claimed_display == "+200 bps (Issuer H)"
    assert r.actual_display == "+189 bps: $2,702.00 vs $2,651.80 avg"
    assert r.diff_display == "+11 bps"
    assert r.rule.startswith("Premium within ±25 bps is correct, within ±75 bps roughly right.")


def test_discount_in_bps_unit_and_wrong() -> None:
    r = run(claim(issuer="F", value=-100, unit="bps"), obs(tokens=DEMO_GOLD))
    assert (r.verdict, r.claimed_display, r.diff_display) == (
        "wrong",
        "−100 bps (Issuer F)",
        "−87 bps",
    )


def test_named_issuer_and_several_tokens_pick_closest() -> None:
    tokens = [
        tok("Tether Holdings", "3544.39", symbol="XAUt", name="Tether Gold"),
        tok("Tether Holdings", "3552.94", symbol="XAUT0", name="Tether Gold Tokens"),
        tok("Paxos", "3547.84", symbol="PAXG"),
    ]
    r = run(claim(issuer="Tether", value="0.24"), obs("3544.43", tokens))
    assert r.claimed_display == "+24 bps (Tether)"
    assert r.actual_display.startswith("+24 bps: $3,552.94")  # XAUT0 is closest to the claim
    assert "Tether matches 2 tokens (XAUt, XAUT0); using XAUT0" in r.rule
    by_symbol = run(claim(issuer="XAUt", value="0"), obs("3544.43", tokens))
    assert by_symbol.verdict == "correct"
    assert "matches" not in by_symbol.rule


def test_per_gram_token_converted_to_ounces() -> None:
    tokens = [tok("Comtech Gold", "112.816", symbol="CGO")]
    r = run(claim(issuer="Comtech Gold", value=-1), obs("3544.43", tokens))
    assert r.verdict == "correct"  # 112.816 * 31.1035 = 3508.97 → −100 bps
    assert "$3,508.97" in r.actual_display
    assert "priced per gram" in r.rule


@pytest.mark.parametrize(
    ("token", "why"),
    [
        (tok("VNX", "115.09", volume=0), "no trading volume"),
        (tok("VNX", None), "no price"),
        (tok("VNX", "3556.99", volume=None), "no trading volume"),
        (tok("NA (Derivatives)", "3556.99"), "a derivative proxy"),
    ],
)
def test_unusable_issuer_token_cant_check(token: Any, why: str) -> None:
    r = run(claim(issuer=token.issuer), obs("3544.43", [token]))
    assert (r.verdict, r.reason) == ("cant_check", "no_data")
    assert why in r.rule


def test_unknown_or_missing_issuer() -> None:
    missing = run(claim(issuer="Q"), obs(tokens=DEMO_GOLD))
    assert (missing.verdict, missing.reason) == ("cant_check", "unknown_subject")
    assert "Couldn't find Issuer Q's token" in missing.rule
    none = run(claim(type="rwa_avg_price", value=1, unit="usd", issuer=None), c.Observation())
    assert (none.verdict, none.reason) == ("cant_check", "no_data")


def test_premium_without_average_is_no_data() -> None:
    r = run(claim(), c.Observation(rwa_tokens=DEMO_GOLD))
    assert (r.verdict, r.reason) == ("cant_check", "no_data")


def test_avg_price_today_and_past() -> None:
    avg = claim(type="rwa_avg_price", value=2650, unit="usd", issuer=None, approx=True)
    r = run(avg, obs())
    assert (r.verdict, r.actual_display, r.diff_display) == (
        "correct",
        "$2,651.80 (average tokenized price)",
        "−0.07%",
    )
    past = c.Observation(
        points=[c.Point("2026-11-20T00:00:00.000Z", Decimal("2651.80"))], today=Decimal("3000")
    )
    old = run(avg, past, day=date(2026, 11, 20))
    assert old.verdict == "outdated"
    assert old.actual_display == "$2,651.80 (average tokenized price) on 20 Nov 2026"


@pytest.mark.parametrize(
    ("price", "average", "want"),
    [
        ("112.816", "3544.43", ("3508.97", True)),
        ("3547.84", "3544.43", ("3547.84", False)),
        ("50", "3544.43", ("50", False)),  # far off either way: left alone
    ],
)
def test_per_oz(price: str, average: str, want: tuple[str, bool]) -> None:
    value, converted = c.per_oz(Decimal(price), Decimal(average))
    assert (str(value.quantize(Decimal("0.01"))), converted) == (
        str(Decimal(want[0]).quantize(Decimal("0.01"))),
        want[1],
    )
