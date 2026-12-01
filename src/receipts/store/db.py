"""SQLite store (stdlib sqlite3, no ORM): api_log, snapshots, receipts.

Migrations are numbered SQL scripts recorded in `schema_version`; `migrate()` applies only the
pending ones, so running it again is a no-op. api_log never stores credentials: credential-like
param names are dropped and secret-looking values are redacted (CLAUDE.md §4.2).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from receipts.models import Receipt
from receipts.secrets_scan import PATTERNS

REDACTED = "<redacted>"
CREDENTIAL_NAMES = ("api_key", "apikey", "authorization", "token", "secret", "password")

MIGRATIONS: list[str] = [
    # 1: initial schema
    """
    CREATE TABLE api_log (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        ts          TEXT    NOT NULL,
        endpoint    TEXT    NOT NULL,
        params      TEXT    NOT NULL,
        http_status INTEGER,
        error_code  TEXT,
        credits     INTEGER NOT NULL DEFAULT 0,
        served_from TEXT    NOT NULL,
        duration_ms INTEGER,
        check_id    TEXT
    );
    CREATE INDEX api_log_ts ON api_log (ts);
    CREATE TABLE snapshots (
        id       INTEGER PRIMARY KEY AUTOINCREMENT,
        kind     TEXT NOT NULL,
        subject  TEXT NOT NULL DEFAULT '',
        taken_at TEXT NOT NULL,
        payload  TEXT NOT NULL,
        UNIQUE (kind, subject, taken_at)
    );
    CREATE TABLE receipts (
        id         TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        written_at TEXT NOT NULL,
        source     TEXT,
        payload    TEXT NOT NULL
    );
    """,
]


BUSY_TIMEOUT_MS = 10_000  # a writer waits up to 10 s for the other process's lock


def connect(path: Path | str) -> sqlite3.Connection:
    """Open (creating parent dirs) and migrate the database. ':memory:' is allowed."""
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_MS / 1000)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    if str(path) != ":memory:":
        # web and the snapshot job share the file (Docker, T3.4): readers never block writers
        conn.execute("PRAGMA journal_mode = WAL")
    migrate(conn)
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    """Current applied migration number (0 for an empty database)."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return int(row[0] or 0)


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations, each in its own transaction. Returns the new version."""
    current = schema_version(conn)
    for number, script in enumerate(MIGRATIONS, start=1):
        if number <= current:
            continue
        with conn:
            for statement in filter(str.strip, script.split(";")):
                conn.execute(statement)
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (number,))
    return schema_version(conn)


# ---------------------------------------------------------------- api_log


def strip_params(params: dict[str, Any]) -> dict[str, Any]:
    """Drop credential-named params and redact secret-looking values."""
    clean: dict[str, Any] = {}
    for key, value in params.items():
        if any(name in key.lower().replace("-", "_") for name in CREDENTIAL_NAMES):
            continue
        text = str(value)
        clean[key] = REDACTED if any(rx.search(text) for rx in PATTERNS.values()) else value
    return clean


def log_api_call(
    conn: sqlite3.Connection,
    *,
    ts: str,
    endpoint: str,
    params: dict[str, Any],
    served_from: str,
    http_status: int | None = None,
    error_code: str | None = None,
    credits: int = 0,
    duration_ms: int | None = None,
    check_id: str | None = None,
) -> int:
    """Insert one api_log row (params stripped) and return its id (the Evidence call_id)."""
    with conn:
        cur = conn.execute(
            "INSERT INTO api_log (ts, endpoint, params, http_status, error_code, credits,"
            " served_from, duration_ms, check_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                ts,
                endpoint,
                json.dumps(strip_params(params), sort_keys=True),
                http_status,
                error_code,
                credits,
                served_from,
                duration_ms,
                check_id,
            ),
        )
    return int(cur.lastrowid or 0)


def live_credits_on(conn: sqlite3.Connection, day: date) -> int:
    """CMC credits actually spent (served_from 'live') on one UTC day; cache/fixture are free."""
    row = conn.execute(
        "SELECT COALESCE(SUM(credits), 0) FROM api_log WHERE served_from = 'live' AND ts LIKE ?",
        (f"{day.isoformat()}%",),
    ).fetchone()
    return int(row[0])


def recent_api_log(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    """Newest api_log rows first, with params decoded."""
    rows = conn.execute("SELECT * FROM api_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_log_row(row) for row in rows]


def api_log_by_ids(conn: sqlite3.Connection, ids: list[int]) -> list[dict[str, Any]]:
    """The api_log rows with these ids (e.g. one receipt's Evidence call_ids), newest first."""
    wanted = sorted(set(ids))
    if not wanted:
        return []
    marks = ",".join("?" * len(wanted))
    rows = conn.execute(
        f"SELECT * FROM api_log WHERE id IN ({marks}) ORDER BY id DESC",  # noqa: S608 (only ?s)
        wanted,
    ).fetchall()
    return [_log_row(row) for row in rows]


def _log_row(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row) | {"params": json.loads(row["params"])}


# ---------------------------------------------------------------- snapshots


def save_snapshot(
    conn: sqlite3.Connection, kind: str, subject: str, taken_at: str, payload: dict[str, Any]
) -> bool:
    """Store a snapshot; returns False if the same (kind, subject, taken_at) already exists."""
    with conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO snapshots (kind, subject, taken_at, payload)"
            " VALUES (?, ?, ?, ?)",
            (kind, subject, taken_at, json.dumps(payload, sort_keys=True)),
        )
    return cur.rowcount == 1


