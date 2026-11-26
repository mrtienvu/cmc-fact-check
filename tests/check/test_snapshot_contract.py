"""T1.18: the snapshot job's payloads are what the fetch fallback reads (writer ↔ reader).

The job snapshots the demo fixtures into a DB; then a client whose every paid endpoint (and
the map endpoints) answer with a plan error must still check claims from those snapshots,
through the Fetcher and through the whole Pipeline.
"""

from datetime import UTC, date, datetime
from typing import Any

import pytest

from receipts import snapshot as snap
from receipts.check import checkers as c
from receipts.check.fetch import Fetcher
from receipts.check.pipeline import Pipeline
from receipts.check.tolerances import DEFAULTS
from receipts.cmc import client as cc
from receipts.config import Settings
from receipts.models import Claim
from receipts.store import db

TODAY = date(2026, 11, 22)
PLAN = (403, {"status": {"error_code": 1006, "error_message": "plan", "credit_count": 0}})


class Blocked:
    """Every endpoint, the map endpoints included, answers with a plan error."""

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
        return PLAN


async def snapshotted() -> Any:
    conn = db.connect(":memory:")
    settings = Settings(mock_mode=True, cmc_fixture_set="demo")
    when = datetime(2026, 11, 22, 14, 0, tzinfo=UTC)
    report = await snap.take_snapshot(cc.build_client(settings), conn, [], when)
    assert report.errors == []
    return conn


def claim(**kw: Any) -> Claim:
    return Claim(**({"span": "x", "subject": "BTC", "value": 1, "unit": "usd"} | kw))


@pytest.mark.parametrize(
    "cl",
    [
        claim(type="price", value=97412.5),
        claim(type="mcap", value=1.93e12),
        claim(type="change", unit="pct", window="24h", value=1),
        claim(type="total_mcap", subject=None, value=3.12e12),
        claim(type="btc_dominance", subject=None, unit="pct", value=58.2),
        claim(type="fear_greed", subject=None, unit="index", value=38),
        claim(type="rwa_avg_price", subject="GOLD", value=2651.8),
    ],
    ids=lambda cl: cl.type,
)
async def test_job_payloads_feed_the_fallback(cl: Claim) -> None:
    conn = await snapshotted()
    blocked = cc.CmcClient(Settings(mock_mode=True), fixtures=Blocked())
    obs = await Fetcher(blocked, conn=conn).observe(cl, TODAY, TODAY)
    assert obs.unavailable is None, cl.type
    r = c.check_claim(cl, obs, DEFAULTS, day=TODAY, today=TODAY)
    assert r.verdict != "cant_check", (cl.type, r.rule)
    assert {e.served_from for e in r.evidence} == {"snapshot"}


async def test_pipeline_uses_snapshots_when_everything_is_blocked() -> None:
    conn = await snapshotted()
    settings = Settings(mock_mode=True)
    pipeline = Pipeline(settings, cc.CmcClient(settings, conn=conn, fixtures=Blocked()), conn=conn)
    receipt = await pipeline.check("BTC at $97,400 and ETH at $3,410.", TODAY)
    assert [r.verdict for r in receipt.results] == ["correct", "correct"]
    for r in receipt.results:
        assert r.evidence[-1].served_from == "snapshot"
