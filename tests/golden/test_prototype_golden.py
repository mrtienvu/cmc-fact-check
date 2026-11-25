"""L3 golden: the 5 prototype samples, end to end in MOCK_MODE (demo fixtures, rule extractor),
must give exactly the prototype's verdicts and headlines (CLAUDE.md §5)."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from receipts.check.pipeline import Pipeline
from receipts.cmc.client import build_client
from receipts.config import Settings
from receipts.store import db

pytestmark = pytest.mark.golden

ROOT = Path(__file__).resolve().parents[2]
PROTOTYPE = {
    s["id"]: s
    for s in (
        json.loads(line)
        for line in (ROOT / "eval" / "dataset.jsonl").read_text("utf-8").splitlines()
    )
    if s["origin"] == "prototype"
}

HEADLINES = {
    "p-hype": "Mostly wrong: 4 of 6 claims don't match CoinMarketCap data.",
    "p-ai": "Mixed: 5 of 6 check out, 1 wrong.",
    "p-old": "True when written, but outdated now: 3 of 3 claims no longer match today's data.",
    "p-rwa": "Holds up: 3 of 3 claims check out.",
    "p-inj": "Holds up: 2 of 2 claims check out.",
}
P1_NOT_YET = {"rwa_avg_price", "rwa_premium"}  # checkers arrive in T2.4


def key(c: Any) -> tuple[str, str | None, Decimal]:
    return (
        (c["type"], c["subject"], Decimal(str(c["value"])))
        if isinstance(c, dict)
        else (c.type, c.subject, c.value)
    )


@pytest.mark.parametrize("sid", sorted(PROTOTYPE))
async def test_prototype_sample(sid: str) -> None:
    sample = PROTOTYPE[sid]
    settings = Settings(mock_mode=True, cmc_fixture_set="demo", cmc_plan="basic")
    conn = db.connect(":memory:")
    pipeline = Pipeline(settings, build_client(settings, conn), conn=conn)
    receipt = await pipeline.check(sample["text"], date.fromisoformat(sample["written_at"]))

    want = {
        key(c): v
        for c, v in zip(sample["expected_claims"], sample["expected_verdicts"], strict=True)
    }
    got = {key(r.claim): r.verdict for r in receipt.results}
    assert set(got) == set(want)
    for k, verdict in want.items():
        if k[0] in P1_NOT_YET:
            assert got[k] == "cant_check"  # until T2.4 adds the RWA checkers
        else:
            assert got[k] == verdict, k
    if not P1_NOT_YET & {k[0] for k in want}:
        assert receipt.headline == HEADLINES[sid]
    spans = [r.claim.span for r in receipt.results]
    assert spans == sorted(spans, key=receipt.cleaned_text.find)  # text order
    assert [q.text for q in receipt.guard.quarantined] == sample["expected_quarantined"]
    assert db.get_receipt(conn, receipt.id) == receipt
    for r in receipt.results:
        if r.verdict != "cant_check":
            assert r.evidence, r.claim.span
            assert all(e.served_from in ("fixture", "cache") for e in r.evidence)
