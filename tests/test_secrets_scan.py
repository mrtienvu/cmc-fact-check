"""Tests for receipts.secrets_scan. Fake secrets are built at runtime so this file stays clean."""

import subprocess
from pathlib import Path

import pytest

from receipts import secrets_scan as ss

FAKE_HEX32 = "0123456789abcdef" * 2
FAKE_UUID = "12345678-abcd-4ef0-9abc-" + "0123456789ab"
FAKE_SK = "sk-" + "A1b2" * 6
FAKE_TG = "1234567890" + ":" + "A" * 35
FAKE_BEARER = "Bearer " + "x" * 24
FAKE_RK = "rk_" + "Ab9-" * 11


def git_repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        (f"key = '{FAKE_HEX32}'", "cmc_key_hex32"),
        (f"id: {FAKE_UUID}", "cmc_key_uuid"),
        (f"token {FAKE_SK}", "openai_style_key"),
        (f"bot={FAKE_TG}", "telegram_bot_token"),
        (f"Authorization: {FAKE_BEARER}", "bearer_token"),
        (f"X-API-Key: {FAKE_RK}", "receipts_api_key"),
        ("SESSION_SECRET=" + "e" * 20, "secret_assignment"),
        ("CMC_API_KEY=" + "q" * 12, "secret_assignment"),
        ("RECAPTCHA_SECRET_KEY=" + "r" * 40, "secret_assignment"),
        ("LLM_FALLBACK_API_KEY=" + "f" * 30, "secret_assignment"),
        ('"X-CMC_PRO_API_KEY": "' + "z" * 10 + '"', "secret_assignment"),
    ],
)
def test_each_pattern_detects(line: str, kind: str) -> None:
    kinds = {f.kind for f in ss.scan_text("f.txt", line)}
    assert kind in kinds


@pytest.mark.parametrize(
    "line",
    [
        "CMC_API_KEY=",
        "header X-CMC_PRO_API_KEY: <your key>",
        "sha256 " + "a" * 64,  # lockfile hash, longer than 32 hex
        "sk-short",
        "prefix rk_ only and rk_short",
        "SESSION_SECRET=",
        "RECAPTCHA_SECRET_KEY=",
        "LLM_FALLBACK_API_KEY=",
        "Bearer ",
        "pattern \\d{8,10}:[A-Za-z0-9_-]{35}",
        "price 97000.12 at 2026-11-22",
        'headers={"X-CMC_PRO_API_KEY": self.api_key}',
        "CMC_API_KEY = settings.cmc_api_key",
    ],
)
def test_clean_lines_are_not_flagged(line: str) -> None:
    assert ss.scan_text("f.txt", line) == []


def test_allow_marker_skips_line() -> None:
    line = f"{FAKE_SK}  # {ss.ALLOW_MARKER}"
    assert ss.scan_text("f.txt", line) == []


def test_finding_reports_location_not_value() -> None:
    [finding] = ss.scan_text("a/b.py", f"x\n{FAKE_SK}\n")
    assert (finding.path, finding.line, finding.kind) == ("a/b.py", 2, "openai_style_key")
    assert FAKE_SK not in str(finding)


def test_known_value_is_detected_even_without_pattern() -> None:
    plain = "plainsecretvalue"
    kinds = [f.kind for f in ss.scan_text("f", f"oops {plain}", known=[plain])]
    assert kinds == ["configured_secret_value"]


def test_parse_dotenv() -> None:
    text = "# c\n\nexport A='1'\nB = \"two\"\nnoequals\nC=\n"
    assert ss.parse_dotenv(text) == {"A": "1", "B": "two", "C": ""}


def test_known_secrets_from_dotenv_and_environ(tmp_path: Path) -> None:
    dotenv = "CMC_API_KEY=fromdotenv123\nOTHER=ignoredvalue\n"  # secrets-scan:allow (fake)
    (tmp_path / ".env").write_text(dotenv, "utf-8")
    env = {
        "LLM_API_KEY": "fromenviron123",  # secrets-scan:allow (fake)
        "TELEGRAM_BOT_TOKEN": "short",
        "PATH": "/bin",
    }
    assert ss.known_secrets(tmp_path, env) == ["fromdotenv123", "fromenviron123"]


def test_known_secrets_without_dotenv(tmp_path: Path) -> None:
    assert ss.known_secrets(tmp_path, {}) == []


def test_temp_repo_planted_key_is_detected(tmp_path: Path) -> None:
    repo = git_repo(tmp_path)
    (repo / "clean.py").write_text("x = 1\n", "utf-8")
    (repo / "leak.py").write_text(f"KEY = '{FAKE_HEX32}'\n", "utf-8")
    findings = ss.scan_repo(repo, environ={})
    assert [(f.path, f.kind) for f in findings] == [("leak.py", "cmc_key_hex32")]


def test_temp_repo_planted_real_value_is_detected(tmp_path: Path) -> None:
    repo = git_repo(tmp_path)
    value = "realisticbutfake-" + "9" * 6
    (repo / ".gitignore").write_text(".env\n", "utf-8")
    (repo / ".env").write_text(f"LLM_API_KEY={value}\n", "utf-8")
    (repo / "fixture.json").write_text(f'{{"k": "{value}"}}\n', "utf-8")
    kinds = [(f.path, f.kind) for f in ss.scan_repo(repo, environ={})]
    assert kinds == [("fixture.json", "configured_secret_value")]


def test_temp_repo_ignores_gitignored_binary_and_missing(tmp_path: Path) -> None:
    repo = git_repo(tmp_path)
    (repo / ".gitignore").write_text("secret.txt\n", "utf-8")
    (repo / "secret.txt").write_text(FAKE_SK, "utf-8")
    (repo / "blob.bin").write_bytes(b"\0" + FAKE_SK.encode())
    (repo / "gone.txt").write_text("x", "utf-8")
    subprocess.run(["git", "add", "gone.txt"], cwd=repo, check=True)
    (repo / "gone.txt").unlink()
    assert ss.scan_repo(repo, environ={}) == []


def test_scan_repo_defaults_to_os_environ(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = git_repo(tmp_path)
    value = "fromosenviron" + "7" * 5
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", value)
    (repo / "log.txt").write_text(value, "utf-8")
    assert [f.kind for f in ss.scan_repo(repo)] == ["configured_secret_value"]


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = git_repo(tmp_path)
    (repo / "ok.txt").write_text("fine\n", "utf-8")
    assert ss.main([str(repo)]) == 0
    assert "secrets-check: OK" in capsys.readouterr().out

    (repo / "bad.txt").write_text(FAKE_TG, "utf-8")
    assert ss.main([str(repo)]) == 1
    out = capsys.readouterr().out
    assert "bad.txt:1: telegram_bot_token" in out
    assert FAKE_TG not in out


def test_main_defaults_to_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = git_repo(tmp_path)
    monkeypatch.chdir(repo)
    for var in ss.SECRET_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("sys.argv", ["secrets_scan"])
    assert ss.main() == 0
