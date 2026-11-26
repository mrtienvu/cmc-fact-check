"""Tests for receipts.cmc.freeze_real. respx only; no real network."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import respx

from receipts.cmc import freeze_real as fr

BASE = "https://pro-api.test"
KEY = "f" * 32  # secrets-scan:allow (fake)
TODAY = date(2026, 11, 22)


def ok(data: Any, credits: int = 1, code: Any = "0") -> httpx.Response:
    return httpx.Response(
        200, json={"status": {"error_code": code, "credit_count": credits}, "data": data}
    )


def hist(request: httpx.Request) -> httpx.Response:
    cid = request.url.params["id"]
    if request.url.params["interval"] == "1h" and cid == "52":
        return httpx.Response(
            400,
            json={
                "status": {
                    "error_code": 400,
                    "error_message": "Your plan allows 12 months",
                    "credit_count": 0,
                }
            },
        )
    quotes = [
        {
            "timestamp": "2026-11-20T00:00:00.000Z",
            "quote": {"USD": {"price": 100.0 + int(cid), "market_cap": 5.0}},
        }
    ]
    value: Any = [{"quotes": quotes}] if cid == "1027" else {"quotes": quotes}
    return ok({cid: value}, code=0)


def mock(router: respx.MockRouter) -> None:
    router.get("/v3/cryptocurrency/quotes/latest").mock(
        return_value=ok(
            [
                {
                    "id": 1,
                    "symbol": "BTC",
                    "name": "Bitcoin",
                    "slug": "bitcoin",
                    "cmc_rank": 1,
                    "quote": [
                        {
                            "symbol": "USD",
                            "price": 61000.0,
                            "percent_change_24h": -1.0,
                            "percent_change_7d": -5.0,
                            "percent_change_30d": -20.0,
                            "market_cap": 1.2e12,
                            "last_updated": "2026-11-22T14:00:00.000Z",
                        }
                    ],
                },
                {
                    "id": 52,
                    "symbol": "XRP",
                    "name": "XRP",
                    "slug": "xrp",
                    "cmc_rank": 4,
                    "quote": [],
                },
            ]
        )
    )
    router.get("/v3/cryptocurrency/quotes/historical").mock(side_effect=hist)
    router.get("/v1/global-metrics/quotes/latest").mock(
        return_value=ok(
            {
                "btc_dominance": 58.8,
                "quote": {"USD": {"total_market_cap": 2.07e12}},
                "last_updated": "x",
            },
            code=0,
        )
    )
    router.get("/v1/global-metrics/quotes/historical").mock(
        return_value=ok(
            {
                "quotes": [
                    {
                        "timestamp": "t",
                        "btc_dominance": 58.5,
                        "quote": {"USD": {"total_market_cap": 2.1e12}},
                    }
                ]
            },
            code=0,
        )
    )
    router.get("/v3/fear-and-greed/latest").mock(side_effect=httpx.ConnectError("down"))
    router.get("/v3/fear-and-greed/historical").mock(
        return_value=ok(
            [{"timestamp": "1795219200", "value": 8, "value_classification": "Extreme fear"}]
        )
    )
    router.get("/v1/altcoin-season-index/latest").mock(return_value=httpx.Response(200, text="x"))
    router.get("/v1/altcoin-season-index/historical").mock(return_value=ok({"points": [{"a": 1}]}))
    router.get("/v5/real-world-assets/quotes/latest").mock(
        return_value=ok(
            {
                "rwa_assets": [
                    {
                        "rwa_id": 1,
                        "symbol": "GOLD",
                        "average_tokenized_price": 3544.2,
                        "tokens": [{"symbol": "PAXG", "price": 3548.1}],
                        "echo": KEY,
                    }
                ]
            }
        )
    )
    router.get("/v5/real-world-assets/quotes/historical").mock(
        return_value=ok(
            {
                "rwa_assets": [
                    {"rwa_id": 1, "quotes": [{"timestamp": "d", "average_tokenized_price": 3596.4}]}
                ]
            }
        )
    )


async def build() -> tuple[dict[str, Any], list[httpx.Request]]:
    with respx.mock(base_url=BASE) as router:
        mock(router)
        async with httpx.AsyncClient(base_url=BASE) as client:
            ds = await fr.build_real(fr.Fetcher(client, KEY), TODAY)
        return ds, [c.request for c in router.calls]


async def test_build_real_converts_shapes() -> None:
    ds, sent = await build()
    assert all(r.headers["X-CMC_PRO_API_KEY"] == KEY for r in sent)
    assert ds["latest"]["1"]["price"] == 61000.0
    assert ds["latest"]["52"]["price"] is None  # empty quote list handled
    assert ds["map"][0] == {
        "id": 1,
        "symbol": "BTC",
        "name": "Bitcoin",
        "slug": "bitcoin",
        "rank": 1,
    }
    assert ds["daily"]["1"][0]["price"] == 101.0
    assert ds["daily"]["1027"][0]["price"] == 1127.0  # list-valued historical entry
    assert ds["hourly"]["52"] == []
    assert ds["global"]["latest"]["total_market_cap"] == 2.07e12
    assert ds["global"]["daily"][0]["btc_dominance"] == 58.5
    assert ds["fear_greed"]["latest"] is None
    assert ds["fear_greed"]["daily"][0]["value"] == 8
    assert ds["altseason"] == {"latest": None, "daily": [{"a": 1}]}
    assert ds["rwa"][0]["daily"] == [{"timestamp": "d", "average_tokenized_price": 3596.4}]
    assert ds["meta"]["synthetic_values"] is False


async def test_errors_and_credits_logged() -> None:
    ds, _ = await build()
    meta = ds["meta"]
    kinds = {(e["endpoint"], e.get("error_code"), e.get("error")) for e in meta["errors"]}
    assert ("/v3/cryptocurrency/quotes/historical", "400", None) in kinds
    assert ("/v3/fear-and-greed/latest", None, "ConnectError") in kinds
    assert ("/v1/altcoin-season-index/latest", None, "JSONDecodeError") in kinds
    assert meta["credits_used"] == sum(c["credits"] for c in meta["calls"])
    hourly = [c for c in meta["calls"] if c["params"].get("interval") == "1h"]
    assert hourly[0]["params"]["time_start"] == "2026-10-24T00:00:00Z"
    assert hourly[0]["params"]["count"] == str(fr.HOURLY_DAYS * 24)


async def test_write_redacts_key(tmp_path: Path) -> None:
    ds, _ = await build()
    path = fr.write(ds, KEY, root=tmp_path)
    assert path == tmp_path / "real-2026-11-22" / "dataset.json"
    text = path.read_text("utf-8")
    assert KEY not in text
    assert json.loads(text)["rwa"][0]["tokens"][0]["symbol"] == "PAXG"


def test_helpers_edge_cases() -> None:
    assert fr._usd(None) == {}
    assert fr._usd({"USD": "bad"}) == {}
    assert fr._usd([{"symbol": "EUR", "price": 1}]) == {"symbol": "EUR", "price": 1}
    assert fr._usd([]) == {}
    assert fr._entry(None, 1) == {}
    assert fr._entry({"1": []}, 1) == {}
    assert fr._entry({"1": "x"}, 1) == {}


async def test_daily_params_compensate_exclusive_start() -> None:
    ds, _ = await build()
    daily = [c for c in ds["meta"]["calls"] if c["params"].get("interval") == "daily"]
    assert daily[0]["params"]["time_start"] == "2026-10-08T00:00:00Z"  # today - 45 days
    assert daily[0]["params"]["count"] == str(fr.DAILY_DAYS)


async def test_topup_daily_replaces_series_and_appends_calls() -> None:
    ds, _ = await build()
    n_calls = len(ds["meta"]["calls"])
    ds["daily"]["1"] = []
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        mock(router)
        async with httpx.AsyncClient(base_url=BASE) as client:
            out = await fr.topup_daily(fr.Fetcher(client, KEY), ds)
    assert out["daily"]["1"][0]["price"] == 101.0
    assert out["global"]["daily"][0]["btc_dominance"] == 58.5
    assert len(out["meta"]["calls"]) == n_calls + len(fr.COIN_IDS) + 1
    assert out["meta"]["credits_used"] == sum(c["credits"] for c in out["meta"]["calls"])
    assert out["meta"]["topups"] == [f"daily series refetched ({fr.DAILY_DAYS} days)"]


async def test_global_only_set_is_cheap_and_servable() -> None:
    from receipts.cmc.fixtures_source import DatasetFixtures

    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        mock(router)
        async with httpx.AsyncClient(base_url=BASE) as client:
            ds = await fr.build_global_only(fr.Fetcher(client, KEY), TODAY)
    assert [c["endpoint"] for c in ds["meta"]["calls"]] == [
        "/v1/global-metrics/quotes/latest",
        "/v1/global-metrics/quotes/historical",
    ]
    assert ds["meta"]["scope"] == "global-only"
    assert ds["meta"]["credits_used"] == 2
    assert ds["global"]["daily"][0]["btc_dominance"] == 58.5
    assert (ds["map"], ds["latest"], ds["rwa"]) == ([], {}, [])
    served = DatasetFixtures(ds)
    status, body = served.respond("/v1/global-metrics/quotes/latest", {})
    assert status == 200
    assert (
        body["data"]["quote"]["USD"]["total_market_cap"]
        == ds["global"]["latest"]["total_market_cap"]
    )
    assert served.respond("/v1/cryptocurrency/map", {"symbol": "BTC"})[1]["data"] == []
