"""Tests for receipts.cmc.fixtures_source, alone and through CmcClient (MOCK_MODE)."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from receipts.cmc import client as cc
from receipts.cmc.fixtures_source import FIXTURES, DatasetFixtures
from receipts.config import Settings
from receipts.store import db


@pytest.fixture(scope="module")
def demo() -> DatasetFixtures:
    return DatasetFixtures.from_set("demo")


def body(reply: tuple[int, dict[str, Any]]) -> Any:
    status, b = reply
    assert status == 200, b
    return b["data"]


def test_map_by_symbol_case_insensitive(demo: DatasetFixtures) -> None:
    rows = body(demo.respond("/v1/cryptocurrency/map", {"symbol": "btc"}))
    assert {r["id"] for r in rows} == {1, 38552}  # includes the real decoy
    assert len(body(demo.respond("/v1/cryptocurrency/map", {}))) == len(demo.ds["map"])


def test_quotes_latest_v3_shape(demo: DatasetFixtures) -> None:
    status, b = demo.respond("/v3/cryptocurrency/quotes/latest", {"symbol": "BTC,eth"})
    assert b["status"]["error_code"] == "0"  # string on v3 [probe]
    btc = b["data"][0]
    assert btc["id"] == 1  # lowest rank wins over the decoy
    assert btc["quote"][0]["symbol"] == "USD"
    assert btc["quote"][0]["price"] == 97412.5
    assert b["data"][1]["symbol"] == "ETH"
    status, _ = demo.respond("/v3/cryptocurrency/quotes/latest", {"id": "999999"})
    assert status == 400
    status, _ = demo.respond("/v3/cryptocurrency/quotes/latest", {"symbol": "NOPE"})
    assert status == 400


def test_quotes_historical_daily_exclusive_start(demo: DatasetFixtures) -> None:
    params = {"id": "1027", "time_start": "2026-10-31T00:00:00Z", "interval": "daily", "count": "2"}
    data = body(demo.respond("/v3/cryptocurrency/quotes/historical", params))
    quotes = data["1027"]["quotes"]
    assert [q["timestamp"] for q in quotes] == [
        "2026-11-01T00:00:00.000Z",
        "2026-11-02T00:00:00.000Z",
    ]
    assert quotes[0]["quote"]["USD"]["price"] == 3250.40


def test_quotes_historical_hourly_and_time_end(demo: DatasetFixtures) -> None:
    params = {
        "symbol": "XRP",
        "time_start": "2026-10-31T23:00:00Z",
        "time_end": "2026-11-01T02:00:00Z",
        "interval": "1h",
        "count": "100",
    }
    quotes = body(demo.respond("/v3/cryptocurrency/quotes/historical", params))["52"]["quotes"]
    assert [q["timestamp"][11:16] for q in quotes] == ["00:00", "01:00", "02:00"]


def test_quotes_historical_errors(demo: DatasetFixtures) -> None:
    path = "/v3/cryptocurrency/quotes/historical"
    status, b = demo.respond(path, {"id": "1", "time_start": "2025-10-01", "interval": "daily"})
    assert (status, b["status"]["error_code"]) == (400, 400)
    assert "plan allows 12 months" in b["status"]["error_message"]
    assert demo.respond(path, {"id": "1", "interval": "5m"})[0] == 400
    assert demo.respond(path, {"id": "424242", "interval": "daily"})[0] == 400


def test_price_performance_blocked_on_basic(demo: DatasetFixtures) -> None:
    path = "/v2/cryptocurrency/price-performance-stats/latest"
    status, b = demo.respond(path, {"id": "1"})
    assert (status, b["status"]["error_code"]) == (403, 1006)
    startup = DatasetFixtures(demo.ds, plan="Startup")
    assert body(startup.respond(path, {"id": "1"})) == {}


def test_global_latest_and_history(demo: DatasetFixtures) -> None:
    g = body(demo.respond("/v1/global-metrics/quotes/latest", {}))
    assert g["btc_dominance"] == 58.2
    assert g["quote"]["USD"]["total_market_cap"] == 3.12e12
    h = body(
        demo.respond(
            "/v1/global-metrics/quotes/historical",
            {"time_start": "2026-11-20T00:00:00Z", "interval": "daily"},
        )
    )
    assert [q["timestamp"][:10] for q in h["quotes"]] == ["2026-11-21", "2026-11-22"]
    status, _ = demo.respond("/v1/global-metrics/quotes/historical", {"time_start": "2024-01-01"})
    assert status == 400


def test_fear_greed(demo: DatasetFixtures) -> None:
    assert body(demo.respond("/v3/fear-and-greed/latest", {}))["value"] == 38
    rows = body(demo.respond("/v3/fear-and-greed/historical", {"start": "2", "limit": "3"}))
    assert len(rows) == 3
    assert rows[0] == demo.ds["fear_greed"]["daily"][1]
    assert len(body(demo.respond("/v3/fear-and-greed/historical", {}))) == len(
        demo.ds["fear_greed"]["daily"]
    )


def test_altseason(demo: DatasetFixtures) -> None:
    assert body(demo.respond("/v1/altcoin-season-index/latest", {}))["altcoin_index"] == 43
    h = body(demo.respond("/v1/altcoin-season-index/historical", {"timeframe": "30d"}))
    assert (h["timeframe"], len(h["points"])) == ("30d", 30)
    assert len(body(demo.respond("/v1/altcoin-season-index/historical", {}))["points"]) == 7
    assert demo.respond("/v1/altcoin-season-index/historical", {"timeframe": "1y"})[0] == 400


def test_rwa(demo: DatasetFixtures) -> None:
    m = body(demo.respond("/v5/real-world-assets/map", {"symbol": "gold"}))
    assert [a["rwa_id"] for a in m["rwa_assets"]] == [1]
    assert len(body(demo.respond("/v5/real-world-assets/map", {}))["rwa_assets"]) == 2
    q = body(demo.respond("/v5/real-world-assets/quotes/latest", {"rwa_id": "2"}))
    assert q["rwa_assets"][0]["symbol"] == "NVDA"
    assert q["rwa_assets"][0]["tokens"][2]["price"] == 188.62
    h = body(demo.respond("/v5/real-world-assets/quotes/historical", {"rwa_id": "1"}))
    assert h["rwa_assets"][0]["quotes"] == []  # demo set has no RWA history


def test_rwa_history_real_set_and_lookback() -> None:
    real = DatasetFixtures.from_set("real-2026-11-22")
    path = "/v5/real-world-assets/quotes/historical"
    h = body(
        real.respond(
            path,
            {
                "rwa_id": "1",
                "time_start": "2026-11-19T00:00:00Z",
                "interval": "daily",
                "count": "2",
            },
        )
    )
    assert [q["timestamp"][:10] for q in h["rwa_assets"][0]["quotes"]] == [
        "2026-11-19",  # RWA history includes time_start [probe: rwa_quotes_hist.json]
        "2026-11-20",
    ]
    assert real.respond(path, {"rwa_id": "1", "time_start": "2020-01-01"})[0] == 400


def test_unknown_path(demo: DatasetFixtures) -> None:
    status, b = demo.respond("/v1/exchange/map", {})
    assert (status, b["status"]["error_code"]) == (404, 404)


def test_from_set_custom_root(tmp_path: Path, demo: DatasetFixtures) -> None:
    ds = copy.deepcopy(demo.ds)
    ds["latest"]["1"]["price"] = 1.0
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "dataset.json").write_text(json.dumps(ds), "utf-8")
    custom = DatasetFixtures.from_set("x", root=tmp_path)
    assert (
        custom.respond("/v3/cryptocurrency/quotes/latest", {"id": "1"})[1]["data"][0]["quote"][0][
            "price"
        ]
        == 1.0
    )
    assert (FIXTURES / "demo" / "dataset.json").is_file()


# ---------------------------------------------------------------- through the client


async def test_build_client_mock_mode_end_to_end() -> None:
    conn = db.connect(":memory:")
    client = cc.build_client(Settings(mock_mode=True, cmc_plan="basic"), conn)
    r = await client.get("/v3/cryptocurrency/quotes/latest", {"id": "1"})
    assert r.data[0]["quote"][0]["price"] == 97412.5
    assert r.evidence.served_from == "fixture"
    assert r.evidence.credits == 1
    with pytest.raises(cc.PlanError) as info:
        await client.get("/v2/cryptocurrency/price-performance-stats/latest", {"id": "1"})
    assert info.value.error_code == 1006
    with pytest.raises(cc.PlanError):
        await client.get(
            "/v3/cryptocurrency/quotes/historical",
            {"id": "1", "time_start": "2025-01-01", "interval": "daily"},
        )
    with pytest.raises(cc.CmcUnavailable):
        await client.get("/v1/exchange/map")
    assert len(db.recent_api_log(conn)) == 4
    await client.aclose()


async def test_build_client_real_set_and_live_mode() -> None:
    real = cc.build_client(Settings(mock_mode=True, cmc_fixture_set="real-2026-11-22"))
    r = await real.get("/v3/cryptocurrency/quotes/latest", {"symbol": "xaut"})
    assert r.data[0]["symbol"] == "XAUt"
    live = cc.build_client(Settings(mock_mode=False))
    assert live.fixtures is None
    await real.aclose()
    await live.aclose()


def test_rwa_history_start_is_inclusive_like_the_real_api() -> None:
    real = DatasetFixtures.from_set("real-2026-11-22")
    params = {
        "rwa_id": "1",
        "interval": "daily",
        "time_start": "2026-11-19T00:00:00Z",
        "count": "2",
    }
    quotes = body(real.respond("/v5/real-world-assets/quotes/historical", params))["rwa_assets"][0]
    assert [q["timestamp"][:10] for q in quotes["quotes"]] == [
        "2026-11-19",
        "2026-11-20",
    ]  # [probe]
    coin = {"id": "1", "interval": "daily", "time_start": "2026-11-19T00:00:00Z", "count": "2"}
    hist = body(real.respond("/v3/cryptocurrency/quotes/historical", coin))["1"]
    hist = hist[0] if isinstance(hist, list) else hist
    assert hist["quotes"][0]["timestamp"][:10] == "2026-11-20"  # crypto: exclusive [probe]
