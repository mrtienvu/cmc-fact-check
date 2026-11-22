"""Build the frozen "demo day" dataset (T0.6): `make fixtures-freeze`.

The values are the prototype's mock data (docs/prototype/index.html), so the golden tests can
reproduce the prototype's verdicts. Field names, id types, timestamp formats and F&G labels
follow the real responses recorded by the probe (fixtures/probe/). Everything is deterministic:
no clock and no network. See fixtures/demo/README.md for what is real and what is synthetic.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

TODAY = date(2026, 11, 22)
DAYS = 35  # daily history length, ending today
HOURLY_DAYS = 30  # Basic's intraday window: hourly points for the 30 days before today
LAST_UPDATED = "2026-11-22T12:00:00.000Z"
DEMO_PATH = Path(__file__).parent / "fixtures" / "demo" / "dataset.json"

# Prototype COINS / START (index 29 = today, index 0 = 29 days ago).
COINS: dict[str, dict[str, Any]] = {
    "BTC": {
        "id": 1,
        "name": "Bitcoin",
        "slug": "bitcoin",
        "rank": 1,
        "price": 97412.50,
        "p24": -1.82,
        "p7": 3.40,
        "mcap": 1.93e12,
        "start": 88250.00,
    },
    "ETH": {
        "id": 1027,
        "name": "Ethereum",
        "slug": "ethereum",
        "rank": 2,
        "price": 3412.20,
        "p24": -3.10,
        "p7": -1.25,
        "mcap": 411.0e9,
        "start": 3120.00,
    },
    "SOL": {
        "id": 5426,
        "name": "Solana",
        "slug": "solana",
        "rank": 5,
        "price": 221.40,
        "p24": -4.60,
        "p7": 6.80,
        "mcap": 105.3e9,
        "start": 180.10,
    },
    "XRP": {
        "id": 52,
        "name": "XRP",
        "slug": "xrp",
        "rank": 4,
        "price": 1.42,
        "p24": -2.05,
        "p7": 1.10,
        "mcap": 81.4e9,
        "start": 1.31,
    },
}
# Real decoy from the probe: symbol BTC is shared by low-ranked coins.
DECOYS = [
    {"id": 38552, "symbol": "BTC", "name": "Bitcoin Base", "slug": "bitcoin-base", "rank": 3161}
]
OVERRIDES = {("ETH", 8): 3250.40, ("XRP", 8): 1.351}  # prototype values on 1 Nov
FNG_PROTO = [
    55,
    57,
    58,
    60,
    62,
    60,
    59,
    61,
    61,
    58,
    56,
    55,
    52,
    50,
    49,
    51,
    50,
    48,
    47,
    45,
    46,
    44,
    43,
    42,
    41,
    44,
    42,
    44,
    44,
    38,
]
FNG_EARLIER = [52, 54, 53, 56, 55]  # synthetic, the 5 days before the prototype window
GLOBAL_TODAY = {"total_market_cap": 3.12e12, "btc_dominance": 58.20}
RWA: list[dict[str, Any]] = [
    {
        "rwa_id": 1,
        "symbol": "GOLD",
        "name": "Gold",
        "asset_type": "commodity",
        "avg": 2651.80,
        "tokens": [
            ("F", "Ethereum", 2648.40),
            ("G", "Ethereum", 2653.10),
            ("H", "Polygon", 2702.00),
        ],
    },
    {
        "rwa_id": 2,
        "symbol": "NVDA",
        "name": "Nvidia Corp",
        "asset_type": "stock",
        "avg": 184.40,
        "tokens": [("C", "Ethereum", 184.05), ("A", "Solana", 184.31), ("E", "Solana", 188.62)],
    },
]


def proto_rng(seed: int) -> Callable[[], float]:
    """Port of the prototype's Park-Miller generator, so histories match it exactly."""
    s = seed % 2147483647
    if s <= 0:
        s += 2147483646

    def nxt() -> float:
        nonlocal s
        s = s * 16807 % 2147483647
        return s / 2147483647

    return nxt


def _r(x: float, symbol: str) -> float:
    return round(x, 4 if symbol == "XRP" else 2)


def proto_history(symbol: str, index: int) -> list[float]:
    """The prototype's 30-day HISTORY for one coin (index = position in COINS)."""
    c, r = COINS[symbol], proto_rng(91 + index * 17)
    a, b, out = c["start"], c["price"], []
    for d in range(30):
        base = a + (b - a) * d / 29
        noise = 0.0 if d in (0, 29) else (r() - 0.5) * 0.04 * base
        out.append(_r(base + noise, symbol))
    out[0], out[29] = a, b
    for (sym, i), v in OVERRIDES.items():
        if sym == symbol:
            out[i] = v
    return out


def daily_history(symbol: str, index: int) -> list[float]:
    """35 daily values ending today: 5 synthetic days, then the prototype's 30."""
    r, start = proto_rng(500 + index), COINS[symbol]["start"]
    earlier = [_r(start * (1 + 0.004 * k + (r() - 0.5) * 0.02), symbol) for k in range(5, 0, -1)]
    return earlier + proto_history(symbol, index)


def iso(d: date, hour: int = 0) -> str:
    """CMC-style ISO timestamp, e.g. 2026-11-20T00:00:00.000Z."""
    return f"{d.isoformat()}T{hour:02d}:00:00.000Z"


