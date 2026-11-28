"""Live probe (T0.5): one small call per CMC endpoint, saved as stripped fixtures.

Run only through `CONFIRM_LIVE=yes make probe`, after Tien's yes. Each call is saved to
`src/receipts/cmc/fixtures/probe/<name>.json` with its endpoint, params, HTTP status, fetch time
and the response body. The API key is sent only as a request header and is redacted from
anything written to disk. Plan errors and network errors are recorded, never raised.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from receipts.config import Settings

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "probe"
REDACTED = "<redacted>"

Params = dict[str, str]


@dataclass(frozen=True)
class Call:
    """One probe call. `params_from` derives params from earlier results (or None to skip)."""

    name: str
    path: str
    params: Params = field(default_factory=dict)
    params_from: Callable[[dict[str, Any]], Params | None] | None = None


@dataclass
class Outcome:
    """What one probe call returned."""

    name: str
    http_status: int | None
    error_code: str | None
    credits: int
    note: str = ""


def _iso(d: date, hhmm: str = "00:00") -> str:
    return f"{d.isoformat()}T{hhmm}:00Z"


def _rwa_params(results: dict[str, Any]) -> Params | None:
    """Pick the first RWA asset with tokens from the map result."""
    body = results.get("rwa_map", {}).get("response") or {}
    data = body.get("data") if isinstance(body, dict) else None
    assets = data.get("rwa_assets", []) if isinstance(data, dict) else []
    for asset in assets:
        if isinstance(asset, dict) and asset.get("has_tokens") and asset.get("rwa_id"):
            return {"rwa_id": str(asset["rwa_id"])}
    return None


def build_calls(today: date) -> list[Call]:
    """The probe plan: smallest params per endpoint, answering CMC_API_NOTES §4."""
    d3, d2 = today - timedelta(days=3), today - timedelta(days=2)
    old = today - timedelta(days=400)

    def rwa_hist(results: dict[str, Any]) -> Params | None:
        base = _rwa_params(results)
        if base is None:
            return None
        return base | {"time_start": _iso(d3), "count": "2", "interval": "daily"}

    return [
        Call("map_btc", "/v1/cryptocurrency/map", {"symbol": "BTC"}),
        Call("quotes_latest_v3", "/v3/cryptocurrency/quotes/latest", {"id": "1"}),
        Call(
            "quotes_hist_daily",
            "/v3/cryptocurrency/quotes/historical",
            {
                "id": "1",
                "time_start": _iso(d3),
                "time_end": _iso(d2, "23:59"),
                "interval": "daily",
                "count": "2",
            },
        ),
        Call(
            "quotes_hist_24h_close",
            "/v3/cryptocurrency/quotes/historical",
            {"id": "1", "time_start": _iso(d3, "23:59"), "interval": "24h", "count": "1"},
        ),
        Call(
            "quotes_hist_400d",
            "/v3/cryptocurrency/quotes/historical",
            {"id": "1", "time_start": _iso(old), "interval": "daily", "count": "1"},
        ),
        Call("price_perf_ath", "/v2/cryptocurrency/price-performance-stats/latest", {"id": "1"}),
        Call("global_latest", "/v1/global-metrics/quotes/latest"),
        Call(
            "global_hist_daily",
            "/v1/global-metrics/quotes/historical",
            {"time_start": _iso(d3), "interval": "daily", "count": "2"},
        ),
        Call("fng_latest", "/v3/fear-and-greed/latest"),
        Call("fng_hist", "/v3/fear-and-greed/historical", {"limit": "500"}),
        Call("altseason_latest", "/v1/altcoin-season-index/latest"),
        Call("altseason_hist", "/v1/altcoin-season-index/historical", {"timeframe": "7d"}),
        Call("rwa_map", "/v5/real-world-assets/map", {"asset_type": "commodity", "limit": "5"}),
        Call("rwa_quotes_latest", "/v5/real-world-assets/quotes/latest", params_from=_rwa_params),
        Call("rwa_quotes_hist", "/v5/real-world-assets/quotes/historical", params_from=rwa_hist),
        Call("key_info", "/v1/key/info"),  # the key's plan and credit usage (T2.10)
    ]


def redact(obj: Any, secret: str) -> Any:
    """Return `obj` with every occurrence of `secret` in strings replaced by REDACTED."""
    if isinstance(obj, str):
        return obj.replace(secret, REDACTED) if secret else obj
    if isinstance(obj, list):
        return [redact(x, secret) for x in obj]
    if isinstance(obj, dict):
        return {k: redact(v, secret) for k, v in obj.items()}
    return obj


def _status_of(body: Any) -> tuple[str | None, int]:
    status = body.get("status") if isinstance(body, dict) else None
    if not isinstance(status, dict):
        return None, 0
    code = status.get("error_code")
    credits = status.get("credit_count")
    return (None if code is None else str(code)), (credits if isinstance(credits, int) else 0)


async def run_probe(
    client: httpx.AsyncClient,
    api_key: str,
    out_dir: Path,
    today: date,
    *,
    only: frozenset[str] | None = None,
    suffix: str = "",
) -> list[Outcome]:
    """Run the probe calls in order (all, or the `only` names), save each, return the outcomes.

    `suffix` is added to each saved name, so a re-probe on another plan keeps the old records.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, Any] = {}
    outcomes: list[Outcome] = []
    for planned in build_calls(today):
        if only is not None and planned.name not in only:
            continue
        call = Call(planned.name + suffix, planned.path, planned.params, planned.params_from)
        params = call.params
        if call.params_from is not None:
            derived = call.params_from(results)
            if derived is None:
                outcomes.append(Outcome(call.name, None, None, 0, "skipped: no input id"))
                continue
            params = derived
        record: dict[str, Any] = {
            "endpoint": call.path,
            "params": params,
            "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "served_from": "live",
        }
        try:
            resp = await client.get(
                call.path, params=params, headers={"X-CMC_PRO_API_KEY": api_key}
            )
            try:
                body: Any = resp.json()
            except ValueError:
                body = {"non_json_body": resp.text[:500]}
            record |= {"http_status": resp.status_code, "response": body}
            code, credits = _status_of(body)
            outcomes.append(Outcome(call.name, resp.status_code, code, credits))
        except httpx.HTTPError as exc:
            record |= {"http_status": None, "response": None, "network_error": type(exc).__name__}
            outcomes.append(Outcome(call.name, None, None, 0, f"network: {type(exc).__name__}"))
        record = redact(record, api_key)
        results[call.name] = record
        text = json.dumps(record, indent=2, sort_keys=True) + "\n"
        (out_dir / f"{call.name}.json").write_text(text, encoding="utf-8")
    return outcomes


