"""Resolve claim subjects to CMC ids (coins) and rwa_ids (real-world assets).

Names and aliases map to symbols through a small table; symbols resolve through the 0-credit
map endpoints. When several coins share a symbol (14 for BTC [probe]), the one with the lowest
CMC rank wins and a note says so. Matching is case-insensitive (CMC uses "XAUt" [probe]).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from receipts.cmc.client import CmcClient
from receipts.models import Evidence

COIN_ALIASES: dict[str, str] = {
    "bitcoin": "BTC",
    "btc": "BTC",
    "xbt": "BTC",
    "ethereum": "ETH",
    "ether": "ETH",
    "eth": "ETH",
    "solana": "SOL",
    "sol": "SOL",
    "xrp": "XRP",
    "ripple": "XRP",
    "tether gold": "XAUT",
    "xaut": "XAUT",
    "pax gold": "PAXG",
    "paxos gold": "PAXG",
    "paxg": "PAXG",
    "bnb": "BNB",
    "binance coin": "BNB",
    "dogecoin": "DOGE",
    "doge": "DOGE",
    "cardano": "ADA",
    "ada": "ADA",
    "tether": "USDT",
    "usdt": "USDT",
    "usd coin": "USDC",
    "usdc": "USDC",
}
# coins whose ticker means one coin to everyone: the top-ranked match needs no note
WELL_KNOWN_COINS = frozenset(COIN_ALIASES.values())
RWA_ALIASES: dict[str, str] = {
    "gold": "GOLD",
    "tokenized gold": "GOLD",
    "xau": "GOLD",
    "silver": "SILVER",
    "tokenized silver": "SILVER",
    "nvidia": "NVDA",
    "nvidia corp": "NVDA",
    "tokenized nvidia": "NVDA",
    "nvda": "NVDA",
}
_CASHTAG = re.compile(r"^\$(?=[A-Za-z])")


@dataclass(frozen=True)
class Resolved:
    """A resolved subject. `kind` says which id space `id` belongs to."""

    kind: str  # "coin" | "rwa"
    id: int
    symbol: str
    name: str
    note: str | None
    evidence: Evidence | None = None


def normalize(subject: str) -> str:
    """Trim, drop a leading cashtag `$`, collapse spaces, lower-case."""
    return " ".join(_CASHTAG.sub("", subject.strip()).split()).lower()


def coin_symbol(subject: str) -> str:
    """Alias → symbol ("Bitcoin" → BTC); unknown subjects are upper-cased as symbols."""
    key = normalize(subject)
    return COIN_ALIASES.get(key, key.upper())


def rwa_symbol(subject: str) -> str:
    """Alias → RWA symbol ("gold" → GOLD); unknown subjects are upper-cased."""
    key = normalize(subject)
    return RWA_ALIASES.get(key, key.upper())


def pick_by_rank(symbol: str, rows: Sequence[dict[str, Any]]) -> tuple[dict[str, Any], str | None]:
    """Choose the lowest-rank match (unranked last); explain when the symbol is ambiguous."""
    best = min(rows, key=lambda r: (r.get("rank") is None, r.get("rank") or 0))
    if len(rows) == 1:
        return best, None
    rank = best.get("rank")
    where = f"rank {rank}" if rank is not None else "no rank"
    return best, f"{symbol} matches {len(rows)} coins; using {best.get('name')} ({where})"


class EntityResolver:
    """Resolves subjects with the CMC client (map endpoints, cached for 24 h)."""

    def __init__(self, client: CmcClient) -> None:
        self.client = client
        self.last_evidence: Evidence | None = None  # kept even when nothing matched

    async def coin(self, subject: str) -> Resolved | None:
        """Coin symbol/name/alias → CMC id, or None if CMC knows no such symbol."""
        symbol = coin_symbol(subject)
        resp = await self.client.get("/v1/cryptocurrency/map", {"symbol": symbol})
        self.last_evidence = resp.evidence
        rows = [r for r in resp.data or [] if str(r.get("symbol", "")).upper() == symbol]
        if not rows:
            return None
        best, note = pick_by_rank(symbol, rows)
        return Resolved(
            "coin", int(best["id"]), str(best["symbol"]), str(best.get("name")), note, resp.evidence
        )

    async def rwa(self, subject: str) -> Resolved | None:
        """RWA asset name/symbol → rwa_id, or None."""
        symbol = rwa_symbol(subject)
        resp = await self.client.get("/v5/real-world-assets/map", {"symbol": symbol})
        self.last_evidence = resp.evidence
        data = resp.data if isinstance(resp.data, dict) else {}
        rows = [a for a in data.get("rwa_assets", []) if str(a.get("symbol", "")).upper() == symbol]
        if not rows:
            return None
        asset = rows[0]
        return Resolved(
            "rwa",
            int(asset["rwa_id"]),
            str(asset["symbol"]),
            str(asset.get("name")),
            None,
            resp.evidence,
        )
