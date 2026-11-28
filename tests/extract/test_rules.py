"""Tests for receipts.extract.rules (rule-based extractor)."""

import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from receipts.extract import rules as r
from receipts.extract.validate import validate
from receipts.guard.sanitize import sanitize

ROOT = Path(__file__).resolve().parents[2]
PROTOTYPE = [
    json.loads(line)
    for line in (ROOT / "eval" / "dataset.jsonl").read_text("utf-8").splitlines()
    if json.loads(line)["origin"] == "prototype"
]


def run(text: str, written_at: date | None = date(2026, 11, 22)) -> list[Any]:
    g = sanitize(text)
    return validate(r.extract(g.cleaned_text, written_at), g.cleaned_text, g.report).claims


def summary(claims: list[Any]) -> list[tuple[Any, ...]]:
    return [(c.type, c.subject, c.value, c.window) for c in claims]


@pytest.mark.parametrize("sample", PROTOTYPE, ids=[s["id"] for s in PROTOTYPE])
def test_prototype_samples_extract_exactly(sample: Any) -> None:
    got = run(sample["text"], date.fromisoformat(sample["written_at"]))
    want = [
        (e["type"], e["subject"], D(str(e["value"])), e["window"])
        for e in sample["expected_claims"]
    ]
    assert sorted(summary(got), key=str) == sorted(want, key=str)
    assert all(c.span in sanitize(sample["text"]).cleaned_text for c in got)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "BTC at 97K and ETH at 3.4K.",
            [("price", "BTC", D("97000"), None), ("price", "ETH", D("3400"), None)],
        ),
        ("Bitcoin traded near USD 64,542.", [("price", "BTC", D("64542"), None)]),
        ("XRP up 5% today", [("change", "XRP", D("5"), "24h")]),
        ("ETH −1.3% this week", [("change", "ETH", D("-1.3"), "7d")]),
        (
            "BTC: $64,681 | +0.6% / −13.1%",
            [
                ("price", "BTC", D("64681"), None),
                ("change", "BTC", D("0.6"), "24h"),
                ("change", "BTC", D("-13.1"), "7d"),
            ],
        ),
        ("Over the past month, Bitcoin rose about 10%.", [("change", "BTC", D("10"), "30d")]),
        ("Ethereum is ranked #2 by market cap.", [("rank", "ETH", D("2"), None)]),
        ("Altcoin season index at 75.", [("altseason", None, D("75"), None)]),
        ("Bitcoin hit a new all-time high of $126,000.", [("ath", "BTC", D("126000"), None)]),
        ("SOL to $500 by summer.", [("forecast", "SOL", D("500"), None)]),
        ("Bitcoin $BTC falls under $80,000", [("other", "BTC", D("80000"), None)]),
        ("Ethereum fell 4.2% over 35 hours.", [("other", "ETH", D("-4.2"), None)]),
        (
            "Total cryptocurrency market capitalization is down 5.3% over 24 hours.",
            [("other", None, D("-5.3"), None)],
        ),
        (
            "Bitcoin ended the week at $75,916, down 2.10% from $77,543.",
            [("other", "BTC", D("75916"), None), ("other", "BTC", D("-2.10"), None)],
        ),
        ("crypto market cap slides to $2.58T", [("total_mcap", None, D("2.58e12"), None)]),
        ("Tokenized gold averages $2,700 per ounce.", [("rwa_avg_price", "GOLD", D("2700"), None)]),
        (
            "Issuer F's gold token trades at a 1% discount to the average.",
            [("rwa_premium", "GOLD", D("-1"), None)],
        ),
        ("Both tokens trade near $4,100 per ounce", [("price", None, D("4100"), None)]),
        ("50% of holders are in profit. BTC $97,500 though.", [("price", "BTC", D("97500"), None)]),
        ("We hit 10,000 members today!", []),
        ("A $5 coffee costs too much.", []),
    ],
)
def test_patterns(text: str, expected: list[tuple[Any, ...]]) -> None:
    assert summary(run(text)) == expected


