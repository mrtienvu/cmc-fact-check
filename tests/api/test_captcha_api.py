"""T2.14: /api/check without an API key needs a reCAPTCHA v3 token when reCAPTCHA is configured."""

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from receipts import auth, captcha
from receipts.api import app as api
from receipts.config import Settings

BASE = "https://receipts.example.org"
KEY = auth.new_key()
TEXT = {"text": "BTC at 97K."}
TOKEN = {"X-Recaptcha-Token": "tok"}
SITE_KEY = "site-key-public"
GOOD = {"success": True, "action": "check", "hostname": "receipts.example.org", "score": 0.9}


def make(tmp_path: Path, **kw: Any) -> TestClient:
    base: dict[str, Any] = {
        "mock_mode": True,
        "cmc_fixture_set": "demo",
        "db_path": tmp_path / "r.db",
        "llm_recorded_dir": tmp_path / "rec",
        "base_url": BASE,
        "api_keys": f"judges:{auth.hash_key(KEY)}",
        "recaptcha_site_key": SITE_KEY,
        "recaptcha_secret_key": "recaptcha-secret-for-tests",
    }
    return TestClient(api.create_app(Settings(**(base | kw))), base_url=BASE)


@pytest.fixture
def google() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as mock:
        mock.route(host="testserver").pass_through()
        yield mock


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with make(tmp_path) as c:
        yield c


def test_no_token_is_403(client: TestClient, google: respx.MockRouter) -> None:
    route = google.post(captcha.VERIFY_URL)
    resp = client.post("/api/check", json=TEXT)
    assert resp.status_code == 403
    assert resp.json()["detail"] == api.NEED_HUMAN
    assert not route.called


def test_good_token_checks(client: TestClient, google: respx.MockRouter) -> None:
    route = google.post(captcha.VERIFY_URL).respond(json=GOOD)
    assert client.post("/api/check", json=TEXT, headers=TOKEN).status_code == 200
    assert route.call_count == 1
    assert "remoteip=testclient" in route.calls.last.request.content.decode()


def test_low_score_is_403(client: TestClient, google: respx.MockRouter) -> None:
    google.post(captcha.VERIFY_URL).respond(json=GOOD | {"score": 0.1})
    assert client.post("/api/check", json=TEXT, headers=TOKEN).status_code == 403


def test_wrong_host_is_403(client: TestClient, google: respx.MockRouter) -> None:
    google.post(captcha.VERIFY_URL).respond(json=GOOD | {"hostname": "evil.example.com"})
    assert client.post("/api/check", json=TEXT, headers=TOKEN).status_code == 403


def test_google_outage_fails_open(client: TestClient, google: respx.MockRouter) -> None:
    google.post(captcha.VERIFY_URL).mock(side_effect=httpx.ConnectError("down"))
    assert client.post("/api/check", json=TEXT, headers=TOKEN).status_code == 200


def test_api_key_callers_skip_the_captcha(client: TestClient, google: respx.MockRouter) -> None:
    route = google.post(captcha.VERIFY_URL)
    headers = {"Authorization": f"Bearer {KEY}"}
    assert client.post("/api/check", json=TEXT, headers=headers).status_code == 200
    assert not route.called


def test_rate_limit_comes_before_google(tmp_path: Path, google: respx.MockRouter) -> None:
    route = google.post(captcha.VERIFY_URL).respond(json=GOOD)
    with make(tmp_path, api_rate_limit_per_min=1) as c:
        assert c.post("/api/check", json=TEXT, headers=TOKEN).status_code == 200
        assert c.post("/api/check", json=TEXT, headers=TOKEN).status_code == 429
    assert route.call_count == 1


def test_works_with_the_ui_session(tmp_path: Path, google: respx.MockRouter) -> None:
    google.post(captcha.VERIFY_URL).respond(json=GOOD)
    with make(tmp_path, require_api_key=True, session_secret="x" * 32) as c:
        c.get("/api/session")
        same = {"Origin": BASE, "Sec-Fetch-Site": "same-origin"}
        assert c.post("/api/check", json=TEXT, headers=same).status_code == 403
        assert c.post("/api/check", json=TEXT, headers=same | TOKEN).status_code == 200


def test_status_and_csp_when_enabled(client: TestClient) -> None:
    assert client.get("/api/status").json()["recaptcha_site_key"] == SITE_KEY
    csp = client.get("/").headers["content-security-policy"]
    assert "script-src 'self' https://www.google.com/recaptcha/" in csp
    assert "https://www.gstatic.com/recaptcha/" in csp
    assert "frame-src https://www.google.com/recaptcha/" in csp
    # reCAPTCHA's script fetches www.google.com/recaptcha/api2/clr (seen live, 2026-11-30)
    assert "connect-src 'self' https://www.google.com/recaptcha/;" in csp


def test_disabled_without_both_keys(tmp_path: Path) -> None:
    with make(tmp_path, recaptcha_secret_key=None) as c:
        assert c.post("/api/check", json=TEXT).status_code == 200
        assert c.get("/api/status").json()["recaptcha_site_key"] is None
        csp = c.get("/").headers["content-security-policy"]
        assert "google" not in csp
        assert "frame-src" not in csp
        assert "connect-src 'self';" in csp


def test_a_refusal_is_logged_without_token_or_secret(
    client: TestClient, google: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="receipts.api")
    bad = {"success": False, "error-codes": ["invalid-input-secret"]}
    google.post(captcha.VERIFY_URL).respond(json=bad)
    assert client.post("/api/check", json=TEXT, headers=TOKEN).status_code == 403
    assert "reCAPTCHA refused a check: invalid" in caplog.text
    assert "invalid-input-secret" in caplog.text
    assert "recaptcha-secret-for-tests" not in caplog.text
    assert "'tok'" not in caplog.text


def test_a_missing_token_does_not_use_a_rate_limit_slot(
    tmp_path: Path, google: respx.MockRouter
) -> None:
    google.post(captcha.VERIFY_URL).respond(json=GOOD)
    with make(tmp_path, api_rate_limit_per_min=1) as c:
        assert c.post("/api/check", json=TEXT).status_code == 403
        assert c.post("/api/check", json=TEXT).status_code == 403
        assert c.post("/api/check", json=TEXT, headers=TOKEN).status_code == 200
