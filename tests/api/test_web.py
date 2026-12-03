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
    assert app_js.count("await checkRequest(") == 1  # inside send(): a new token per attempt
    assert app_js.count("await send()") == 2  # first try and the 401 retry
    assert ".grecaptcha-badge" in (root / "styles.css").read_text("utf-8")  # hidden; note shown


def test_ui_does_not_send_a_check_without_a_recaptcha_token() -> None:
    """T2.14c: a blocked reCAPTCHA script gives a message that says what to do, not a 403."""
    app_js = (Path(__file__).resolve().parents[2] / "web" / "app.js").read_text("utf-8")
    assert "RECAPTCHA_BLOCKED" in app_js
    assert "Allow google.com/recaptcha" in app_js
    assert app_js.count("clearTimeout(") >= 1  # one timer per wait, cleared


# ------------------------------------------------------------------ T3.10 fonts + favicon

WEB = Path(__file__).resolve().parents[2] / "web"
FONTS = {
    "Inter": "inter.woff2",
    "Space Grotesk": "space-grotesk.woff2",
    "JetBrains Mono": "jetbrains-mono.woff2",
}


def test_brand_fonts_are_self_hosted_with_their_licences() -> None:
    css = (WEB / "styles.css").read_text("utf-8")
    for family, file in FONTS.items():
        assert (WEB / "fonts" / file).stat().st_size > 5000, file
        assert f"font-family:'{family}'" in css, family
        assert f"url('/fonts/{file}') format('woff2')" in css, file
    assert css.count("font-display:swap") == len(FONTS)
    licences = sorted(p.name for p in (WEB / "fonts").glob("*.txt"))
    assert len(licences) == len(FONTS)
    for name in licences:
        assert "SIL Open Font License" in (WEB / "fonts" / name).read_text("utf-8")


def test_no_external_font_or_asset_hosts_in_the_ui() -> None:
    for path in [*WEB.glob("*.html"), *WEB.glob("*.css")]:
        text = path.read_text("utf-8")
        for host in ("fonts.googleapis.com", "fonts.gstatic.com", "cdn.jsdelivr.net"):
            assert host not in text, (path.name, host)


def test_fonts_and_favicon_are_served(client: TestClient) -> None:
    for file in FONTS.values():
        resp = client.get(f"/fonts/{file}")
        assert resp.status_code == 200, file
        assert resp.headers["content-type"] == "font/woff2", file
    icon = client.get("/favicon.svg")
    assert icon.status_code == 200
    assert icon.headers["content-type"].startswith("image/svg+xml")
    assert '<link rel="icon" href="/favicon.svg" type="image/svg+xml">' in client.get("/").text


# ------------------------------------------------------------------ T3.11 check-flow feedback


def test_ui_text_limit_matches_the_server_setting() -> None:
    lib = (WEB / "lib.js").read_text("utf-8")
    default = Settings.model_fields["max_text_chars"].default
    assert f"export const MAX_TEXT_CHARS = {default};" in lib


def test_ui_never_cuts_a_paste_and_stops_a_hung_check() -> None:
    app_js = (WEB / "app.js").read_text("utf-8")
    assert "maxlength" not in app_js  # an over-long paste is shown and refused, not truncated
    assert "new AbortController()" in app_js
    assert "CHECK_TIMEOUT_MS" in app_js
    assert "signal" in (WEB / "dom.js").read_text("utf-8")


# ------------------------------------------------------------------ T3.13 mobile header + focus


def test_keyboard_focus_is_visible_everywhere() -> None:
    css = (WEB / "styles.css").read_text("utf-8")
    assert ":focus-visible{outline:" in css  # tabs, samples, buttons, summaries, inputs
    # the highlight buttons use `all:unset`, which beats a bare :focus-visible rule
    assert "mark.c button:focus-visible{outline:" in css


def test_phone_header_is_compact_and_not_sticky() -> None:
    css = (WEB / "styles.css").read_text("utf-8")
    phone = css[css.index("/* T3.13 phone header") :]
    assert "header.top{position:static}" in phone
    assert ".brand small{display:none}" in phone
    assert "nav.tabs{" in phone
    assert "overflow-x:auto" in phone
    assert ".side{" in css[css.index("/* T3.13 sidebar") :]


def test_main_keeps_its_space_under_the_header() -> None:
    """`.wrap{padding:0 24px}` outranks `main{…}`; the top padding must use `main.wrap`."""
    css = (WEB / "styles.css").read_text("utf-8")
    assert "main.wrap{padding-top:28px;padding-bottom:64px}" in css
    assert "\nmain{padding" not in css


TELEGRAM_BOT_URL = "https://t.me/FactorChecker_bot"


def test_header_links_to_the_telegram_bot() -> None:
    """T3.16: a Telegram icon in the header opens the bot; works without JS."""
    html = (WEB / "index.html").read_text("utf-8")
    header = html[html.index('<header class="top">') : html.index("</header>")]
    link = header[header.index('<a class="tg"') :]
    link = link[: link.index("</a>")]
    assert f'href="{TELEGRAM_BOT_URL}"' in link
    assert 'target="_blank"' in link
    assert 'rel="noopener noreferrer"' in link
    assert "aria-label=" in link
    assert "<svg" in link  # inline icon, no external asset


def test_connect_tab_has_the_telegram_card() -> None:
    lib = (WEB / "lib.js").read_text("utf-8")
    assert f'export const TELEGRAM_BOT_URL = "{TELEGRAM_BOT_URL}";' in lib
    views = (WEB / "views.js").read_text("utf-8")
    start, end = views.index("function telegramCard"), views.index("export function renderConnect")
    card = views[start:end]
    assert "href: TELEGRAM_BOT_URL" in card
    assert "Telegram bot" in card
    assert 'rel: "noopener noreferrer"' in card
    connect = views[views.index("export function renderConnect") :]
    assert "telegramCard()" in connect


def test_phone_header_keeps_the_telegram_icon_only() -> None:
    css = (WEB / "styles.css").read_text("utf-8")
    assert ".tg{" in css
    phone = css[css.index("/* T3.13 phone header") :]
    assert ".tg span{display:none}" in phone
