"""Test-wide safety net: no test may reach a real API (CLAUDE.md §4.4).

Environment variables override `.env`, so a client built from Settings() or with
mock_mode=False points at a dead local address with no key: any accidental live call fails
fast instead of spending credits.
"""

from pathlib import Path

import pytest

DEAD = "http://127.0.0.1:9"


@pytest.fixture(autouse=True)
def _no_live_apis(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CMC_BASE_URL", DEAD)
    monkeypatch.setenv("CMC_API_KEY", "")
    monkeypatch.setenv("LLM_BASE_URL", DEAD)
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("LLM_FALLBACK_API_KEY", "")  # T2.15: no live fallback LLM either
    monkeypatch.setenv("LLM_FALLBACK_BASE_URL", DEAD)
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("REQUIRE_API_KEY", "false")  # access rules are opted into per test
    monkeypatch.setenv("API_KEYS", "")
    monkeypatch.setenv("SESSION_SECRET", "")
    monkeypatch.setenv("RECAPTCHA_SITE_KEY", "")  # reCAPTCHA is opted into per test (T2.14)
    monkeypatch.setenv("RECAPTCHA_SECRET_KEY", "")
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "")  # extra /mcp hosts are opted into per test
    monkeypatch.setenv("TOLERANCE_OVERRIDES", "{}")  # .env must not change verdicts in tests
    # recorded LLM outputs (eval/recorded/, written by make eval-live) are for `make eval`
    # only; unit and golden tests stay on the rule extractor unless a test opts in
    monkeypatch.setenv("LLM_RECORDED_DIR", str(tmp_path / "no-recordings"))


def test_guard_points_live_settings_at_a_dead_address() -> None:
    from receipts.config import Settings

    live = Settings(mock_mode=False)
    assert live.cmc_base_url == DEAD
    assert live.cmc_api_key is None or live.cmc_api_key.get_secret_value() == ""
