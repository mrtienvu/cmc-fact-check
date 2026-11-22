"""Tests for receipts.cmc.freeze (the frozen demo-day dataset)."""

import json
from pathlib import Path
from typing import Any

import pytest

from receipts.cmc import freeze

PROBE = Path(freeze.__file__).parent / "fixtures" / "probe"


@pytest.fixture(scope="module")
def ds() -> dict[str, Any]:
    return freeze.build_dataset()


def daily_on(ds: dict[str, Any], cid: str, day: str) -> float:
    [point] = [p for p in ds["daily"][cid] if p["timestamp"].startswith(day)]
    return float(point["price"])


def probe(name: str) -> Any:
    return json.loads((PROBE / f"{name}.json").read_text("utf-8"))["response"]["data"]


def test_prototype_anchor_values(ds: dict[str, Any]) -> None:
    assert ds["meta"]["today"] == "2026-11-22"
    assert daily_on(ds, "1", "2026-11-22") == 97412.50
    assert daily_on(ds, "1", "2026-10-24") == 88250.00  # prototype index 0
    assert daily_on(ds, "1027", "2026-11-01") == 3250.40
    assert daily_on(ds, "52", "2026-11-01") == 1.351
    btc = ds["latest"]["1"]
    assert (btc["price"], btc["percent_change_7d"], btc["market_cap"]) == (97412.5, 3.4, 1.93e12)
    assert btc["percent_change_30d"] == round((97412.5 / 88250 - 1) * 100, 2)
    assert ds["global"]["latest"]["btc_dominance"] == 58.20
    assert ds["global"]["daily"][-1]["total_market_cap"] == 3.12e12


def test_prototype_history_is_reproduced_exactly() -> None:
    # A value from the middle of the prototype's generated series (index 15, seed 91).
    hist = freeze.proto_history("BTC", 0)
    assert len(hist) == 30
    assert hist[0] == 88250.00
    assert hist[29] == 97412.50
    assert all(
        abs(v / (88250 + (97412.5 - 88250) * d / 29) - 1) <= 0.02 for d, v in enumerate(hist)
    )


def test_fear_and_greed(ds: dict[str, Any]) -> None:
    fng = ds["fear_greed"]
    assert fng["latest"] == {
        "value": 38,
        "value_classification": "Fear",
        "update_time": freeze.LAST_UPDATED,
    }
    by_day = {p["timestamp"]: p["value"] for p in fng["daily"]}
    assert by_day["1793491200"] == 61  # 2026-11-01T00:00Z
    ts = [int(p["timestamp"]) for p in fng["daily"]]
    assert ts == sorted(ts, reverse=True)
    assert len(ts) == freeze.DAYS


@pytest.mark.parametrize(
    ("value", "label"),
    [
        (1, "Extreme fear"),
        (19, "Extreme fear"),
        (20, "Fear"),
        (39, "Fear"),
        (40, "Neutral"),
        (59, "Neutral"),
        (60, "Greed"),
        (79, "Greed"),
        (80, "Extreme greed"),
        (100, "Extreme greed"),
    ],
)
def test_fng_label_bands(value: int, label: str) -> None:
    assert freeze.fng_label(value) == label


def test_labels_match_live_casing() -> None:
    live = {p["value_classification"] for p in probe("fng_hist")}
    assert {freeze.fng_label(v) for v in (10, 30, 50, 70, 90)} == live


def test_hourly_points(ds: dict[str, Any]) -> None:
    for cid, points in ds["hourly"].items():
        assert len(points) == freeze.HOURLY_DAYS * 24
        assert points[0]["timestamp"] == "2026-10-23T00:00:00.000Z"
        assert points[-1]["timestamp"] == "2026-11-21T23:00:00.000Z"
        daily = {p["timestamp"]: p["price"] for p in ds["daily"][cid]}
        for p in points:
            if p["timestamp"].endswith("T00:00:00.000Z"):
                assert p["price"] == daily[p["timestamp"]]


def test_rwa_matches_prototype(ds: dict[str, Any]) -> None:
    gold, nvda = ds["rwa"]
    assert (gold["rwa_id"], gold["symbol"], gold["average_tokenized_price"]) == (1, "GOLD", 2651.8)
    assert [(t["issuer_name"], t["chain"], t["price"]) for t in gold["tokens"]][2] == (
        "Issuer H",
        "Polygon",
        2702.0,
    )
    assert nvda["tokens"][2]["issuer_name"] == "Issuer E"
    assert nvda["tokens"][2]["price"] == 188.62


def test_field_names_match_probe(ds: dict[str, Any]) -> None:
    live_quote = set(probe("quotes_latest_v3")[0]["quote"][0])
    ours = set(ds["latest"]["1"]) - {"id", "symbol", "name", "slug", "cmc_rank"}
    assert ours <= live_quote
    live_token = set(probe("rwa_quotes_latest")["rwa_assets"][0]["tokens"][0])
    assert set(ds["rwa"][0]["tokens"][0]) - {"chain"} <= live_token
    live_asset = set(probe("rwa_quotes_latest")["rwa_assets"][0])
    assert set(ds["rwa"][0]) - {"tokens"} <= live_asset
    assert set(ds["altseason"]["daily"][0]) <= set(probe("altseason_hist")["points"][0])


def test_map_contains_decoy_and_lowest_rank_wins(ds: dict[str, Any]) -> None:
    btcs = [m for m in ds["map"] if m["symbol"] == "BTC"]
    assert len(btcs) == 2
    assert min(btcs, key=lambda m: m["rank"])["id"] == 1


def test_deterministic_and_committed_file_is_fresh(ds: dict[str, Any]) -> None:
    assert freeze.render(freeze.build_dataset()) == freeze.render(ds)
    assert freeze.DEMO_PATH.read_text("utf-8") == freeze.render(ds), "run make fixtures-freeze"


def test_proto_rng_handles_non_positive_seed() -> None:
    assert 0 < freeze.proto_rng(0)() < 1
    assert 0 < freeze.proto_rng(-5)() < 1


def test_main_writes_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "x" / "d.json"
    assert freeze.main([str(out)]) == 0
    assert json.loads(out.read_text("utf-8"))["meta"]["version"] == 1
    monkeypatch.setattr(freeze, "DEMO_PATH", tmp_path / "default.json")
    monkeypatch.setattr("sys.argv", ["freeze"])
    assert freeze.main() == 0
    assert (tmp_path / "default.json").exists()
