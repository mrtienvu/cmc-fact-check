"""Freeze REAL CMC data for judging real eval samples: `CONFIRM_LIVE=yes make fixtures-freeze-real`.

Live, ask Tien first (about 60 credits on Basic). Writes
`fixtures/real-<today>/dataset.json` in the same compact format as the demo dataset
(see freeze.py), with `meta.synthetic_values = false` and a log of every call made.
Failed calls (plan or network errors) are recorded in `meta.errors`; the rest still saves.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from receipts.cmc.probe import redact
from receipts.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"
# BTC ETH SOL XRP (CMC ids) + tokenized gold coins seen in the probe: PAXG 4705, XAUt 5176.
COIN_IDS = [1, 1027, 5426, 52, 4705, 5176]
GOLD_RWA_ID = 1
DAILY_DAYS = 45  # covers 30d changes for claims written up to ~2 weeks before today
HOURLY_DAYS = 29  # stay inside Basic's 1-month intraday window


def _iso(d: date) -> str:
    return f"{d.isoformat()}T00:00:00Z"


def _usd(quote: Any) -> dict[str, Any]:
    """v3 latest has `quote` as a list; historical has `quote.USD`. Return the USD dict."""
    if isinstance(quote, list):
        return next((q for q in quote if q.get("symbol") == "USD"), quote[0] if quote else {})
    if isinstance(quote, dict):
        usd = quote.get("USD", {})
        return usd if isinstance(usd, dict) else {}
    return {}


def _entry(data: Any, cid: int) -> dict[str, Any]:
    """historical `data` is a map keyed by id; the value may be an object or a list."""
    value = data.get(str(cid), {}) if isinstance(data, dict) else {}
    if isinstance(value, list):
        value = value[0] if value else {}
    return value if isinstance(value, dict) else {}


def _daily_params(today: date) -> dict[str, str]:
    """time_start is exclusive [probe], so start one day earlier to get DAILY_DAYS points."""
    return {
        "time_start": _iso(today - timedelta(days=DAILY_DAYS)),
        "interval": "daily",
        "count": str(DAILY_DAYS),
    }


class Fetcher:
    """Runs calls, logs them, and keeps going after errors."""

    def __init__(self, client: httpx.AsyncClient, api_key: str) -> None:
        self.client, self.api_key = client, api_key
        self.calls: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []

    async def get(self, path: str, params: dict[str, str] | None = None) -> Any:
        """Return `data` of a successful response, or None (error recorded)."""
        params = params or {}
        log: dict[str, Any] = {"endpoint": path, "params": params}
        try:
            resp = await self.client.get(
                path, params=params, headers={"X-CMC_PRO_API_KEY": self.api_key}
            )
            body = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            self.errors.append(log | {"error": type(exc).__name__})
            self.calls.append(log | {"http_status": None, "credits": 0})
            return None
        status = body.get("status", {}) if isinstance(body, dict) else {}
        code = str(status.get("error_code", resp.status_code))
        credits = status.get("credit_count", 0)
        self.calls.append(log | {"http_status": resp.status_code, "credits": credits})
        if resp.status_code != 200 or code not in ("0", "None"):
            self.errors.append(
                log
                | {
                    "http_status": resp.status_code,
                    "error_code": code,
                    "error_message": status.get("error_message"),
                }
            )
            return None
        return body.get("data")


async def build_real(fetch: Fetcher, today: date) -> dict[str, Any]:
    """Fetch everything and return the compact dataset."""
    ids = ",".join(str(i) for i in COIN_IDS)
    latest_raw = await fetch.get("/v3/cryptocurrency/quotes/latest", {"id": ids}) or []
    latest, cmap = {}, []
    for item in latest_raw:
        usd = _usd(item.get("quote"))
        latest[str(item["id"])] = {
            "id": item["id"],
            "symbol": item["symbol"],
            "name": item.get("name"),
            "slug": item.get("slug"),
            "cmc_rank": item.get("cmc_rank"),
            "price": usd.get("price"),
            "percent_change_24h": usd.get("percent_change_24h"),
            "percent_change_7d": usd.get("percent_change_7d"),
            "percent_change_30d": usd.get("percent_change_30d"),
            "market_cap": usd.get("market_cap"),
            "last_updated": usd.get("last_updated"),
        }
        cmap.append(
            {
                "id": item["id"],
                "symbol": item["symbol"],
                "name": item.get("name"),
                "slug": item.get("slug"),
                "rank": item.get("cmc_rank"),
            }
        )

    daily, g_daily = await fetch_daily(fetch, today)
    hourly = {}
    for cid in COIN_IDS:
        h = await fetch.get(
            "/v3/cryptocurrency/quotes/historical",
            {
                "id": str(cid),
                "time_start": _iso(today - timedelta(days=HOURLY_DAYS)),
                "interval": "1h",
                "count": str(HOURLY_DAYS * 24),
            },
        )
        hourly[str(cid)] = [
            {"timestamp": q["timestamp"], "price": _usd(q.get("quote")).get("price")}
            for q in _entry(h, cid).get("quotes", [])
        ]

    g_latest = await fetch.get("/v1/global-metrics/quotes/latest") or {}
    fng_latest = await fetch.get("/v3/fear-and-greed/latest")
    fng_hist = await fetch.get("/v3/fear-and-greed/historical", {"limit": str(DAILY_DAYS + 5)})
    alt_latest = await fetch.get("/v1/altcoin-season-index/latest")
    alt_hist = await fetch.get("/v1/altcoin-season-index/historical", {"timeframe": "30d"}) or {}
    rwa_latest = (
        await fetch.get("/v5/real-world-assets/quotes/latest", {"rwa_id": str(GOLD_RWA_ID)}) or {}
    )
    rwa_hist = (
        await fetch.get(
            "/v5/real-world-assets/quotes/historical",
            {"rwa_id": str(GOLD_RWA_ID)} | _daily_params(today),
        )
        or {}
    )

    hist_by_id = {str(a.get("rwa_id")): a.get("quotes", []) for a in rwa_hist.get("rwa_assets", [])}
    rwa = [
        {
            k: a.get(k)
            for k in (
                "rwa_id",
                "symbol",
                "name",
                "asset_type",
                "has_tokens",
                "average_tokenized_price",
                "last_updated",
                "tokens",
            )
        }
        | {
            "daily": [
                {
                    "timestamp": q.get("timestamp"),
                    "average_tokenized_price": q.get("average_tokenized_price"),
                }
                for q in hist_by_id.get(str(a.get("rwa_id")), [])
            ]
        }
        for a in rwa_latest.get("rwa_assets", [])
    ]
    g_usd = _usd(g_latest.get("quote"))
    return {
        "meta": {
            "today": today.isoformat(),
            "generator": "receipts.cmc.freeze_real",
            "version": 1,
            "synthetic_values": False,
            "note": "Real CMC data (Basic plan) frozen for judging real eval samples.",
            "credits_used": sum(int(c.get("credits") or 0) for c in fetch.calls),
            "calls": fetch.calls,
            "errors": fetch.errors,
        },
        "map": cmap,
        "latest": latest,
        "daily": daily,
        "hourly": hourly,
        "fear_greed": {"latest": fng_latest, "daily": fng_hist or []},
        "global": {
            "latest": {
                "btc_dominance": g_latest.get("btc_dominance"),
                "total_market_cap": g_usd.get("total_market_cap"),
                "last_updated": g_latest.get("last_updated"),
            },
            "daily": g_daily,
        },
        "altseason": {"latest": alt_latest, "daily": alt_hist.get("points", [])},
        "rwa": rwa,
    }


async def fetch_daily(
    fetch: Fetcher, today: date
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Daily coin prices (per id) and daily global metrics, DAILY_DAYS points each."""
    daily: dict[str, list[dict[str, Any]]] = {}
    for cid in COIN_IDS:
        d = await fetch.get(
            "/v3/cryptocurrency/quotes/historical", {"id": str(cid)} | _daily_params(today)
        )
        daily[str(cid)] = [
            {
                "timestamp": q["timestamp"],
                "price": _usd(q.get("quote")).get("price"),
                "market_cap": _usd(q.get("quote")).get("market_cap"),
            }
            for q in _entry(d, cid).get("quotes", [])
        ]
    g_hist = await fetch.get("/v1/global-metrics/quotes/historical", _daily_params(today)) or {}
    g_daily = [
        {
            "timestamp": q.get("timestamp"),
            "btc_dominance": q.get("btc_dominance"),
            "total_market_cap": _usd(q.get("quote")).get("total_market_cap"),
        }
        for q in g_hist.get("quotes", [])
    ]
    return daily, g_daily


