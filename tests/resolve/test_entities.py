"""Tests for receipts.resolve.entities (MOCK_MODE fixtures; no network)."""

from typing import Any

import pytest

from receipts.cmc import client as cc
from receipts.config import Settings
from receipts.resolve import entities as e


def resolver(fixture_set: str = "demo") -> e.EntityResolver:
    s = Settings(mock_mode=True, cmc_fixture_set=fixture_set)
    return e.EntityResolver(cc.build_client(s))


@pytest.mark.parametrize("subject", ["BTC", "btc", "bitcoin", "Bitcoin", " $BTC ", "XBT"])
async def test_bitcoin_aliases_resolve_to_id_1_with_rank_note(subject: str) -> None:
    r = await resolver().coin(subject)
    assert r is not None
    assert (r.kind, r.id, r.symbol, r.name) == ("coin", 1, "BTC", "Bitcoin")
    assert r.note == "BTC matches 2 coins; using Bitcoin (rank 1)"
    assert r.evidence is not None
    assert r.evidence.endpoint == "/v1/cryptocurrency/map"


@pytest.mark.parametrize(("subject", "cid"), [("Ether", 1027), ("solana", 5426), ("Ripple", 52)])
async def test_other_coins(subject: str, cid: int) -> None:
    r = await resolver().coin(subject)
    assert r is not None
    assert (r.id, r.note) == (cid, None)


async def test_mixed_case_cmc_symbol_from_real_set() -> None:
    r = await resolver("real-2026-11-22").coin("XAUT")
    assert r is not None
    assert (r.id, r.symbol) == (5176, "XAUt")
    paxg = await resolver("real-2026-11-22").coin("Pax Gold")
    assert paxg is not None
    assert paxg.id == 4705


async def test_unknown_coin_is_none() -> None:
    assert await resolver().coin("NOPE") is None


@pytest.mark.parametrize(
    ("subject", "rid"), [("gold", 1), ("Tokenized Gold", 1), ("NVDA", 2), ("Nvidia", 2)]
)
async def test_rwa(subject: str, rid: int) -> None:
    r = await resolver().rwa(subject)
    assert r is not None
    assert (r.kind, r.id) == ("rwa", rid)


async def test_unknown_rwa_is_none() -> None:
    assert await resolver().rwa("platinum") is None


def test_normalize_and_symbols() -> None:
    assert e.normalize("  Tether   Gold ") == "tether gold"
    assert e.normalize("$eth") == "eth"
    assert e.normalize("$100") == "$100"  # not a cashtag
    assert e.coin_symbol("Tether Gold") == "XAUT"
    assert e.coin_symbol("pepe") == "PEPE"
    assert e.rwa_symbol("silver") == "SILVER"
    assert e.rwa_symbol("CL") == "CL"


def test_pick_by_rank_unranked_last_and_notes() -> None:
    rows: list[dict[str, Any]] = [
        {"id": 9, "name": "Scam", "rank": None},
        {"id": 3, "name": "Other", "rank": 3500},
    ]
    best, note = e.pick_by_rank("BTC", rows)
    assert best["id"] == 3
    assert note == "BTC matches 2 coins; using Other (rank 3500)"
    only_unranked = [{"id": 9, "name": "Scam", "rank": None}, {"id": 8, "name": "B", "rank": None}]
    assert e.pick_by_rank("X", only_unranked)[1] == "X matches 2 coins; using Scam (no rank)"
    assert e.pick_by_rank("X", [{"id": 1, "name": "A", "rank": 1}])[1] is None


async def test_rwa_handles_non_dict_data() -> None:
    class Fake:
        def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
            return 200, {"status": {"error_code": "0", "credit_count": 0}, "data": None}

    client = cc.CmcClient(Settings(mock_mode=True), fixtures=Fake())
    assert await e.EntityResolver(client).rwa("gold") is None
    assert await e.EntityResolver(client).coin("BTC") is None
