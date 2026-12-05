"""Tests for receipts.config."""

from pathlib import Path

import pytest

from receipts.config import Settings, get_settings

ENV_VARS = (
    "MOCK_MODE",
    "CMC_API_KEY",
    "LLM_API_KEY",
    "TELEGRAM_BOT_TOKEN",
    "TRACKED_SYMBOLS",
    "DB_PATH",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Isolate tests from the developer's real .env and environment."""
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)


def test_defaults_are_safe_without_keys() -> None:
    s = Settings()
    assert s.mock_mode is True
    assert s.cmc_api_key is None
    assert s.llm_api_key is None
    assert s.telegram_bot_token is None
    assert s.db_path == Path("data/receipts.db")


def test_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOCK_MODE", "false")
    monkeypatch.setenv("DB_PATH", "other/x.db")
    s = Settings()
    assert s.mock_mode is False
    assert s.db_path == Path("other/x.db")


def test_secrets_are_masked_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = "fake-key-value-for-test"
    monkeypatch.setenv("CMC_API_KEY", fake)
    s = Settings()
    assert s.cmc_api_key is not None
    assert s.cmc_api_key.get_secret_value() == fake
    assert fake not in repr(s)
    assert fake not in str(s.model_dump())


def test_reads_dotenv_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("MOCK_MODE=false\n", encoding="utf-8")
    assert Settings().mock_mode is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("", []), ("btc, eth ,,sol", ["BTC", "ETH", "SOL"]), (" xaut ", ["XAUT"])],
)
def test_tracked_symbol_list(
    monkeypatch: pytest.MonkeyPatch, raw: str, expected: list[str]
) -> None:
    monkeypatch.setenv("TRACKED_SYMBOLS", raw)
    assert Settings().tracked_symbol_list() == expected


@pytest.mark.parametrize(
    ("site", "secret", "enabled"),
    [("s", "x", True), ("", "x", False), ("s", "", False), ("s", None, False), (" ", " ", False)],
)
def test_recaptcha_enabled_needs_both_keys(site: str, secret: str | None, enabled: bool) -> None:
    cfg = Settings(recaptcha_site_key=site, recaptcha_secret_key=secret)
    assert cfg.recaptcha_enabled is enabled


def test_get_settings_is_cached() -> None:
    get_settings.cache_clear()
    assert get_settings() is get_settings()
    get_settings.cache_clear()


def test_timeout_defaults_fit_under_the_ui_abort() -> None:
    from receipts.config import UI_TIMEOUT_S

    s = Settings()
    assert s.llm_budget_s < s.check_timeout_s
    assert s.check_timeout_s + s.recaptcha_timeout_s <= UI_TIMEOUT_S - 3


@pytest.mark.parametrize(
    ("kw", "names"),
    [
        ({"llm_budget_s": 50, "check_timeout_s": 50}, "LLM_BUDGET_S"),
        ({"llm_budget_s": 55, "check_timeout_s": 50}, "CHECK_TIMEOUT_S"),
        ({"check_timeout_s": 55, "recaptcha_timeout_s": 5}, "RECAPTCHA_TIMEOUT_S"),
    ],
)
def test_inconsistent_timeouts_are_rejected(kw: dict[str, float], names: str) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match=names):
        Settings(**kw)  # type: ignore[arg-type]


def test_ui_timeout_matches_the_web_constant() -> None:
    import re

    from receipts.config import UI_TIMEOUT_S

    lib = (Path(__file__).resolve().parents[1] / "web" / "lib.js").read_text("utf-8")
    found = re.search(r"CHECK_TIMEOUT_MS\s*=\s*(\d+)", lib)
    assert found is not None
    assert int(found.group(1)) == UI_TIMEOUT_S * 1000


@pytest.mark.parametrize(
    ("raw", "hosts"),
    [
        ("", ()),
        ("172.24.65.98:*", ("172.24.65.98:*",)),
        (" host.docker.internal:8000 , 10.0.0.5:* ,", ("host.docker.internal:8000", "10.0.0.5:*")),
    ],
)
def test_mcp_allowed_host_list(raw: str, hosts: tuple[str, ...]) -> None:
    assert Settings(mcp_allowed_hosts=raw).mcp_allowed_host_list() == hosts


@pytest.mark.parametrize(
    "raw", ["*", "*:*", "http://172.24.65.98:8000", "172.24.65.98:8000/mcp", "a b"]
)
def test_bad_mcp_allowed_hosts_are_rejected(raw: str) -> None:
    with pytest.raises(ValueError, match="MCP_ALLOWED_HOSTS"):
        Settings(mcp_allowed_hosts=raw)
