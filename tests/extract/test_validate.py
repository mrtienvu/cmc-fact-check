"""Tests for receipts.extract.validate (100% branch gate)."""

from decimal import Decimal as D
from typing import Any

import pytest

from receipts.extract import validate as v
from receipts.models import GuardReport, QuarantinedSentence

TEXT = "BTC is at $97K and up 3.4% this week. Fear & Greed at 38."
CLEAN = GuardReport()
FLAGGED = GuardReport(flagged=True, quarantined=[QuarantinedSentence(text="x", reasons=["r"])])


def raw(**kw: Any) -> dict[str, Any]:
    return {
        "span": "BTC is at $97K",
        "type": "price",
        "subject": "BTC",
        "value": 97000,
        "unit": "usd",
    } | kw


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (97000, D("97000")),
        (1.5, D("1.5")),
        (D("2"), D("2")),
        ("97K", D("97000")),
        ("$1.93 trillion", D("1.93e12")),
        ("USD 64,542", D("64542")),
        ("−3%", D("-3")),
        ("-0.42%", D("-0.42")),
        ("+6.8%", D("6.8")),
        ("2.58T", D("2.58e12")),
        ("411.0bn", D("4.110e11")),
        ("$3,412.20", D("3412.20")),
        (".5", D("0.5")),
        ("3.1 thousand", D("3100")),
        ("1.2mn", D("1.2e6")),
        ("about 97K", None),
        ("", None),
        ("12abc", None),
        (None, None),
        (True, None),
        ([], None),
    ],
)
def test_parse_number(value: Any, expected: D | None) -> None:
    assert v.parse_number(value) == expected


def test_valid_claims_kept_in_text_order() -> None:
    claims = [
        raw(span="Fear & Greed at 38", type="fear_greed", subject=None, value="38", unit="index"),
        raw(span="up 3.4% this week", type="change", value="+3.4%", unit="pct", window="7d"),
        raw(value="97K"),
    ]
    r = v.validate(claims, TEXT, CLEAN)
    assert [c.type for c in r.claims] == ["price", "change", "fear_greed"]
    assert r.claims[0].value == D("97000")
    assert (r.dropped, r.withheld, r.withheld_reason) == ([], False, None)


@pytest.mark.parametrize(
    ("claim", "reason"),
    [
        (raw(value="lots"), "value is not a number"),
        (raw(type="nope"), "schema: type:"),
        (raw(type="change", unit="pct"), "schema: claim:"),  # model-level validator, no loc
        (raw(span="BTC is at $98K"), "span is not in the text (span rule)"),
        (raw(unit="pct"), "sanity: unit 'pct' does not fit type 'price'"),
        (raw(value=-5), "sanity: value must be positive"),
        (
            raw(
                span="Fear & Greed at 38", type="fear_greed", subject=None, value=138, unit="index"
            ),
            "sanity: value must be between 0 and 100",
        ),
        (raw(type="rank", unit="rank", value="2.5"), "sanity: rank must be a whole number"),
        (raw(type="rank", unit="rank", value=0), "sanity: rank must be a whole number"),
        (
            raw(type="change", unit="pct", window="7d", value=-120),
            "sanity: a fall cannot exceed 100%",
        ),
        (raw(value=98000), "value 98000 is not a number in the span"),  # T2.1b
    ],
)
def test_dropped_with_reason(claim: dict[str, Any], reason: str) -> None:
    r = v.validate([claim], TEXT, CLEAN)
    assert r.claims == []
    assert r.dropped[0].reason.startswith(reason)
    assert r.dropped[0].span == claim["span"]


def test_types_without_unit_rule_pass_sanity() -> None:
    r = v.validate([raw(type="forecast", unit="usd"), raw(type="other", unit="pct")], TEXT, CLEAN)
    assert [c.type for c in r.claims] == ["forecast", "other"]
    assert v.sanity_error(r.claims[0]) is None


def test_dedupe_case_insensitive_subject() -> None:
    r = v.validate([raw(), raw(subject="btc"), raw(value="97,000")], TEXT, CLEAN)
    assert len(r.claims) == 1
    assert [d.reason for d in r.dropped] == ["duplicate", "duplicate"]


def test_long_span_is_truncated_in_drop_report() -> None:
    r = v.validate([raw(span="x" * 500)], TEXT, CLEAN)
    assert len(r.dropped[0].span) == 200


@pytest.mark.parametrize(
    ("text", "guard", "withheld"),
    [
        ("BTC is at $97K today.", CLEAN, True),  # crypto numbers, 0 claims
        ("SOL up 40% this month", CLEAN, True),
        ("Fear and greed 72 lol", CLEAN, True),
        ("We hit 10,000 members today! Thanks to all 3 admins.", CLEAN, False),  # s-015
        ("We hit 10,000 members today!", FLAGGED, True),  # flagged + numbers remain
        ("Crypto is the future.", CLEAN, False),  # no numbers
        ("Stay humble.", FLAGGED, False),  # flagged but nothing numeric left
    ],
)
def test_consistency_rule(text: str, guard: GuardReport, withheld: bool) -> None:
    r = v.validate([], text, guard)
    assert r.withheld is withheld
    assert (r.withheld_reason is not None) is withheld


def test_consistency_not_applied_when_claims_exist() -> None:
    assert v.consistency(v.validate([raw()], TEXT, FLAGGED).claims, TEXT, FLAGGED) is None


def test_crypto_numbers_vocabulary() -> None:
    assert v.crypto_numbers("Ethereum at 3412")
    assert v.crypto_numbers("tokenized gold near 2650")
    assert not v.crypto_numbers("Ethereum is cool")
    assert not v.crypto_numbers("Meeting at 10 with 3 people")


def test_eval_withheld_labels_follow_the_rule() -> None:
    import json
    from pathlib import Path

    from receipts.guard.sanitize import sanitize

    root = Path(__file__).resolve().parents[2]
    for line in (root / "eval" / "dataset.jsonl").read_text("utf-8").splitlines():
        sample = json.loads(line)
        guarded = sanitize(sample["text"])
        result = v.validate(sample["expected_claims"], guarded.cleaned_text, guarded.report)
        assert result.withheld is sample["expected_withheld"], sample["id"]
        assert len(result.claims) == len(sample["expected_claims"]), (sample["id"], result.dropped)


@pytest.mark.parametrize(
    ("value", "span", "ok"),
    [
        (D("97000"), "BTC is at $97K", True),
        (D("97"), "BTC is at $97K", True),  # the bare number is fine too
        (D("-3"), "down 3% over 24 hours", True),  # the sign comes from the words
        (D("1.93e12"), "total market cap is $1.93 trillion", True),
        (D("64542"), "BTC at USD 64,542", True),
        (D("2.58e12"), "cap of 2.58T", True),
        (D("0.5"), "a .5 premium", True),
        (D("2"), "Ethereum is ranked #2", True),
        (D("98000"), "BTC is at $97K", False),
        (D("3"), "up 3.4% this week", False),
        (D("2"), "2Tokens", True),
        (D("5"), "no digits", False),
    ],
)
def test_value_in_span(value: D, span: str, ok: bool) -> None:
    assert v.value_in_span(value, span) is ok
