"""Tests for receipts.cmc.probe. No real network: respx mocks every call."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import respx

from receipts.cmc import probe

BASE = "https://pro-api.test"
KEY = "k" * 32  # secrets-scan:allow (fake)
TODAY = date(2026, 11, 22)


def ok(data: Any, credits: int = 1, code: Any = 0) -> httpx.Response:
    return httpx.Response(
        200, json={"status": {"error_code": code, "credit_count": credits}, "data": data}
    )


RWA_MAP = {"rwa_assets": [{"rwa_id": None, "has_tokens": True}, {"rwa_id": 7, "has_tokens": True}]}


def mock_all(router: respx.MockRouter, rwa_map: Any = RWA_MAP) -> None:
    router.get("/v5/real-world-assets/map").mock(return_value=ok(rwa_map, credits=0))
    router.get("/v2/cryptocurrency/price-performance-stats/latest").mock(
        return_value=httpx.Response(
            403, json={"status": {"error_code": 1006, "error_message": "plan", "credit_count": 0}}
        )
    )
    router.get("/v1/altcoin-season-index/latest").mock(
        return_value=httpx.Response(500, text="oops")
    )
    router.get("/v3/fear-and-greed/latest").mock(side_effect=httpx.ConnectError("down"))
    router.get("/v1/cryptocurrency/map").mock(
        return_value=httpx.Response(200, json={"status": {"error_code": "0"}, "echo": KEY})
    )
    router.get("/v1/global-metrics/quotes/latest").mock(return_value=httpx.Response(200, json=[]))
    router.route().mock(return_value=ok({"x": 1}, credits=1))


async def run(tmp_path: Path, **kw: Any) -> list[probe.Outcome]:
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        mock_all(router, **kw)
        async with httpx.AsyncClient(base_url=BASE) as client:
            outcomes = await probe.run_probe(client, KEY, tmp_path, TODAY)
        sent = [c.request for c in router.calls]
    assert all(r.headers["X-CMC_PRO_API_KEY"] == KEY for r in sent)
    return outcomes


async def test_probe_saves_every_call_and_never_the_key(tmp_path: Path) -> None:
    outcomes = await run(tmp_path)
    names = [o.name for o in outcomes]
    assert names == [c.name for c in probe.build_calls(TODAY)]
    files = sorted(p.stem for p in tmp_path.glob("*.json"))
    assert files == sorted(names)
    for f in tmp_path.glob("*.json"):
        text = f.read_text("utf-8")
        assert KEY not in text
    saved = json.loads((tmp_path / "map_btc.json").read_text("utf-8"))
    assert saved["response"]["echo"] == probe.REDACTED
    assert saved["endpoint"] == "/v1/cryptocurrency/map"
    assert saved["served_from"] == "live"


async def test_probe_records_plan_and_network_errors(tmp_path: Path) -> None:
    by_name = {o.name: o for o in await run(tmp_path)}
    assert by_name["price_perf_ath"].http_status == 403
    assert by_name["price_perf_ath"].error_code == "1006"
    assert by_name["fng_latest"].note == "network: ConnectError"
    assert by_name["altseason_latest"].http_status == 500
    saved = json.loads((tmp_path / "altseason_latest.json").read_text("utf-8"))
    assert saved["response"] == {"non_json_body": "oops"}
    assert by_name["map_btc"].error_code == "0"
    assert by_name["map_btc"].credits == 0
    assert by_name["global_latest"].credits == 0


async def test_rwa_calls_use_the_mapped_id(tmp_path: Path) -> None:
    await run(tmp_path)
    latest = json.loads((tmp_path / "rwa_quotes_latest.json").read_text("utf-8"))
    hist = json.loads((tmp_path / "rwa_quotes_hist.json").read_text("utf-8"))
    assert latest["params"] == {"rwa_id": "7"}
    assert hist["params"]["rwa_id"] == "7"
    assert hist["params"]["time_start"] == "2026-11-19T00:00:00Z"


async def test_rwa_calls_skipped_without_an_id(tmp_path: Path) -> None:
    by_name = {o.name: o for o in await run(tmp_path, rwa_map=[])}
    assert by_name["rwa_quotes_latest"].note == "skipped: no input id"
    assert by_name["rwa_quotes_hist"].note == "skipped: no input id"


def test_build_calls_dates() -> None:
    calls = {c.name: c for c in probe.build_calls(TODAY)}
    assert calls["quotes_hist_400d"].params["time_start"] == "2025-10-18T00:00:00Z"
    assert calls["quotes_hist_24h_close"].params["time_start"] == "2026-11-19T23:59:00Z"


def test_redact_nested() -> None:
    obj = {"a": [f"x{KEY}y", 3, {"b": KEY}], "c": None}
    assert probe.redact(obj, KEY) == {"a": ["x<redacted>y", 3, {"b": "<redacted>"}], "c": None}
    assert probe.redact("abc", "") == "abc"


def test_format_report_totals() -> None:
    outs = [probe.Outcome("a", 200, "0", 2), probe.Outcome("b", None, None, 0, "skipped")]
    report = probe.format_report(outs)
    assert "TOTAL credits used: 2" in report
    assert "skipped" in report


async def test_only_and_suffix_run_a_subset_without_overwriting(tmp_path: Path) -> None:
    """T2.10 (Startup plan): re-probe two endpoints, saved next to the Basic-plan records."""
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        mock_all(router)
        async with httpx.AsyncClient(base_url=BASE) as client:
            outcomes = await probe.run_probe(
                client,
                KEY,
                tmp_path,
                TODAY,
                only=frozenset({"key_info", "price_perf_ath"}),
                suffix="_startup",
            )
        paths = [c.request.url.path for c in router.calls]
    assert [o.name for o in outcomes] == ["price_perf_ath_startup", "key_info_startup"]
    assert paths == ["/v2/cryptocurrency/price-performance-stats/latest", "/v1/key/info"]
    assert sorted(p.name for p in tmp_path.glob("*.json")) == [
        "key_info_startup.json",
        "price_perf_ath_startup.json",
    ]


def test_parse_args() -> None:
    assert probe.parse_args([]) == (None, "")
    assert probe.parse_args(["--only", "key_info,price_perf_ath", "--suffix", "_s"]) == (
        frozenset({"key_info", "price_perf_ath"}),
        "_s",
    )
