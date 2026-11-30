"""Tests for receipts.store.db (in-memory or tmp SQLite; no network)."""

import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from receipts.models import CheckResult, Claim, ExtractionReport, GuardReport, Receipt, summarize
from receipts.store import db

FAKE_KEY = "0123456789abcdef" * 2  # secrets-scan:allow (fake, hex32 shape)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def tables(c: sqlite3.Connection) -> set[str]:
    rows = c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {r[0] for r in rows}


def test_connect_creates_parent_dir_and_schema(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "receipts.db"
    c = db.connect(path)
    assert path.exists()
    assert {"api_log", "snapshots", "receipts", "schema_version"} <= tables(c)
    assert db.schema_version(c) == len(db.MIGRATIONS)


def test_migrate_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "r.db"
    db.connect(path).close()
    c = db.connect(path)  # second open re-runs migrate()
    assert db.migrate(c) == len(db.MIGRATIONS)
    assert c.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == len(db.MIGRATIONS)


def test_strip_params() -> None:
    params = {
        "id": "1",
        "CMC_PRO_API_KEY": "x",
        "X-CMC_PRO_API_KEY": "x",
        "Authorization": "Bearer y",
        "bot_token": "z",
        "note": f"k={FAKE_KEY}",
    }
    assert db.strip_params(params) == {"id": "1", "note": db.REDACTED}


def test_log_api_call_strips_and_lists_newest_first(conn: sqlite3.Connection) -> None:
    first = db.log_api_call(
        conn,
        ts="2026-11-22T12:00:00Z",
        endpoint="/v1/a",
        params={"id": 1},
        served_from="live",
        http_status=200,
        error_code="0",
        credits=1,
        duration_ms=120,
        check_id="r_abcd",
    )
    second = db.log_api_call(
        conn,
        ts="2026-11-22T12:00:01Z",
        endpoint="/v2/b",
        params={"api_key": FAKE_KEY, "q": FAKE_KEY},
        served_from="cache",
    )
    assert second == first + 1
    rows = db.recent_api_log(conn, limit=10)
    assert [r["endpoint"] for r in rows] == ["/v2/b", "/v1/a"]
    assert rows[0]["params"] == {"q": db.REDACTED}
    assert rows[1]["credits"] == 1
    assert rows[1]["check_id"] == "r_abcd"
    assert len(db.recent_api_log(conn, limit=1)) == 1


def test_api_log_by_ids(conn: sqlite3.Connection) -> None:
    ids = [
        db.log_api_call(conn, ts="t", endpoint=f"/e{i}", params={}, served_from="fixture")
        for i in range(4)
    ]
    rows = db.api_log_by_ids(conn, [ids[0], ids[2], ids[2], 999])
    assert [r["endpoint"] for r in rows] == ["/e2", "/e0"]  # newest first, no repeats
    assert rows[0]["params"] == {}
    assert db.api_log_by_ids(conn, []) == []


def test_key_never_reaches_the_table(conn: sqlite3.Connection) -> None:
    db.log_api_call(
        conn,
        ts="t",
        endpoint="/e",
        params={"X-CMC_PRO_API_KEY": FAKE_KEY, "echo": FAKE_KEY},  # secrets-scan:allow (fake)
        served_from="live",
    )
    dump = "\n".join(conn.iterdump())
    assert FAKE_KEY not in dump


def test_snapshots(conn: sqlite3.Connection) -> None:
    assert db.snapshot_coverage(conn) == {"from": None, "to": None}
    assert db.save_snapshot(conn, "quotes", "1", "2026-11-22T10:00:00+00:00", {"price": 1})
    assert not db.save_snapshot(conn, "quotes", "1", "2026-11-22T10:00:00+00:00", {"price": 2})
    db.save_snapshot(conn, "quotes", "1", "2026-11-22T11:00:00+00:00", {"price": 3})
    db.save_snapshot(conn, "global", "", "2026-11-22T09:00:00+00:00", {"btc_dominance": 58})
    at = datetime(2026, 11, 22, 10, 40, tzinfo=UTC)
    near = db.nearest_snapshot(conn, "quotes", "1", at, max_seconds=3600)
    assert near == {"taken_at": "2026-11-22T11:00:00+00:00", "payload": {"price": 3}}
    assert db.nearest_snapshot(conn, "quotes", "1", at, max_seconds=60) is None
    assert db.nearest_snapshot(conn, "quotes", "1027", at, max_seconds=99999) is None
    assert db.snapshot_coverage(conn) == {
        "from": "2026-11-22T09:00:00+00:00",
        "to": "2026-11-22T11:00:00+00:00",
    }


def make_receipt(rid: str = "r_7Kq2mX") -> Receipt:
    result = CheckResult(
        claim=Claim(
            span="BTC $97K", type="price", subject="BTC", value=Decimal("97000"), unit="usd"
        ),
        verdict="correct",
        claimed_display="$97,000.00",
        actual_display="$97,412.50",
        diff_display="−0.42%",
        rule="±0.5% correct, ±3% roughly right",
    )
    return Receipt(
        id=rid,
        text="BTC $97K",
        cleaned_text="BTC $97K",
        written_at=date(2026, 11, 22),
        source="tweet",
        checked_at="2026-11-22T12:00:00Z",
        plan="basic",
        guard=GuardReport(),
        extraction=ExtractionReport(extractor="rules"),
        results=[result],
        summary=summarize([result]),
        headline="1 correct",
    )


def test_receipts_round_trip_and_replace(conn: sqlite3.Connection) -> None:
    r = make_receipt()
    db.save_receipt(conn, r)
    assert db.get_receipt(conn, r.id) == r
    db.save_receipt(conn, r.model_copy(update={"headline": "updated"}))
    loaded = db.get_receipt(conn, r.id)
    assert loaded is not None
    assert loaded.headline == "updated"
    assert conn.execute("SELECT COUNT(*) FROM receipts").fetchone()[0] == 1
    assert db.get_receipt(conn, "r_missing") is None


def test_snapshot_subject_by_symbol() -> None:
    conn = db.connect(":memory:")
    ev = {
        "endpoint": "e",
        "params": {},
        "fetched_at": "t",
        "served_from": "live",
        "credits": 1,
        "call_id": 1,
    }
    db.save_snapshot(
        conn, "coin", "1", "2026-11-22T13:00:00Z", {"data": {"symbol": "BTC"}, "evidence": ev}
    )
    db.save_snapshot(
        conn, "rwa", "1", "2026-11-22T13:00:00Z", {"data": {"symbol": "GOLD"}, "evidence": ev}
    )
    assert db.snapshot_subject_by_symbol(conn, "coin", "btc") == "1"
    assert db.snapshot_subject_by_symbol(conn, "rwa", "GOLD") == "1"
    assert db.snapshot_subject_by_symbol(conn, "coin", "ETH") is None


def test_file_db_uses_wal_and_waits_for_locks(tmp_path: Path) -> None:
    # web and the snapshot job share one file in Docker (T3.4)
    conn = db.connect(tmp_path / "r.db")
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == db.BUSY_TIMEOUT_MS
    other = db.connect(tmp_path / "r.db")
    with conn:
        conn.execute(
            "INSERT INTO api_log (ts, endpoint, params, served_from) VALUES ('t','e','{}','live')"
        )
    assert other.execute("SELECT count(*) FROM api_log").fetchone()[0] == 1
    memory = db.connect(":memory:")
    assert memory.execute("PRAGMA journal_mode").fetchone()[0] == "memory"


def test_live_credits_on_counts_only_live_calls_of_that_utc_day() -> None:
    conn = db.connect(":memory:")
    for ts, served, credits in [
        ("2026-11-27T00:00:05+00:00", "live", 2),
        ("2026-11-27T23:59:59+00:00", "live", 3),
        ("2026-11-27T12:00:00+00:00", "cache", 0),
        ("2026-11-27T12:00:00+00:00", "fixture", 1),
        ("2026-11-26T23:59:59+00:00", "live", 7),
    ]:
        db.log_api_call(conn, ts=ts, endpoint="/e", params={}, served_from=served, credits=credits)
    assert db.live_credits_on(conn, date(2026, 11, 27)) == 5
    assert db.live_credits_on(conn, date(2026, 11, 28)) == 0


def test_latest_snapshot(conn: sqlite3.Connection) -> None:
    assert db.latest_snapshot(conn, "ath", "1") is None
    db.save_snapshot(conn, "ath", "1", "2026-12-09T10:00:00Z", {"high": 1})
    db.save_snapshot(conn, "ath", "1", "2026-12-09T11:00:00Z", {"high": 2})
    db.save_snapshot(conn, "ath", "2", "2026-12-09T12:00:00Z", {"high": 3})
    latest = db.latest_snapshot(conn, "ath", "1")
    assert latest == {"taken_at": "2026-12-09T11:00:00Z", "payload": {"high": 2}}
