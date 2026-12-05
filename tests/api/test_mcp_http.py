"""T2.6b: the MCP tool over streamable HTTP at /mcp on the web app (raw JSON-RPC)."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from receipts import mcp_server as m
from receipts.api import app as api
from receipts.config import Settings

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        mock_mode=True,
        cmc_fixture_set="demo",
        db_path=tmp_path / "r.db",
        llm_recorded_dir=tmp_path / "rec",
        base_url="https://receipts.example.org",
    )
    with TestClient(api.create_app(settings), base_url="http://localhost") as c:
        yield c


def rpc(client: TestClient, method: str, params: dict[str, Any], **headers: str) -> Any:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return client.post("/mcp", json=body, headers=HEADERS | headers)


def call(client: TestClient, args: dict[str, Any]) -> dict[str, Any]:
    resp = rpc(client, "tools/call", {"name": "check_claims", "arguments": args})
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    assert not result.get("isError"), result
    data: dict[str, Any] = json.loads(result["content"][0]["text"])
    return data


def test_tools_list_and_call_share_the_web_pipeline(client: TestClient) -> None:
    tools = rpc(client, "tools/list", {}).json()["result"]["tools"]
    assert [t["name"] for t in tools] == ["check_claims"]
    out = call(client, {"text": "BTC at 97K and ETH at 3.4K."})
    assert out["headline"] == "Holds up: 2 of 2 claims check out."
    assert out["url"] == f"https://receipts.example.org/r/{out['receipt_id']}"
    stored = client.get(f"/api/receipts/{out['receipt_id']}")  # the same DB as the web API
    assert stored.status_code == 200
    assert stored.json()["source"] == "mcp"


def test_public_host_is_allowed_and_others_are_refused(client: TestClient) -> None:
    ok = rpc(client, "tools/list", {}, host="receipts.example.org")
    assert ok.status_code == 200
    bad = rpc(client, "tools/list", {}, host="evil.example.com")
    assert bad.status_code == 421


def test_extra_hosts_are_refused_by_default(client: TestClient) -> None:
    assert rpc(client, "tools/list", {}, host="172.24.65.98:8000").status_code == 421


def test_mcp_allowed_hosts_admit_a_docker_client(tmp_path: Path) -> None:
    settings = Settings(
        mock_mode=True,
        cmc_fixture_set="demo",
        db_path=tmp_path / "r.db",
        llm_recorded_dir=tmp_path / "rec",
        mcp_allowed_hosts="172.24.65.98:*,host.docker.internal:8000",
    )
    with TestClient(api.create_app(settings), base_url="http://localhost") as c:
        for host in ("172.24.65.98:8000", "host.docker.internal:8000"):
            assert rpc(c, "tools/list", {}, host=host).status_code == 200, host
        assert rpc(c, "tools/list", {}, host="host.docker.internal:9000").status_code == 421
        assert rpc(c, "tools/list", {}, host="evil.example.com").status_code == 421


def test_security_adds_extra_hosts_and_their_origins() -> None:
    sec = m.http_security("https://receipts.example.org", ("172.24.65.98:*",))
    assert "172.24.65.98:*" in sec.allowed_hosts
    assert "receipts.example.org" in sec.allowed_hosts
    assert {"http://172.24.65.98:*", "https://172.24.65.98:*"} <= set(sec.allowed_origins)


@pytest.mark.parametrize(
    ("base_url", "host"),
    [
        ("https://receipts.example.org", "receipts.example.org"),
        ("http://localhost:8000", "localhost:8000"),
        ("https://r.example.org:8443/", "r.example.org:8443"),
    ],
)
def test_security_allows_the_base_url_host(base_url: str, host: str) -> None:
    sec = m.http_security(base_url)
    assert sec.enable_dns_rebinding_protection
    assert host in sec.allowed_hosts
    assert "127.0.0.1:*" in sec.allowed_hosts
    assert base_url.rstrip("/") in sec.allowed_origins


def test_check_claims_is_rate_limited_per_ip(tmp_path: Path) -> None:
    settings = Settings(
        mock_mode=True,
        cmc_fixture_set="demo",
        db_path=tmp_path / "r.db",
        llm_recorded_dir=tmp_path / "rec",
        api_rate_limit_per_min=2,
    )
    with TestClient(api.create_app(settings), base_url="http://localhost") as c:
        for _ in range(3):  # list calls don't spend credits, so they don't count
            assert rpc(c, "tools/list", {}).status_code == 200
        args = {"name": "check_claims", "arguments": {"text": "BTC at 97K."}}
        results = [rpc(c, "tools/call", args).json()["result"] for _ in range(3)]
        assert [bool(r.get("isError")) for r in results] == [False, False, True]
        assert "Too many checks" in results[2]["content"][0]["text"]
        # the web API shares the same per-IP budget
        assert c.post("/api/check", json={"text": "BTC at 97K."}).status_code == 429