def test_carried_subject_and_approx() -> None:
    got = run("SOL is at $221. It is up 6.8% this week and trades near $225.")
    assert summary(got) == [
        ("price", "SOL", D("221"), None),
        ("change", "SOL", D("6.8"), "7d"),
        ("price", "SOL", D("225"), None),
    ]
    assert [c.approx for c in got] == [False, False, True]


def test_fear_greed_sources_and_reading() -> None:
    [fg] = run("The Fear and Greed Index from Alternative.me fell to 10.")
    assert (fg.type, fg.value, fg.index_source) == ("fear_greed", D("10"), "Alternative.me")
    [reading] = run('Sentiment sits at an "extreme fear" reading of 13')
    assert (reading.type, reading.value, reading.index_source) == ("fear_greed", D("13"), None)


def test_dominance_and_mcap_vs_total() -> None:
    got = run("Bitcoin's market cap is $1.93 trillion while bitcoin dominance is 58%.")
    assert summary(got) == [
        ("mcap", "BTC", D("1.93e12"), None),
        ("btc_dominance", None, D("58"), None),
    ]


def test_as_of_dates() -> None:
    [xrp, sol] = run(
        "As of November 8, XRP trades at $1.15, while Solana (SOL) sits at $89.", date(2026, 11, 9)
    )
    assert xrp.as_of == sol.as_of == date(2026, 11, 8)
    [eth] = run("On 3 November 2026, ETH traded at $3,894.98")
    assert eth.as_of == date(2026, 11, 3)


@pytest.mark.parametrize(
    ("sentence", "written_at", "expected"),
    [
        ("as of Nov. 16, at 13", date(2026, 11, 18), date(2026, 11, 16)),
        ("on 15 and 16 November 2026", None, date(2026, 11, 16)),
        ("on November 31", date(2026, 11, 1), None),  # invalid day
        ("as of November 8", None, None),  # no year known
        ("no date here", date(2026, 1, 1), None),
        # #3: a day after written_at without a year is last year's ("Dec 30" written 3 Jan)
        ("BTC hit $95K on Dec 30", date(2027, 1, 3), date(2026, 12, 30)),
        ("on 30 December", date(2027, 1, 3), date(2026, 12, 30)),
        ("on Jan 3", date(2027, 1, 3), date(2027, 1, 3)),  # the same day stays
        ("on Dec 30, 2027", date(2027, 1, 3), date(2027, 12, 30)),  # a written year stays
        ("on Feb 29", date(2028, 2, 1), None),  # 29 Feb 2027 doesn't exist
    ],
)
def test_explicit_date(sentence: str, written_at: date | None, expected: date | None) -> None:
    assert r.explicit_date(sentence, written_at) == expected


def test_premium_needs_an_issuer_and_coin_sentence_is_not_rwa() -> None:
    assert run("Tokenized gold carries a premium of 2%.") == []
    assert summary(run("XAUT traded at $3,894.98 like gold.")) == [
        ("price", "XAUT", D("3894.98"), None)
    ]


def test_lead_without_words() -> None:
    s = r._Sentence("$97K", "BTC", None)
    assert s.lead(0, None) == 0