def nearest_snapshot(
    conn: sqlite3.Connection, kind: str, subject: str, at: datetime, max_seconds: int
) -> dict[str, Any] | None:
    """The snapshot closest to `at` within ±max_seconds, or None."""
    row = conn.execute(
        "SELECT taken_at, payload, ABS(julianday(taken_at) - julianday(?)) * 86400 AS gap"
        " FROM snapshots WHERE kind = ? AND subject = ? AND gap <= ?"
        " ORDER BY gap, taken_at LIMIT 1",
        (at.isoformat(), kind, subject, max_seconds),
    ).fetchone()
    if row is None:
        return None
    return {"taken_at": row["taken_at"], "payload": json.loads(row["payload"])}


def snapshots_on(
    conn: sqlite3.Connection, kind: str, subject: str, day: date
) -> list[dict[str, Any]]:
    """Every snapshot of (kind, subject) taken on UTC day `day`, oldest first."""
    rows = conn.execute(
        "SELECT taken_at, payload FROM snapshots WHERE kind = ? AND subject = ?"
        " AND taken_at >= ? AND taken_at < ? ORDER BY taken_at",
        (
            kind,
            subject,
            f"{day.isoformat()}T00:00:00Z",
            f"{(day + timedelta(days=1)).isoformat()}T00:00:00Z",
        ),
    ).fetchall()
    return [{"taken_at": r["taken_at"], "payload": json.loads(r["payload"])} for r in rows]


def latest_snapshot(conn: sqlite3.Connection, kind: str, subject: str) -> dict[str, Any] | None:
    """The newest snapshot of (kind, subject), whatever its date, or None."""
    row = conn.execute(
        "SELECT taken_at, payload FROM snapshots WHERE kind = ? AND subject = ?"
        " ORDER BY taken_at DESC LIMIT 1",
        (kind, subject),
    ).fetchone()
    if row is None:
        return None
    return {"taken_at": row["taken_at"], "payload": json.loads(row["payload"])}


def has_snapshot_before(conn: sqlite3.Connection, kind: str, subject: str, before: str) -> bool:
    """Whether any snapshot of (kind, subject) was taken before `before` (ISO, UTC)."""
    row = conn.execute(
        "SELECT 1 FROM snapshots WHERE kind = ? AND subject = ? AND taken_at < ? LIMIT 1",
        (kind, subject, before),
    ).fetchone()
    return row is not None


def snapshot_subject_by_symbol(conn: sqlite3.Connection, kind: str, symbol: str) -> str | None:
    """The subject (CMC id / rwa_id) of the latest snapshot whose data has this symbol.

    Lets the fallback find coin/RWA snapshots when the map endpoints are blocked too.
    """
    row = conn.execute(
        "SELECT subject FROM snapshots WHERE kind = ?"
        " AND upper(json_extract(payload, '$.data.symbol')) = upper(?)"
        " ORDER BY taken_at DESC LIMIT 1",
        (kind, symbol),
    ).fetchone()
    return None if row is None else str(row["subject"])


def snapshot_coverage(conn: sqlite3.Connection) -> dict[str, str | None]:
    """First and last snapshot times, for /api/status."""
    row = conn.execute("SELECT MIN(taken_at), MAX(taken_at) FROM snapshots").fetchone()
    return {"from": row[0], "to": row[1]}


# ---------------------------------------------------------------- receipts


def save_receipt(conn: sqlite3.Connection, receipt: Receipt) -> None:
    """Store (or replace) a receipt by id."""
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO receipts (id, created_at, written_at, source, payload)"
            " VALUES (?, ?, ?, ?, ?)",
            (
                receipt.id,
                receipt.checked_at,
                receipt.written_at.isoformat(),
                receipt.source,
                receipt.model_dump_json(),
            ),
        )


def get_receipt(conn: sqlite3.Connection, receipt_id: str) -> Receipt | None:
    """Load a receipt by id, or None."""
    row = conn.execute("SELECT payload FROM receipts WHERE id = ?", (receipt_id,)).fetchone()
    return None if row is None else Receipt.model_validate_json(row["payload"])