def format_report(outcomes: list[Outcome]) -> str:
    """Render the outcomes as a table plus the credit total."""
    lines = [f"{'call':<24}{'http':>6}{'code':>7}{'credits':>9}  note"]
    for o in outcomes:
        http = "-" if o.http_status is None else str(o.http_status)
        lines.append(f"{o.name:<24}{http:>6}{o.error_code or '-':>7}{o.credits:>9}  {o.note}")
    lines.append(f"TOTAL credits used: {sum(o.credits for o in outcomes)}")
    return "\n".join(lines)


def parse_args(argv: list[str]) -> tuple[frozenset[str] | None, str]:
    """`--only a,b` (call names) and `--suffix _x` (added to the saved file names)."""
    parser = argparse.ArgumentParser(prog="probe")
    parser.add_argument("--only", help="comma-separated call names")
    parser.add_argument("--suffix", default="")
    args = parser.parse_args(argv)
    only = frozenset(n.strip() for n in args.only.split(",")) if args.only else None
    return only, str(args.suffix)


async def _main(argv: list[str]) -> int:  # pragma: no cover - live entry point
    only, suffix = parse_args(argv)
    settings = Settings()
    if settings.cmc_api_key is None or not settings.cmc_api_key.get_secret_value():
        print("probe: CMC_API_KEY is not set in .env")
        return 1
    async with httpx.AsyncClient(base_url=settings.cmc_base_url, timeout=20.0) as client:
        outcomes = await run_probe(
            client,
            settings.cmc_api_key.get_secret_value(),
            FIXTURE_DIR,
            datetime.now(UTC).date(),
            only=only,
            suffix=suffix,
        )
    print(format_report(outcomes))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(asyncio.run(_main(sys.argv[1:])))
