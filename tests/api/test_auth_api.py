"""T2.13: who may call /api/check and /mcp when REQUIRE_API_KEY=true (keys or the UI session)."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from receipts import auth
from receipts.api import app as api
from receipts.config import Settings

BASE = "https://receipts.example.org"
KEY = auth.new_key()
OTHER_KEY = auth.new_key()  # never listed in API_KEYS (a revoked or made-up key)
TEXT = {"text": "BTC at 97K."}
SAME_ORIGIN = {"Origin": BASE, "Sec-Fetch-Site": "same-origin"}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def make(tmp_path: Path, **kw: Any) -> TestClient:
    base: dict[str, Any] = {
        "mock_mode": True,
        "cmc_fixture_set": "demo",
        "db_path": tmp_path / "r.db",
        "llm_recorded_dir": tmp_path / "rec",
        "base_url": BASE,
        "require_api_key": True,
        "api_keys": f"judges:{auth.hash_key(KEY)}",
        "session_secret": "x" * 32,
    }
    return TestClient(api.create_app(Settings(**(base | kw))), base_url=BASE)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with make(tmp_path) as c:
        yield c


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def rpc(c: TestClient, method: str, params: dict[str, Any], **headers: str) -> Any:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return c.post("/mcp", json=body, headers=MCP_HEADERS | headers)


def test_check_without_key_or_session_is_401(client: TestClient) -> None:
    resp = client.post("/api/check", json=TEXT)
    assert resp.status_code == 401
    assert "API key" in resp.json()["detail"]
    assert resp.headers["www-authenticate"] == "Bearer"


def test_check_with_a_valid_key(client: TestClient) -> None:
    assert client.post("/api/check", json=TEXT, headers=bearer(KEY)).status_code == 200
    assert client.post("/api/check", json=TEXT, headers={"X-API-Key": KEY}).status_code == 200


def test_check_with_an_unknown_key_is_401(client: TestClient) -> None:
    assert client.post("/api/check", json=TEXT, headers=bearer(OTHER_KEY)).status_code == 401


def test_ui_session_from_the_same_origin(client: TestClient) -> None:
    resp = client.get("/api/session")
    assert resp.status_code == 204
    cookie = resp.headers["set-cookie"]
    assert cookie.startswith(f"{auth.SESSION_COOKIE}=")
    for flag in ("HttpOnly", "Secure", "SameSite=strict", "Max-Age=7200", "Path=/"):
        assert flag.lower() in cookie.lower()
    assert client.post("/api/check", json=TEXT, headers=SAME_ORIGIN).status_code == 200


def test_ui_session_from_another_site_is_401(client: TestClient) -> None:
    client.get("/api/session")
    cross = {"Origin": "https://evil.example.com", "Sec-Fetch-Site": "cross-site"}
    assert client.post("/api/check", json=TEXT, headers=cross).status_code == 401
    assert client.post("/api/check", json=TEXT).status_code == 401  # no Origin at all


def test_same_origin_without_a_session_is_401(client: TestClient) -> None:
    assert client.post("/api/check", json=TEXT, headers=SAME_ORIGIN).status_code == 401
    client.cookies.set(auth.SESSION_COOKIE, "1000.forged")
    assert client.post("/api/check", json=TEXT, headers=SAME_ORIGIN).status_code == 401


def test_session_cookie_is_not_secure_on_http(tmp_path: Path) -> None:
    with make(tmp_path, base_url="http://localhost:8000") as c:
        cookie = c.get("/api/session").headers["set-cookie"]
        assert "secure" not in cookie.lower()


def test_read_only_routes_stay_open(client: TestClient) -> None:
    for path in ("/api/status", "/api/samples", "/api/rules", "/api/log"):
        assert client.get(path).status_code == 200, path


def test_a_key_has_its_own_rate_limit(tmp_path: Path) -> None:
    with make(tmp_path, api_rate_limit_per_min=1) as c:
        c.get("/api/session")
        assert c.post("/api/check", json=TEXT, headers=SAME_ORIGIN).status_code == 200
        assert c.post("/api/check", json=TEXT, headers=SAME_ORIGIN).status_code == 429
        # same IP, but the key spends from its own bucket
        assert c.post("/api/check", json=TEXT, headers=bearer(KEY)).status_code == 200
        assert c.post("/api/check", json=TEXT, headers=bearer(KEY)).status_code == 429


def test_without_require_api_key_anyone_may_check(tmp_path: Path) -> None:
    with make(tmp_path, require_api_key=False) as c:
        assert c.post("/api/check", json=TEXT).status_code == 200
        assert rpc(c, "tools/list", {}).status_code == 200


def test_mcp_needs_a_key(client: TestClient) -> None:
    resp = rpc(client, "tools/list", {})
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"
    assert "API key" in resp.json()["detail"]
    assert rpc(client, "tools/list", {}, **bearer(OTHER_KEY)).status_code == 401
    client.get("/api/session")  # the UI session doesn't open /mcp
    assert rpc(client, "tools/list", {}, **SAME_ORIGIN).status_code == 401


def test_mcp_with_a_key_lists_and_calls(client: TestClient) -> None:
    assert rpc(client, "tools/list", {}, **bearer(KEY)).status_code == 200
    args = {"name": "check_claims", "arguments": {"text": "BTC at 97K and ETH at 3.4K."}}
    result = rpc(client, "tools/call", args, **bearer(KEY)).json()["result"]
    assert not result.get("isError"), result


def test_mcp_key_shares_the_key_budget_with_rest(tmp_path: Path) -> None:
    with make(tmp_path, api_rate_limit_per_min=1) as c:
        args = {"name": "check_claims", "arguments": TEXT}
        first = rpc(c, "tools/call", args, **bearer(KEY)).json()["result"]
        assert not first.get("isError")
        assert c.post("/api/check", json=TEXT, headers=bearer(KEY)).status_code == 429
        # the UI session (per IP) is a different bucket
        c.get("/api/session")
        assert c.post("/api/check", json=TEXT, headers=SAME_ORIGIN).status_code == 200