async def build_global_only(fetch: Fetcher, today: date) -> dict[str, Any]:
    """A cheap set (~2 credits) with only global metrics: latest + DAILY_DAYS daily points.

    For eval samples written after the main freeze whose claims need only market-wide data
    (e.g. #37, a total market cap on 26 Nov). Other sections are empty.
    """
    g_latest = await fetch.get("/v1/global-metrics/quotes/latest") or {}
    g_hist = await fetch.get("/v1/global-metrics/quotes/historical", _daily_params(today)) or {}
    g_usd = _usd(g_latest.get("quote"))
    return {
        "meta": {
            "today": today.isoformat(),
            "generator": "receipts.cmc.freeze_real --global-only",
            "version": 1,
            "scope": "global-only",
            "synthetic_values": False,
            "note": "Real CMC global metrics (Basic plan) only; coin, F&G and RWA sections empty.",
            "credits_used": sum(int(c.get("credits") or 0) for c in fetch.calls),
            "calls": fetch.calls,
            "errors": fetch.errors,
        },
        "map": [],
        "latest": {},
        "daily": {},
        "hourly": {},
        "fear_greed": {"latest": {}, "daily": []},
        "global": {
            "latest": {
                "btc_dominance": g_latest.get("btc_dominance"),
                "total_market_cap": g_usd.get("total_market_cap"),
                "last_updated": g_latest.get("last_updated"),
            },
            "daily": [
                {
                    "timestamp": q.get("timestamp"),
                    "btc_dominance": q.get("btc_dominance"),
                    "total_market_cap": _usd(q.get("quote")).get("total_market_cap"),
                }
                for q in g_hist.get("quotes", [])
            ],
        },
        "altseason": {"latest": {}, "daily": []},
        "rwa": [],
    }


