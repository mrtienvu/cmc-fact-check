"""T4.4: Basic-plan rehearsal. Force every kind of CMC failure through the real app.

The app runs in MOCK_MODE on the demo fixtures; a fault-injecting fixture source makes CMC answer
the way it does when a plan, credit or rate limit blocks a call, or when CMC is down. Each check
must still answer (HTTP 200, a stored receipt, a page that renders) with "Can't check" and the
right reason, or with a verdict rebuilt from Receipts' own snapshots (CLAUDE.md §4.12). No live
calls: the faults replace fixture replies.
"""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from mcp import Client

from receipts import mcp_server as m
from receipts import snapshot as snap
from receipts.api import app as api
from receipts.cmc import client as cc
from receipts.config import Settings
from receipts.store import db

TEXT = "BTC at 97K and ETH at 3.4K."
SNAPSHOT_AT = datetime(2026, 11, 22, 14, 0, tzinfo=UTC)  # the demo fixtures' "today"
FAKE_KEY = "rehearsal0key0value"

Reply = tuple[int, dict[str, Any]]


def cmc_error(http: int, code: int, message: str) -> Reply:
    """A CMC error envelope; v3 endpoints send error_code as a string [probe]."""
    return http, {"status": {"error_code": str(code), "error_message": message, "credit_count": 0}}


# name → (reply or exception, expected cant_check reason, counts as a plan error)
FAULTS: dict[str, tuple[Reply | Exception, str, bool]] = {
    "401/1001 invalid key": (cmc_error(401, 1001, "This API Key is invalid."), "plan", True),
    "402/1009 daily credits": (cmc_error(402, 1009, "Daily credit limit hit."), "plan", True),
    "402/1010 monthly credits": (cmc_error(402, 1010, "Monthly credit limit hit."), "plan", True),
    "403/1006 not in plan": (
        cmc_error(403, 1006, "Your API Key subscription plan doesn't support this endpoint."),
        "plan",
        True,
    ),
    "429/1008 minute limit": (cmc_error(429, 1008, "Minute rate limit."), "rate_limited", False),
    "429/1011 IP limit": (cmc_error(429, 1011, "IP rate limit."), "rate_limited", False),
    "500 server error": (cmc_error(500, 500, "Internal error"), "cmc_unavailable", False),
    "network down": (httpx.ConnectError("unreachable"), "cmc_unavailable", False),
}
FALLS_BACK = [name for name, (_, reason, _) in FAULTS.items() if reason != "cmc_unavailable"]


class Faulty:
    """Wraps the demo fixtures: matching paths fail with `fault`, the rest answer normally."""

    def __init__(self, inner: Any, fault: Reply | Exception, paths: tuple[str, ...] = ("/",)):
        self.inner, self.fault, self.paths = inner, fault, paths
        self.today = inner.today  # the pipeline's "today" in MOCK_MODE

    def respond(self, path: str, params: dict[str, str]) -> Reply:
        if not path.startswith(self.paths):
            reply: Reply = self.inner.respond(path, params)
            return reply
        if isinstance(self.fault, Exception):
            raise self.fault
        return self.fault


def settings(tmp_path: Path, **kw: Any) -> Settings:
    base: dict[str, Any] = {
        "mock_mode": True,
        "cmc_fixture_set": "demo",
        "db_path": tmp_path / "r.db",
        "llm_recorded_dir": tmp_path / "rec",
        "cmc_api_key": FAKE_KEY,
    }
    return Settings(**(base | kw))


async def take_snapshot(cfg: Settings) -> None:
    """What the hourly job leaves behind: one snapshot of the demo day, before any fault."""
    conn = db.connect(cfg.db_path)
    report = await snap.take_snapshot(cc.build_client(cfg), conn, [], SNAPSHOT_AT)
    assert report.errors == []
    conn.close()


@pytest.fixture
def make_app(tmp_path: Path) -> Iterator[Any]:
    """Start the app, then make CMC fail with `fault` on `paths`."""
    opened: list[TestClient] = []

    def start(fault: Reply | Exception, paths: tuple[str, ...] = ("/",)) -> TestClient:
        client = TestClient(api.create_app(settings(tmp_path)))
        client.__enter__()
        opened.append(client)
        cmc = client.app.state.client  # type: ignore[attr-defined]
        cmc.fixtures = Faulty(cmc.fixtures, fault, paths)
        return client

    yield start
    for client in opened:
        client.__exit__(None, None, None)


