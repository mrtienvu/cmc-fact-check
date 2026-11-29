"""T3.1: the web UI is served at / with a strict CSP; the API routes still win."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from receipts.api import app as api
from receipts.config import Settings


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        mock_mode=True,
        cmc_fixture_set="demo",
        db_path=tmp_path / "r.db",
        llm_recorded_dir=tmp_path / "rec",
    )
    with TestClient(api.create_app(settings)) as c:
        yield c


def test_index_and_assets_are_served_with_a_csp(client: TestClient) -> None:
    index = client.get("/")
    assert index.status_code == 200
    assert '<script type="module" src="/app.js"></script>' in index.text
    csp = index.headers["content-security-policy"]
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "unsafe-eval" not in csp
    assert index.headers["x-content-type-options"] == "nosniff"
    for path, kind in [
        ("/app.js", "javascript"),
        ("/lib.js", "javascript"),
        ("/styles.css", "css"),
    ]:
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert kind in resp.headers["content-type"]


def test_api_routes_are_not_shadowed(client: TestClient) -> None:
    assert client.get("/api/status").json()["mock_mode"] is True
    assert client.get("/r/r_nope").status_code == 404
    assert "default-src 'none'" in client.get("/r/r_nope").headers["content-security-policy"]
    assert client.get("/nope.js").status_code == 404


def test_the_ui_never_parses_api_text_as_html() -> None:
    root = Path(__file__).resolve().parents[2] / "web"
    scripts = sorted(root.glob("*.js"))
    assert {p.name for p in scripts} >= {"app.js", "dom.js", "lib.js", "views.js"}
    for path in scripts:
        name, code = path.name, path.read_text("utf-8")
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            assert sink not in code, (name, sink)


def test_missing_web_dir_still_serves_the_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api, "WEB_DIR", tmp_path / "no-web")
    settings = Settings(mock_mode=True, db_path=tmp_path / "r.db", llm_recorded_dir=tmp_path)
    with TestClient(api.create_app(settings)) as c:
        assert c.get("/api/status").status_code == 200
        assert c.get("/").status_code == 404


def test_js_guard_off_note_matches_the_pipeline() -> None:
    from receipts.check.pipeline import GUARD_OFF_NOTE

    lib = (Path(__file__).resolve().parents[2] / "web" / "lib.js").read_text("utf-8")
    assert f'GUARD_OFF_NOTE = "{GUARD_OFF_NOTE}";' in lib


def test_ui_sends_a_fresh_recaptcha_token_per_check() -> None:
    """T2.14: the header the server reads, action `check`, and a new token for the 401 retry."""
    from receipts import captcha

    root = Path(__file__).resolve().parents[2] / "web"
    app_js = (root / "app.js").read_text("utf-8")
    assert captcha.HEADER in app_js.lower()
    assert f'action: "{captcha.ACTION}"' in app_js
    assert "https://www.google.com/recaptcha/api.js?render=" in app_js
    assert app_js.count("await checkRequest(") == 2  # first try and the 401 retry
    assert ".grecaptcha-badge" in (root / "styles.css").read_text("utf-8")  # hidden; note shown


def test_ui_does_not_send_a_check_without_a_recaptcha_token() -> None:
    """T2.14c: a blocked reCAPTCHA script gives a message that says what to do, not a 403."""
    app_js = (Path(__file__).resolve().parents[2] / "web" / "app.js").read_text("utf-8")
    assert "RECAPTCHA_BLOCKED" in app_js
    assert "Allow google.com/recaptcha" in app_js
    assert app_js.count("clearTimeout(") >= 1  # one timer per wait, cleared
