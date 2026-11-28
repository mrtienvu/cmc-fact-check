"""T3.4: guard rails on the deploy files (no secrets in the image; live jobs are opt-in)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_dockerignore_keeps_secrets_and_data_out() -> None:
    lines = (ROOT / ".dockerignore").read_text("utf-8").splitlines()
    for entry in (".env", ".env.*", "data/", ".git/", ".claude/"):
        assert entry in lines, entry


def test_dockerfile_runs_as_non_root_with_a_health_check() -> None:
    text = (ROOT / "Dockerfile").read_text("utf-8")
    assert "USER receipts" in text
    assert "HEALTHCHECK" in text
    assert "/api/status" in text
    assert "--proxy-headers" in text  # the per-IP rate limit sees the client, not the proxy
    assert "uv sync --frozen --no-dev" in text
    for secret in ("CMC_API_KEY", "LLM_API_KEY", "TELEGRAM"):
        assert secret not in text  # secrets only arrive at runtime


def test_compose_snapshot_job_is_opt_in() -> None:
    text = (ROOT / "docker-compose.yml").read_text("utf-8")
    snapshot = text[text.index("  snapshot:") :]
    assert 'profiles: ["live"]' in snapshot
    assert "--live" in snapshot  # refuses to snapshot fixtures in MOCK_MODE
    assert "required: false" in text  # runs without a .env (MOCK_MODE)


def test_compose_bot_is_opt_in() -> None:
    text = (ROOT / "docker-compose.yml").read_text("utf-8")
    bot = text[text.index("  bot:") : text.index("volumes:\n  receipts-data:")]
    assert 'profiles: ["live", "bot"]' in bot
    assert '"receipts.bot.telegram"' in bot


def test_compose_harvest_runs_until_the_expiry_and_then_idles() -> None:
    text = (ROOT / "docker-compose.yml").read_text("utf-8")
    harvest = text[text.index("  harvest:") : text.index("volumes:\n  receipts-data:")]
    assert 'profiles: ["harvest"]' in harvest
    assert '"receipts.harvest", "ath", "--idle-after"' in harvest


def test_forwarded_for_is_trusted_only_from_private_addresses() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()
    (line,) = [ln for ln in dockerfile.splitlines() if "FORWARDED_ALLOW_IPS=" in ln]
    assert "*" not in line
    assert "172.16.0.0/12" in line  # the Docker bridge, where Caddy on the host comes from