async def topup_daily(fetch: Fetcher, dataset: dict[str, Any]) -> dict[str, Any]:
    """Refetch only the daily series of an existing dataset (cheap: ~7 credits)."""
    today = date.fromisoformat(dataset["meta"]["today"])
    daily, g_daily = await fetch_daily(fetch, today)
    dataset["daily"], dataset["global"]["daily"] = daily, g_daily
    meta = dataset["meta"]
    meta["calls"] = meta["calls"] + fetch.calls
    meta["errors"] = meta["errors"] + fetch.errors
    meta["credits_used"] = sum(int(c.get("credits") or 0) for c in meta["calls"])
    meta["topups"] = [*meta.get("topups", []), f"daily series refetched ({DAILY_DAYS} days)"]
    return dataset


def write(dataset: dict[str, Any], api_key: str, root: Path = FIXTURES) -> Path:
    """Write `real-<today>/dataset.json`, with the key redacted defensively."""
    path = root / f"real-{dataset['meta']['today']}" / "dataset.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(redact(dataset, api_key), indent=1, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8")
    return path


async def _main() -> int:  # pragma: no cover - live entry point
    settings = Settings()
    key = settings.cmc_api_key.get_secret_value() if settings.cmc_api_key else ""
    if not key:
        print("fixtures-freeze-real: CMC_API_KEY is not set in .env")
        return 1
    today = datetime.now(UTC).date()
    async with httpx.AsyncClient(base_url=settings.cmc_base_url, timeout=30.0) as client:
        fetch = Fetcher(client, key)
        if "--global-only" in sys.argv:
            dataset = await build_global_only(fetch, today)
        elif "--daily-only" in sys.argv:
            existing = FIXTURES / f"real-{today.isoformat()}" / "dataset.json"
            before = len(json.loads(existing.read_text("utf-8"))["meta"]["calls"])
            dataset = await topup_daily(fetch, json.loads(existing.read_text("utf-8")))
            print(f"top-up: {len(dataset['meta']['calls']) - before} calls")
        else:
            dataset = await build_real(fetch, today)
    path = write(dataset, key)
    meta = dataset["meta"]
    print(
        f"wrote {path}: {len(meta['calls'])} calls, {meta['credits_used']} credits, "
        f"{len(meta['errors'])} errors"
    )
    for err in meta["errors"]:
        print("  error:", err)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(asyncio.run(_main()))