def check(client: TestClient, text: str = TEXT, **kw: Any) -> dict[str, Any]:
    resp = client.post("/api/check", json={"text": text} | kw)
    assert resp.status_code == 200, resp.text  # never a crash, never a 5xx
    body: dict[str, Any] = resp.json()
    return body


@pytest.mark.parametrize("name", FAULTS)
def test_without_snapshots_every_failure_is_a_clean_cant_check(make_app: Any, name: str) -> None:
    fault, reason, is_plan = FAULTS[name]
    client = make_app(fault)
    body = check(client)
    assert [(r["verdict"], r["reason"]) for r in body["results"]] == [("cant_check", reason)] * 2
    assert "Holds up" not in body["headline"]
    # the receipt is stored and its public page renders
    assert client.get(f"/api/receipts/{body['id']}").json() == body
    page = client.get(f"/r/{body['id']}")
    assert page.status_code == 200
    assert "Can&#x27;t check" in page.text  # html.escape'd label
    assert "plan doesn&#x27;t include" in page.text or reason != "plan"
    # the status badge reports plan errors only (rate limits and outages are temporary)
    status = client.get("/api/status").json()
    assert (status["last_plan_error"] is not None) == is_plan
    # the failed calls are in the API log, with CMC's error code, and cost nothing
    if not isinstance(fault, Exception):
        rows = client.get("/api/log").json()
        assert rows
        assert all(r["error_code"] == fault[1]["status"]["error_code"] for r in rows)
        assert sum(r["credits"] for r in rows) == 0


@pytest.mark.parametrize("name", FALLS_BACK)
async def test_with_a_snapshot_plan_and_rate_limits_fall_back(
    tmp_path: Path, make_app: Any, name: str
) -> None:
    await take_snapshot(settings(tmp_path))
    client = make_app(FAULTS[name][0])
    body = check(client)
    assert [r["verdict"] for r in body["results"]] == ["correct", "correct"]
    for result in body["results"]:
        assert result["evidence"][-1]["served_from"] == "snapshot"
    assert body["headline"] == "Holds up: 2 of 2 claims check out."


@pytest.mark.parametrize("name", ["500 server error", "network down"])
async def test_an_outage_does_not_use_snapshots(tmp_path: Path, make_app: Any, name: str) -> None:
    """SPEC §5 / CLAUDE.md §4.12 fall back on plan errors only; an outage says so instead."""
    await take_snapshot(settings(tmp_path))
    body = check(make_app(FAULTS[name][0]))
    assert {r["reason"] for r in body["results"]} == {"cmc_unavailable"}


def test_only_history_blocked_degrades_one_claim(make_app: Any) -> None:
    """The usual Basic case: one endpoint is out of plan, the rest of the post still checks."""
    fault = FAULTS["403/1006 not in plan"][0]
    client = make_app(fault, ("/v3/cryptocurrency/quotes/historical",))
    text = "ETH just hit $3,250 and Fear & Greed is at 61 (Greed)."
    body = check(client, text, written_at="2026-11-01")
    by_type = {r["claim"]["type"]: r for r in body["results"]}
    assert (by_type["price"]["verdict"], by_type["price"]["reason"]) == ("cant_check", "plan")
    assert by_type["fear_greed"]["verdict"] != "cant_check"


def test_the_key_never_leaks_through_an_error_message(make_app: Any) -> None:
    fault = cmc_error(401, 1001, f"API key {FAKE_KEY} is invalid.")
    client = make_app(fault)
    body = check(client)
    for text in (
        json.dumps(body),
        client.get(f"/r/{body['id']}").text,
        json.dumps(client.get("/api/status").json()),
        json.dumps(client.get("/api/log").json()),
    ):
        assert FAKE_KEY not in text
    assert "<redacted>" in client.get("/api/status").json()["last_plan_error"]


async def test_mcp_tool_answers_with_cant_check_not_a_tool_error(tmp_path: Path) -> None:
    checker = m.Checker(settings(tmp_path))
    cmc = checker.pipeline().client
    cmc.fixtures = Faulty(cmc.fixtures, FAULTS["403/1006 not in plan"][0])
    async with Client(m.build_server(checker)) as client:
        result = await client.call_tool("check_claims", {"text": TEXT})
    assert not result.is_error
    out = json.loads(result.content[0].text)
    assert [r["verdict"] for r in out["results"]] == ["cant_check"] * 2
    assert "plan" in out["results"][0]["rule"]
    await checker.aclose()
