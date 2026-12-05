"""Application settings, loaded from the environment and `.env` (see `.env.example`)."""

import re
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The web UI aborts a check after this many seconds (CHECK_TIMEOUT_MS in web/lib.js; a test keeps
# the two equal). The server must answer first, with time left for the network.
UI_TIMEOUT_S = 60
UI_NETWORK_MARGIN_S = 3
# host or [IPv6] with an optional :port or :* (an MCP_ALLOWED_HOSTS entry)
_HOST_PORT = re.compile(r"(\[[0-9A-Fa-f:]+\]|[A-Za-z0-9.-]+)(:([0-9]{1,5}|\*))?")


class Settings(BaseSettings):
    """All runtime settings. Secrets are `SecretStr` so they never show up in reprs or logs."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Mode
    mock_mode: bool = True
    demo_toggles: bool = False

    # CoinMarketCap
    cmc_api_key: SecretStr | None = None
    cmc_base_url: str = "https://pro-api.coinmarketcap.com"
    cmc_plan: str = "basic"
    cmc_fixture_set: str = "demo"  # MOCK_MODE data: fixtures/<set>/ (demo | real-YYYY-MM-DD)

    # LLM (extraction only, OpenAI-compatible)
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: SecretStr | None = None
    llm_model: str = "gpt-4o-mini"
    llm_recorded_dir: Path = Path("eval/recorded")  # MOCK_MODE replays <dir>/<model>/
    llm_timeout_s: float = Field(default=20.0, gt=0)  # per request, each provider
    llm_max_retries: int = Field(default=1, ge=0)  # SDK retries on 429/5xx/network, with backoff
    # T2.15: a second OpenAI-compatible provider, tried when the first fails (error or invalid
    # JSON twice), before the rules. On when key and model are set; blank URL = LLM_BASE_URL.
    llm_fallback_base_url: str = ""
    llm_fallback_api_key: SecretStr | None = None
    llm_fallback_model: str = ""

    # Telegram
    telegram_bot_token: SecretStr | None = None

    # Web / storage
    base_url: str = "http://localhost:8000"
    db_path: Path = Path("data/receipts.db")

    # Snapshots
    tracked_symbols: str = ""  # comma-separated; empty = top 50 by market cap + RWA demo assets
    snapshot_interval_min: int = Field(default=60, ge=1)

    # Verdict tolerances: JSON overrides of check/tolerances.DEFAULTS
    # e.g. TOLERANCE_OVERRIDES={"price":{"correct":0.4}}
    tolerance_overrides: dict[str, dict[str, float]] = {}

    # Limits
    max_text_chars: int = Field(default=4000, ge=1)
    api_rate_limit_per_min: int = Field(default=20, ge=1)
    # A check must answer before the web UI's 60 s timeout (UI_TIMEOUT_S). The LLM chain gets
    # LLM_BUDGET_S: the primary half of it when a fallback LLM is set, the fallback the rest; when
    # it runs out, the rule extractor answers. The CMC stage runs until shortly before
    # CHECK_TIMEOUT_S; claims not fetched by then are "can't check" (cmc_unavailable).
    # CHECK_TIMEOUT_S is the hard cap for the whole pipeline (REST 504). The validator below keeps
    # LLM_BUDGET_S < CHECK_TIMEOUT_S and CHECK_TIMEOUT_S + RECAPTCHA_TIMEOUT_S <= 57.
    llm_budget_s: float = Field(default=35.0, gt=0)
    check_timeout_s: float = Field(default=50.0, gt=0)
    # live CMC credits per UTC day (checks + snapshot job); new checks stop when reached.
    # Basic = 15,000/month ≈ 500/day, so 450 leaves a margin. 0 = no cap.
    daily_credit_budget: int = Field(default=450, ge=0)
    bot_rate_limit_per_min: int = Field(default=10, ge=1)

    # Access (T2.13): with REQUIRE_API_KEY=true, POST /api/check and /mcp need an API key
    # (Authorization: Bearer <key>) or, for /api/check only, the web UI's session cookie.
    require_api_key: bool = False
    api_keys: SecretStr | None = None  # label:sha256hex,...  (`make api-key LABEL=x`)
    session_secret: SecretStr | None = None  # HMAC key for UI sessions; empty = random per start
    session_ttl_min: int = Field(default=120, ge=1)
    # Extra Host values /mcp accepts besides localhost and BASE_URL's host (DNS-rebinding
    # protection), for an MCP client in another Docker container on this machine, e.g.
    # "172.24.65.98:*,host.docker.internal:*". Leave empty on the public host. "*" is refused.
    mcp_allowed_hosts: str = ""

    # reCAPTCHA v3 (T2.14): on when both keys are set; /api/check without an API key then needs
    # a token in X-Recaptcha-Token. Keys: google.com/recaptcha/admin (type v3).
    recaptcha_site_key: str = ""  # public: sent to the browser via /api/status
    recaptcha_secret_key: SecretStr | None = None
    recaptcha_min_score: float = Field(default=0.5, ge=0, le=1)
    recaptcha_timeout_s: float = Field(default=5.0, gt=0)

    @model_validator(mode="after")
    def _timeouts_fit_under_the_ui_abort(self) -> "Settings":
        if self.llm_budget_s >= self.check_timeout_s:
            raise ValueError(
                f"LLM_BUDGET_S ({self.llm_budget_s:g}) must be below CHECK_TIMEOUT_S "
                f"({self.check_timeout_s:g}), or a slow LLM ends the check instead of the rules "
                "answering; leave a few seconds for CoinMarketCap."
            )
        limit = UI_TIMEOUT_S - UI_NETWORK_MARGIN_S
        if self.check_timeout_s + self.recaptcha_timeout_s > limit:
            raise ValueError(
                f"CHECK_TIMEOUT_S + RECAPTCHA_TIMEOUT_S ({self.check_timeout_s:g} + "
                f"{self.recaptcha_timeout_s:g}) must be at most {limit} seconds, so the server "
                f"answers before the web UI gives up at {UI_TIMEOUT_S} seconds."
            )
        return self

    @model_validator(mode="after")
    def _mcp_allowed_hosts_are_host_names(self) -> "Settings":
        for host in self.mcp_allowed_host_list():
            if not _HOST_PORT.fullmatch(host):
                raise ValueError(
                    f"MCP_ALLOWED_HOSTS entry {host!r} must be a host name or IP with an optional "
                    "port or :*, such as 172.24.65.98:* (no scheme, no path, no bare *)."
                )
        return self

    def mcp_allowed_host_list(self) -> tuple[str, ...]:
        """Return `mcp_allowed_hosts` as a tuple with blanks removed."""
        return tuple(h.strip() for h in self.mcp_allowed_hosts.split(",") if h.strip())

    @property
    def recaptcha_enabled(self) -> bool:
        """True when both reCAPTCHA keys are set."""
        secret = self.recaptcha_secret_key.get_secret_value() if self.recaptcha_secret_key else ""
        return bool(self.recaptcha_site_key.strip() and secret.strip())

    def tracked_symbol_list(self) -> list[str]:
        """Return `tracked_symbols` as an upper-cased list with blanks removed."""
        return [s.strip().upper() for s in self.tracked_symbols.split(",") if s.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings (cached)."""
    return Settings()
