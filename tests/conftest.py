"""Test-wide safety net: no test may reach a real API (CLAUDE.md §4.4).

Environment variables override `.env`, so a client built from Settings() or with
mock_mode=False points at a dead local address with no key: any accidental live call fails
fast instead of spending credits.
"""

import pytest

DEAD = "http://127.0.0.1:9"


@pytest.fixture(autouse=True)
def _no_live_apis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CMC_BASE_URL", DEAD)
    monkeypatch.setenv("CMC_API_KEY", "")
    monkeypatch.setenv("LLM_BASE_URL", DEAD)
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("TOLERANCE_OVERRIDES", "{}")  # .env must not change verdicts in tests


def test_guard_points_live_settings_at_a_dead_address() -> None:
    from receipts.config import Settings

    live = Settings(mock_mode=False)
    assert live.cmc_base_url == DEAD
    assert live.cmc_api_key is None or live.cmc_api_key.get_secret_value() == ""
