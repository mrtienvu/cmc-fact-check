"""T1.15: no CMC value or response shape may crash a check (review B2).

Every paid endpoint answers with one malformed (or zero-valued) body; the map endpoints work.
Each claim type, on today / a recent past day / an older day, must give a CheckResult, and a
full pipeline run must give a Receipt.
"""

from datetime import date
from typing import Any

import pytest

from receipts.check import checkers as c
from receipts.check.fetch import Fetcher
from receipts.check.pipeline import Pipeline
from receipts.check.tolerances import DEFAULTS
from receipts.cmc import client as cc
from receipts.config import Settings
from receipts.models import VERDICTS, Claim

TODAY = date(2026, 11, 22)
DAYS = [TODAY, date(2026, 11, 20), date(2026, 10, 1)]
COIN_MAP = [{"id": 1, "symbol": "BTC", "name": "Bitcoin", "rank": 1}]
RWA_MAP = {"rwa_assets": [{"rwa_id": 1, "symbol": "GOLD", "name": "Gold"}]}
ZERO_QUOTE = {"price": 0, "market_cap": 0, "percent_change_24h": 0, "percent_change_7d": 0}
BODIES: dict[str, Any] = {
    "none": None,
    "empty_dict": {},
    "empty_list": [],
    "string": "junk",
    "number": 0,
    "dict_not_list": {"1": {"id": 1, "quote": [{"symbol": "USD", "price": 1}]}},
    "list_of_junk": ["x", 1, None],
    "zero_values": [{"id": 1, "quote": [{"symbol": "USD", **ZERO_QUOTE}]}],
    "text_values": [{"id": 1, "quote": [{"symbol": "USD", "price": "abc", "market_cap": "?"}]}],
    "hist_no_timestamp": {"1": {"quotes": [{"quote": {"USD": {"price": 1}}}]}},
    "hist_zero": {
        "1": {
            "quotes": [
                {"timestamp": f"2026-{m}T00:00:00.000Z", "quote": {"USD": {"price": 0}}}
                for m in ("09-30", "10-01", "10-02", "11-13", "11-19", "11-20", "11-21")
            ]
        }
    },
    "global_zero": {
        "btc_dominance": 0,
        "quote": {"USD": {"total_market_cap": 0}},
        "quotes": [{"timestamp": None, "btc_dominance": "x"}],
    },
    "fng_rows_bad": [{"timestamp": None, "value": 5}, {"value": "x"}, "junk"],
    "rwa_zero": {
        "rwa_assets": [
            {
                "rwa_id": 1,
                "average_tokenized_price": 0,
                "tokens": [{"issuer_name": "Issuer H", "price": 0, "volume_24h": 1}, "junk"],
                "quotes": [{"average_tokenized_price": 0}],
            }
        ]
    },
}


class Malformed:
    """Map endpoints work; every other endpoint returns `body` with HTTP 200."""

    def __init__(self, body: Any) -> None:
        self.body = body

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        if path == "/v1/cryptocurrency/map":
            data: Any = COIN_MAP
        elif path == "/v5/real-world-assets/map":
            data = RWA_MAP
        else:
            data = self.body
        return 200, {"status": {"error_code": 0, "credit_count": 1}, "data": data}


def claims() -> list[Claim]:
    base: dict[str, Any] = {"span": "x", "subject": "BTC", "value": 1, "unit": "usd"}
    return [
        Claim(**base, type="price"),
        Claim(**base, type="mcap"),
        Claim(**base | {"unit": "pct"}, type="change", window="24h"),
        Claim(**base | {"unit": "pct"}, type="change", window="7d"),
        Claim(**base | {"subject": None}, type="total_mcap"),
        Claim(**base | {"subject": None, "unit": "pct"}, type="btc_dominance"),
        Claim(**base | {"subject": None, "unit": "index"}, type="fear_greed"),
        Claim(**base | {"subject": "GOLD"}, type="rwa_avg_price"),
        Claim(**base | {"subject": "GOLD", "unit": "pct"}, type="rwa_premium", issuer="H"),
    ]


@pytest.mark.parametrize("body", sorted(BODIES))
async def test_fetch_and_checkers_never_raise(body: str) -> None:
    client = cc.CmcClient(Settings(mock_mode=True), fixtures=Malformed(BODIES[body]))
    fetcher = Fetcher(client)
    for claim in claims():
        for day in DAYS:
            obs = await fetcher.observe(claim, day, TODAY)
            result = c.check_claim(claim, obs, DEFAULTS, day=day, today=TODAY)
            assert result.verdict in VERDICTS, (body, claim.type, day)
            if result.verdict == "cant_check":
                assert result.reason is not None


@pytest.mark.parametrize("body", ["zero_values", "text_values", "hist_no_timestamp"])
async def test_pipeline_always_returns_a_receipt(body: str) -> None:
    settings = Settings(mock_mode=True)
    client = cc.CmcClient(settings, fixtures=Malformed(BODIES[body]))
    raw = [cl.model_dump(exclude_none=True) | {"span": "BTC at $1"} for cl in claims()[:3]]
    pipeline = Pipeline(settings, client, extractor=lambda text, written: raw)
    receipt = await pipeline.check("BTC at $1", date(2026, 11, 20))
    assert len(receipt.results) >= 1
    assert all(r.verdict in VERDICTS for r in receipt.results)


async def test_one_failing_claim_does_not_fail_the_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    from receipts.check import pipeline as p

    real = p.check_claim

    def flaky(claim: Claim, *args: Any, **kwargs: Any) -> Any:
        if claim.subject == "ETH":
            raise RuntimeError("boom")
        return real(claim, *args, **kwargs)

    monkeypatch.setattr(p, "check_claim", flaky)
    settings = Settings(mock_mode=True, cmc_fixture_set="demo")
    pipeline = Pipeline(settings, cc.build_client(settings))
    receipt = await pipeline.check("BTC at 97K and ETH at 3.4K.")
    assert [r.verdict for r in receipt.results] == ["correct", "cant_check"]
    failed = receipt.results[1]
    assert (failed.reason, failed.claim.subject) == ("no_data", "ETH")
    assert "couldn't be checked" in failed.rule


def test_usable_drops_non_positive_values_only_where_a_pct_diff_needs_them() -> None:
    from decimal import Decimal

    pts = [c.Point("t", Decimal(0)), c.Point("t", Decimal(5))]
    obs = c.Observation(points=pts, today=Decimal(0))
    base: dict[str, Any] = {"span": "x", "value": 1}
    price = c.usable(Claim(**base, type="price", subject="BTC", unit="usd"), obs)
    assert ([p.value for p in price.points], price.today) == ([5], None)
    fg = Claim(**base, type="fear_greed", subject=None, unit="index")
    assert c.usable(fg, obs) is obs  # 0 is a valid index value
    change = Claim(**base, type="change", subject="BTC", unit="pct", window="24h")
    bad = c.Observation(change_windows=[(pts[0], pts[1]), (pts[1], pts[1])])
    assert c.usable(change, bad).change_windows == [(pts[1], pts[1])]
    good = c.Observation(change_windows=[(pts[1], pts[1])])
    assert c.usable(change, good) is good