def fng_label(value: int) -> str:
    """CMC's classification bands, with the casing the live API returns ("Extreme fear")."""
    if value < 20:
        return "Extreme fear"
    if value < 40:
        return "Fear"
    if value < 60:
        return "Neutral"
    if value < 80:
        return "Greed"
    return "Extreme greed"


def _day(i: int) -> date:
    return TODAY - timedelta(days=DAYS - 1 - i)


def build_dataset() -> dict[str, Any]:
    """Return the whole demo dataset as a JSON-ready dict."""
    latest, daily, hourly = {}, {}, {}
    for index, (sym, c) in enumerate(COINS.items()):
        hist = daily_history(sym, index)
        supply = c["mcap"] / c["price"]
        cid = str(c["id"])
        latest[cid] = {
            "id": c["id"],
            "symbol": sym,
            "name": c["name"],
            "slug": c["slug"],
            "cmc_rank": c["rank"],
            "price": c["price"],
            "percent_change_24h": c["p24"],
            "percent_change_7d": c["p7"],
            "percent_change_30d": round((c["price"] / hist[DAYS - 30] - 1) * 100, 2),
            "market_cap": c["mcap"],
            "last_updated": LAST_UPDATED,
        }
        daily[cid] = [
            {"timestamp": iso(_day(i)), "price": p, "market_cap": round(p * supply, 2)}
            for i, p in enumerate(hist)
        ]
        r = proto_rng(700 + index)
        points = []
        for i in range(DAYS - 1 - HOURLY_DAYS, DAYS - 1):
            p0, p1 = hist[i], hist[i + 1]
            for h in range(24):
                base = p0 + (p1 - p0) * h / 24
                price = p0 if h == 0 else _r(base * (1 + (r() - 0.5) * 0.006), sym)
                points.append({"timestamp": iso(_day(i), h), "price": price})
        hourly[cid] = points

    fng = FNG_EARLIER + FNG_PROTO
    fng_daily = [
        {
            "timestamp": str(int(datetime.combine(_day(i), datetime.min.time(), UTC).timestamp())),
            "value": v,
            "value_classification": fng_label(v),
        }
        for i, v in reversed(list(enumerate(fng)))
    ]  # newest first, Unix-seconds strings, as the live API returns them
    r = proto_rng(900)
    glob_daily = [
        {
            "timestamp": iso(_day(i)),
            "btc_dominance": round(57.4 + 0.8 * i / (DAYS - 1) + (r() - 0.5) * 0.3, 4),
            "total_market_cap": round(2.86e12 + 0.26e12 * i / (DAYS - 1), 2),
        }
        for i in range(DAYS)
    ]
    glob_daily[-1] |= GLOBAL_TODAY
    alt_daily = [
        {"timestamp": iso(_day(i)).replace(".000Z", "Z"), "altcoin_index": 30 + (i * 7) % 15}
        for i in range(DAYS)
    ]
    rwa = [
        {
            "rwa_id": a["rwa_id"],
            "symbol": a["symbol"],
            "name": a["name"],
            "asset_type": a["asset_type"],
            "has_tokens": True,
            "average_tokenized_price": a["avg"],
            "last_updated": LAST_UPDATED,
            "tokens": [
                {
                    "crypto_id": 90000 + 10 * a["rwa_id"] + n,
                    "symbol": f"{iss}{a['symbol']}",
                    "name": f"Issuer {iss} {a['name']}",
                    "issuer_id": f"{n:024x}",
                    "issuer_name": f"Issuer {iss}",
                    "price": price,
                    "chain": chain,
                    "volume_24h": 1_000_000.0,
                }
                for n, (iss, chain, price) in enumerate(a["tokens"], start=1)
            ],
        }
        for a in RWA
    ]
    return {
        "meta": {
            "today": TODAY.isoformat(),
            "generator": "receipts.cmc.freeze",
            "version": 1,
            "synthetic_values": True,
            "note": "Prototype mock values in real CMC field names/shapes. See README.md.",
        },
        "map": [
            {"id": c["id"], "symbol": s, "name": c["name"], "slug": c["slug"], "rank": c["rank"]}
            for s, c in COINS.items()
        ]
        + DECOYS,
        "latest": latest,
        "daily": daily,
        "hourly": hourly,
        "fear_greed": {
            "latest": {
                "value": fng[-1],
                "value_classification": fng_label(fng[-1]),
                "update_time": LAST_UPDATED,
            },
            "daily": fng_daily,
        },
        "global": {"latest": {**GLOBAL_TODAY, "last_updated": LAST_UPDATED}, "daily": glob_daily},
        "altseason": {
            "latest": {
                "altcoin_index": alt_daily[-1]["altcoin_index"],
                "snapshot_time": LAST_UPDATED,
            },
            "daily": alt_daily,
        },
        "rwa": rwa,
    }


def render(dataset: dict[str, Any]) -> str:
    """Serialise deterministically (sorted keys, fixed indent, trailing newline)."""
    return json.dumps(dataset, indent=1, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Write the dataset to `argv[0]` (default: fixtures/demo/dataset.json)."""
    args = sys.argv[1:] if argv is None else argv
    path = Path(args[0]) if args else DEMO_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(build_dataset()), encoding="utf-8")
    print(f"fixtures-freeze: wrote {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
