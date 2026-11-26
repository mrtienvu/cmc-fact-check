"""MOCK_MODE: serve CMC-shaped responses from a frozen dataset (fixtures/<set>/dataset.json).

Reproduces real behaviour recorded by the probe (docs/CMC_API_NOTES.md §5): v3 list shapes,
string vs int `error_code`, exclusive `time_start`, the 400 "plan allows 12 months" lookback
error, price-performance-stats → 403/1006 on Basic, and documented credit costs.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures"
LOOKBACK_DAYS = 365
BASIC_PLANS = {"basic", "builder"}
Body = dict[str, Any]
Reply = tuple[int, Body]


def _envelope(data: Any, credits: int, string_code: bool) -> Body:
    code: Any = "0" if string_code else 0
    message: Any = "" if string_code else None
    return {
        "status": {"error_code": code, "error_message": message, "credit_count": credits},
        "data": data,
    }


def _error(http: int, code: int, message: str) -> Reply:
    return http, {"status": {"error_code": code, "error_message": message, "credit_count": 0}}


def _parse_time(text: str) -> datetime:
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _split(params: dict[str, str], name: str) -> list[str]:
    return [x.strip() for x in params.get(name, "").split(",") if x.strip()]


class DatasetFixtures:
    """A FixtureSource backed by one frozen dataset."""

    def __init__(self, dataset: dict[str, Any], plan: str = "basic") -> None:
        self.ds, self.plan = dataset, plan.lower()
        self.today = date.fromisoformat(dataset["meta"]["today"])
        self.routes: dict[str, Callable[[dict[str, str]], Reply]] = {
            "/v1/cryptocurrency/map": self._map,
            "/v3/cryptocurrency/quotes/latest": self._quotes_latest,
            "/v3/cryptocurrency/quotes/historical": self._quotes_hist,
            "/v2/cryptocurrency/price-performance-stats/latest": self._price_perf,
            "/v1/global-metrics/quotes/latest": self._global_latest,
            "/v1/global-metrics/quotes/historical": self._global_hist,
            "/v3/fear-and-greed/latest": self._fng_latest,
            "/v3/fear-and-greed/historical": self._fng_hist,
            "/v1/altcoin-season-index/latest": self._alt_latest,
            "/v1/altcoin-season-index/historical": self._alt_hist,
            "/v5/real-world-assets/map": self._rwa_map,
            "/v5/real-world-assets/quotes/latest": self._rwa_latest,
            "/v5/real-world-assets/quotes/historical": self._rwa_hist,
        }

    @classmethod
    def from_set(cls, name: str, plan: str = "basic", root: Path = FIXTURES) -> DatasetFixtures:
        """Load fixtures/<name>/dataset.json (e.g. "demo", "real-2026-11-22")."""
        return cls(json.loads((root / name / "dataset.json").read_text("utf-8")), plan)

    def respond(self, path: str, params: dict[str, str]) -> Reply:
        """Return (http_status, body) like the live API would."""
        handler = self.routes.get(path)
        if handler is None:
            return _error(404, 404, f"no fixture for {path}")
        return handler(params)

    # ------------------------------------------------------------ helpers

    def _ids(self, params: dict[str, str]) -> list[str]:
        """Resolve `id` or `symbol` (lowest rank wins, case-insensitive) to dataset ids."""
        ids = _split(params, "id")
        for sym in _split(params, "symbol"):
            matches = [m for m in self.ds["map"] if m["symbol"].upper() == sym.upper()]
            if matches:
                best = min(matches, key=lambda m: m["rank"] if m["rank"] is not None else 10**9)
                ids.append(str(best["id"]))
        return [i for i in ids if i in self.ds["latest"]]

    def _window(
        self, series: list[dict[str, Any]], params: dict[str, str], *, inclusive: bool = False
    ) -> Reply | list[Any]:
        """Apply time_start (exclusive; inclusive for RWA [probe]), time_end, count, lookback."""
        start = _parse_time(params["time_start"]) if "time_start" in params else None
        if start is not None and start.date() < self.today - timedelta(days=LOOKBACK_DAYS):
            limit = (self.today - timedelta(days=LOOKBACK_DAYS)).isoformat()
            return _error(
                400,
                400,
                "Your plan allows 12 months of historical access. Please "
                f"upgrade your plan or choose a startDate that is newer than {limit}.",
            )
        end = _parse_time(params["time_end"]) if "time_end" in params else None
        count = int(params.get("count", "10"))
        points = [
            p
            for p in series
            if (
                start is None
                or _parse_time(p["timestamp"]) > start
                or (inclusive and _parse_time(p["timestamp"]) == start)
            )
            and (end is None or _parse_time(p["timestamp"]) <= end)
        ]
        return points[:count]

    def _series(self, cid: str, interval: str) -> list[dict[str, Any]] | None:
        if interval in ("daily", "1d"):
            return list(self.ds["daily"].get(cid, []))
        if interval in ("hourly", "1h"):
            return list(self.ds["hourly"].get(cid, []))
        return None

    # ------------------------------------------------------------ crypto

    def _map(self, params: dict[str, str]) -> Reply:
        wanted = {s.upper() for s in _split(params, "symbol")}
        rows = [m for m in self.ds["map"] if not wanted or m["symbol"].upper() in wanted]
        return 200, _envelope(rows, 0, string_code=False)

    def _quotes_latest(self, params: dict[str, str]) -> Reply:
        items = []
        for cid in self._ids(params):
            q = self.ds["latest"][cid]
            usd = {
                k: q.get(k)
                for k in (
                    "price",
                    "percent_change_24h",
                    "percent_change_7d",
                    "percent_change_30d",
                    "market_cap",
                    "last_updated",
                )
            }
            items.append(
                {k: q.get(k) for k in ("id", "symbol", "name", "slug", "cmc_rank", "last_updated")}
                | {"quote": [{"id": 2781, "symbol": "USD"} | usd]}
            )
        if not items:
            return _error(400, 400, 'Invalid value for "id"')
        return 200, _envelope(items, math.ceil(len(items) / 250), string_code=True)

    def _quotes_hist(self, params: dict[str, str]) -> Reply:
        ids = self._ids(params)
        series = self._series(ids[0], params.get("interval", "daily")) if ids else None
        if series is None:
            return _error(400, 400, 'Invalid value for "id" or "interval"')
        points = self._window(series, params)
        if isinstance(points, tuple):
            return points
        q = self.ds["latest"][ids[0]]
        quotes = [
            {
                "timestamp": p["timestamp"],
                "quote": {
                    "USD": {
                        "price": p["price"],
                        "market_cap": p.get("market_cap"),
                        "timestamp": p["timestamp"],
                    }
                },
            }
            for p in points
        ]
        data = {ids[0]: {"id": q["id"], "symbol": q["symbol"], "name": q["name"], "quotes": quotes}}
        return 200, _envelope(data, max(1, math.ceil(len(quotes) / 100)), string_code=False)

    def _price_perf(self, params: dict[str, str]) -> Reply:
        if self.plan in BASIC_PLANS:
            return _error(
                403, 1006, "Your API Key subscription plan doesn't support this endpoint."
            )
        return 200, _envelope({}, 1, string_code=False)  # no ATH data is frozen

    # ------------------------------------------------------------ market-wide

    def _global_latest(self, params: dict[str, str]) -> Reply:
        g = self.ds["global"]["latest"]
        data = {
            "btc_dominance": g["btc_dominance"],
            "last_updated": g["last_updated"],
            "quote": {
                "USD": {
                    "total_market_cap": g["total_market_cap"],
                    "last_updated": g["last_updated"],
                }
            },
        }
        return 200, _envelope(data, 1, string_code=False)

    def _global_hist(self, params: dict[str, str]) -> Reply:
        points = self._window(list(self.ds["global"]["daily"]), params)
        if isinstance(points, tuple):
            return points
        quotes = [
            {
                "timestamp": p["timestamp"],
                "btc_dominance": p["btc_dominance"],
                "quote": {
                    "USD": {"total_market_cap": p["total_market_cap"], "timestamp": p["timestamp"]}
                },
            }
            for p in points
        ]
        return 200, _envelope({"quotes": quotes}, max(1, math.ceil(len(quotes) / 100)), False)

    def _fng_latest(self, params: dict[str, str]) -> Reply:
        return 200, _envelope(self.ds["fear_greed"]["latest"], 1, string_code=True)

    def _fng_hist(self, params: dict[str, str]) -> Reply:
        start = int(params.get("start", "1"))
        limit = int(params.get("limit", "50"))
        rows = self.ds["fear_greed"]["daily"][start - 1 : start - 1 + limit]
        return 200, _envelope(rows, 1, string_code=True)

    def _alt_latest(self, params: dict[str, str]) -> Reply:
        return 200, _envelope(self.ds["altseason"]["latest"], 1, string_code=False)

    def _alt_hist(self, params: dict[str, str]) -> Reply:
        timeframe = params.get("timeframe", "7d")
        days = {"7d": 7, "30d": 30, "90d": 90}.get(timeframe)
        if days is None:
            return _error(400, 400, 'Invalid value for "timeframe"')
        points = self.ds["altseason"]["daily"][-days:]
        return 200, _envelope({"timeframe": timeframe, "points": points}, 1, string_code=False)

    # ------------------------------------------------------------ RWA

    def _rwa_assets(self, params: dict[str, str]) -> list[dict[str, Any]]:
        ids = set(_split(params, "rwa_id"))
        syms = {s.upper() for s in _split(params, "symbol")}
        return [
            a
            for a in self.ds["rwa"]
            if (not ids and not syms) or str(a["rwa_id"]) in ids or a["symbol"].upper() in syms
        ]

    def _rwa_map(self, params: dict[str, str]) -> Reply:
        keys = ("rwa_id", "symbol", "name", "asset_type", "has_tokens")
        rows = [{k: a.get(k) for k in keys} for a in self._rwa_assets(params)]
        return 200, _envelope(
            {"rwa_assets": rows, "total_size": len(rows), "has_more": False}, 0, string_code=True
        )

    def _rwa_latest(self, params: dict[str, str]) -> Reply:
        rows = [{k: v for k, v in a.items() if k != "daily"} for a in self._rwa_assets(params)]
        return 200, _envelope({"rwa_assets": rows}, max(1, math.ceil(len(rows) / 250)), True)

    def _rwa_hist(self, params: dict[str, str]) -> Reply:
        rows = []
        for a in self._rwa_assets(params):
            points = self._window(list(a.get("daily", [])), params, inclusive=True)
            if isinstance(points, tuple):
                return points
            rows.append({"rwa_id": a["rwa_id"], "symbol": a["symbol"], "quotes": points})
        n = sum(len(r["quotes"]) for r in rows)
        return 200, _envelope({"rwa_assets": rows}, math.ceil(n / 100), string_code=True)
