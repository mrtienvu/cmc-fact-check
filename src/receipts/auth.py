"""Who may spend credits: API keys for REST/MCP callers, a signed session for the web UI (T2.13).

API keys: `rk_…` random tokens. Only their SHA-256 hashes live in settings, as
`API_KEYS=label:sha256hex,label2:sha256hex`. Create one with `make api-key LABEL=judges`.
That command prints the key once; the operator keeps it and adds the hash line to `.env`.

UI session: `GET /api/session` sets a short-lived HMAC-signed cookie, `<issued_ts>.<sig>`.
`/api/check` accepts it only together with a same-origin request. This stops other sites and
casual scripts from riding on the UI path. It is not authentication: anyone can fetch a token
the way a browser does, so the per-IP rate limit and the daily credit cap still apply. With
reCAPTCHA keys set, each check on that path also needs a v3 token (`receipts.captcha`, T2.14).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import re
import secrets
import sys
from collections.abc import Mapping
from urllib.parse import urlsplit

KEY_PREFIX = "rk_"
SESSION_COOKIE = "rs"
LABEL_RE = re.compile(r"[A-Za-z0-9_.-]{1,40}")
HASH_RE = re.compile(r"[0-9a-f]{64}")


def new_key() -> str:
    """Return a new random API key."""
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    """Return the SHA-256 hex digest of an API key (what API_KEYS stores)."""
    return hashlib.sha256(key.encode()).hexdigest()


def parse_keys(setting: str) -> dict[str, str]:
    """Parse `label:sha256hex,...` into {hash: label}; malformed entries are skipped."""
    keys: dict[str, str] = {}
    for entry in setting.split(","):
        label, _, digest = entry.strip().partition(":")
        digest = digest.strip().lower()
        if LABEL_RE.fullmatch(label) and HASH_RE.fullmatch(digest):
            keys[digest] = label
    return keys


def key_label(presented: str | None, keys: Mapping[str, str]) -> str | None:
    """Return the label of a presented key, or None when it is missing or unknown."""
    if not presented:
        return None
    digest = hash_key(presented)
    for known, label in keys.items():
        if hmac.compare_digest(known, digest):
            return label
    return None


def presented_key(headers: Mapping[str, str]) -> str | None:
    """Read the key from `Authorization: Bearer <key>` or `X-API-Key` (lower-case header names)."""
    scheme, _, value = headers.get("authorization", "").strip().partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return headers.get("x-api-key", "").strip() or None


def _sign(secret: bytes, issued: str) -> str:
    mac = hmac.new(secret, issued.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def issue_session(secret: bytes, now: float) -> str:
    """Return a UI session token issued at `now` (Unix seconds)."""
    issued = str(int(now))
    return f"{issued}.{_sign(secret, issued)}"


def valid_session(token: str | None, secret: bytes, now: float, ttl_s: float) -> bool:
    """True when `token` was signed with `secret` and is younger than `ttl_s` seconds."""
    issued, _, sig = (token or "").partition(".")
    if not (issued.isascii() and issued.isdigit()):
        return False
    if not hmac.compare_digest(sig, _sign(secret, issued)):
        return False
    return 0 <= now - int(issued) < ttl_s


def same_origin(headers: Mapping[str, str], base_url: str) -> bool:
    """True when a browser says the request came from this site (Sec-Fetch-Site, else Origin)."""
    site = headers.get("sec-fetch-site")
    if site is not None:
        return site == "same-origin"
    parts = urlsplit(base_url.rstrip("/"))
    return headers.get("origin", "").rstrip("/") == f"{parts.scheme}://{parts.netloc}"


def main(argv: list[str] | None = None) -> int:
    """CLI: `python -m receipts.auth new <label>` prints a new key and its API_KEYS entry."""
    parser = argparse.ArgumentParser(description="Receipts API keys")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("new", help="create a key").add_argument("label")
    args = parser.parse_args(argv)
    if not LABEL_RE.fullmatch(args.label):
        print("label: 1-40 characters from A-Z a-z 0-9 _ . -", file=sys.stderr)
        return 2
    key = new_key()
    print(f"API key (shown once; give it to the caller, keep it out of git): {key}")
    print("Add this entry to API_KEYS in the server's .env (comma-separate several):")
    print(f"{args.label}:{hash_key(key)}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