def test_no_subject_means_no_change_or_rank_claim() -> None:
    assert run("Prices are up 5% today.") == []
    assert run("Item #3 on the list.") == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Total Market Cap: ~$2.55T 24H Trading Volume: ~$611.49B BTC Dominance: ~59.9%",
            [
                ("total_mcap", None, D("2.55E12"), None),
                ("other", None, D("6.1149E11"), None),
                ("btc_dominance", None, D("59.9"), None),
            ],
        ),
        (
            "Over $1.2 billion in long liquidations hit the market.",
            [("other", None, D("1.2E9"), None)],
        ),
        ("ETH volume hit $30 billion today.", [("other", "ETH", D("3E10"), None)]),
        (
            "Crypto markets are now down -$2.3 trillion from their record high.",
            [("other", None, D("-2.3E12"), None)],
        ),
        ("ETH fell 20% from its August high.", [("other", "ETH", D("-20"), None)]),
        (
            "Bitcoin rebounded after crashing to $55,181 overnight.",
            [("other", "BTC", D("55181"), None)],
        ),
        (
            "BTC trades near $65,280 after a drop to roughly $61,947\u2013$62,080.",
            [("price", "BTC", D("65280"), None), ("other", "BTC", D("61947"), None)],
        ),
        (
            "Total crypto market cap is down about 2.2 percent over 24 hours",
            [("other", None, D("-2.2"), None)],
        ),
        ("SOL gained 4 percent this week", [("change", "SOL", D("4"), "7d")]),
        ("BTC crashed. Dropped to $55,181 overnight.", [("other", "BTC", D("55181"), None)]),
        (
            "ETH fell 20% from its Aug. 4 high to $2,400.",
            [("other", "ETH", D("-20"), None), ("other", "ETH", D("2400"), None)],
        ),
        ("BCH made a 3.54-percentage-point move", []),
    ],
)
def test_t18c_shapes(text: str, expected: list[tuple[Any, ...]]) -> None:
    assert summary(run(text)) == expected


W = date(2026, 11, 22)


@pytest.mark.parametrize(
    "sentence",
    [
        "Ethereum declined 4% today.",
        "Crypto markets 3% lower today, BTC at $97,000.",
        "BTC market cap decreased 2 percent.",
        "Marching 5 steps up, SOL at $90.",
        "Decentraland 3 days ago",
        "BTC rose 2 decades of gains",
        "ETH may 5 times outperform",
        "Augmented 7 points",
        "Junebug 4",
    ],
)
def test_words_that_start_like_months_are_not_dates(sentence: str) -> None:
    assert r.explicit_date(sentence, W) is None


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("from its Nov. 4 high", date(2026, 11, 4)),
        ("on 4 Dec it fell", date(2025, 12, 4)),  # after written_at: last December (#3)
        ("December 4, 2025 close", date(2025, 12, 4)),
        ("Sept 3 low", date(2026, 9, 3)),
        ("Sept. 3 low", date(2026, 9, 3)),
        ("On May 5 BTC hit", date(2026, 5, 5)),
        ("on 16 november", date(2026, 11, 16)),
    ],
)
def test_real_month_words_are_dates(sentence: str, expected: date) -> None:
    assert r.explicit_date(sentence, W) == expected


def test_declined_claim_keeps_written_date() -> None:
    (claim,) = run("Ethereum declined 4% today.")
    assert (claim.type, claim.as_of) == ("change", None)


def test_by_market_close_is_not_a_forecast() -> None:
    assert summary(run("BTC at $97,000 by market close.")) == [("price", "BTC", D("97000"), None)]
    assert summary(run("BTC will hit $120K by March.")) == [("forecast", "BTC", D("120000"), None)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("BTC market cap decreased 2% today.", [("change", "BTC", D("-2"), "24h")]),
        ("Total market cap decreased 2% today.", [("other", None, D("-2"), None)]),
        ("ETH increased 4% this week.", [("change", "ETH", D("4"), "7d")]),
        ("SOL decreases 1.5% in 24 hours.", [("change", "SOL", D("-1.5"), "24h")]),
        ("Spot ETF inflows of $500 million hit BTC funds.", [("other", None, D("5E8"), None)]),
        ("BTC saw $1.1 billion of outflows this week.", [("other", "BTC", D("1.1E9"), None)]),
    ],
)
def test_t119_verbs_and_flows(text: str, expected: list[tuple[Any, ...]]) -> None:
    assert summary(run(text)) == expected
