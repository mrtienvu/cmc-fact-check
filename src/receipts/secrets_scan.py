"""Secret scanner used by `make secrets-check` and the git pre-commit hook.

Scans every tracked or untracked (non-ignored) file in a git work tree for strings that look
like secrets, plus the exact values of the secrets configured in the environment or `.env`.
Findings report file, line and kind only; the matched text is never printed.

A line containing the marker ``secrets-scan:allow`` is skipped (for deliberate fake values).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

ALLOW_MARKER = "secrets-scan:allow"
SECRET_ENV_VARS = (
    "CMC_API_KEY",
    "LLM_API_KEY",
    "LLM_FALLBACK_API_KEY",
    "TELEGRAM_BOT_TOKEN",
    "SESSION_SECRET",
    "RECAPTCHA_SECRET_KEY",
)
MIN_KNOWN_SECRET_LEN = 8

PATTERNS: dict[str, re.Pattern[str]] = {
    "cmc_key_hex32": re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{32}(?![0-9A-Za-z])"),
    "cmc_key_uuid": re.compile(
        r"(?<![0-9A-Za-z])[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{12}(?![0-9A-Za-z])"
    ),
    "openai_style_key": re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}"),
    "telegram_bot_token": re.compile(r"(?<!\d)\d{8,10}:[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])"),
    "receipts_api_key": re.compile(r"(?<![A-Za-z0-9])rk_[A-Za-z0-9_-]{40,}"),
    "bearer_token": re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    "secret_assignment": re.compile(
        r"(?:CMC_API_KEY|LLM_(?:FALLBACK_)?API_KEY|TELEGRAM_BOT_TOKEN|SESSION_SECRET"
        r"|RECAPTCHA_SECRET_KEY"
        r"|X-CMC_PRO_API_KEY)"
        # value must not be code reading the secret from an object (self.api_key, settings.x)
        r"[\"']?\s*[:=]\s*[\"']?(?!(?:self|settings)\.)[A-Za-z0-9_\-:.]{8,}"
    ),
}


@dataclass(frozen=True)
class Finding:
    """One suspected secret. Holds no part of the matched text."""

    path: str
    line: int
    kind: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.kind}"


def parse_dotenv(text: str) -> dict[str, str]:
    """Parse simple KEY=VALUE lines (comments, blanks, `export` and quotes handled)."""
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        out[key.strip()] = value.strip().strip("\"'")
    return out


def known_secrets(root: Path, environ: Mapping[str, str]) -> list[str]:
    """Return configured secret values (from `environ` and `<root>/.env`) worth searching for."""
    values: dict[str, str] = {}
    env_file = root / ".env"
    if env_file.is_file():
        values.update(parse_dotenv(env_file.read_text(encoding="utf-8", errors="replace")))
    values.update({k: v for k, v in environ.items() if k in SECRET_ENV_VARS})
    return sorted(
        {v for k, v in values.items() if k in SECRET_ENV_VARS and len(v) >= MIN_KNOWN_SECRET_LEN}
    )


def scan_text(path: str, text: str, known: Sequence[str] = ()) -> list[Finding]:
    """Scan one file's text and return its findings (at most one per kind per line)."""
    findings: list[Finding] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if ALLOW_MARKER in line:
            continue
        kinds = [kind for kind, rx in PATTERNS.items() if rx.search(line)]
        if any(value in line for value in known):
            kinds.append("configured_secret_value")
        findings.extend(Finding(path, lineno, kind) for kind in kinds)
    return findings


def list_files(root: Path) -> list[str]:
    """List tracked and untracked, non-ignored files of the git work tree at `root`."""
    result = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "-z"],  # noqa: S607 - git on PATH
        cwd=root,
        capture_output=True,
        check=True,
    )
    return [p for p in result.stdout.decode("utf-8").split("\0") if p]


def scan_repo(root: Path, environ: Mapping[str, str] | None = None) -> list[Finding]:
    """Scan every listed text file under `root`. Binary and vanished files are skipped."""
    known = known_secrets(root, os.environ if environ is None else environ)
    findings: list[Finding] = []
    for rel in list_files(root):
        file = root / rel
        if not file.is_file():
            continue
        data = file.read_bytes()
        if b"\0" in data:
            continue
        findings.extend(scan_text(rel, data.decode("utf-8", errors="replace"), known))
    return findings


def main(argv: Iterable[str] | None = None) -> int:
    """CLI entry point: `python -m receipts.secrets_scan [ROOT]`. Exit 1 if anything is found."""
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(args[0]) if args else Path.cwd()
    findings = scan_repo(root)
    if findings:
        print("secrets-check: FOUND possible secrets (values not shown):")
        for f in findings:
            print(f"  {f}")
        print(f"Remove them, or mark a deliberate fake with '{ALLOW_MARKER}'.")
        return 1
    print("secrets-check: OK")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
