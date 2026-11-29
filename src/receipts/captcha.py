"""reCAPTCHA v3 for the web UI's checks (T2.14): a person, not a script, pressed "Check claims".

The UI sends a fresh v3 token (action `check`) in `X-Recaptcha-Token` with every
`POST /api/check`. The server verifies it with Google's siteverify. `judge` (pure) decides from
Google's answer: success, the expected action, our own hostname and a score >= the minimum.

Fail open (Tien, 2026-11-29): if Google can't be reached (network error, timeout, 5xx or a
non-JSON answer), the check runs and a warning is logged. The per-IP rate limit and the daily
credit cap still bound that path. A bad token is always refused. API-key callers never need a token.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

VERIFY_URL = "https://www.google.com/recaptcha/api/siteverify"
ACTION = "check"
HEADER = "x-recaptcha-token"

log = logging.getLogger("receipts.captcha")


@dataclass(frozen=True)
class Decision:
    """The outcome of a token check. `reason`: ok | unverified | missing_token | invalid |
    wrong_action | wrong_host | low_score."""

    ok: bool
    reason: str


def host_of(base_url: str) -> str:
    """The lower-case hostname of a URL (what Google reports as `hostname`)."""
    return (urlsplit(base_url).hostname or "").lower()


def judge(resp: Mapping[str, Any], *, action: str, host: str, min_score: float) -> Decision:
    """Decide from a siteverify answer whether the token came from a person on our page."""
    if resp.get("success") is not True:
        return Decision(False, "invalid")
    if resp.get("action") != action:
        return Decision(False, "wrong_action")
    if str(resp.get("hostname", "")).lower() != host:
        return Decision(False, "wrong_host")
    score = resp.get("score")
    if isinstance(score, bool) or not isinstance(score, int | float) or score < min_score:
        return Decision(False, "low_score")
    return Decision(True, "ok")


async def verify(
    http: httpx.AsyncClient,
    secret: str,
    token: str | None,
    remote_ip: str | None,
    *,
    host: str,
    min_score: float,
    timeout_s: float = 5.0,
) -> Decision:
    """Verify a token with Google. Fails open when Google can't be reached (see module doc)."""
    if not token:
        return Decision(False, "missing_token")
    form = {"secret": secret, "response": token}
    if remote_ip:
        form["remoteip"] = remote_ip
    try:
        resp = await http.post(VERIFY_URL, data=form, timeout=timeout_s)
        if resp.status_code >= 500:
            raise httpx.HTTPStatusError("server error", request=resp.request, response=resp)
        body = resp.json()
    except (httpx.HTTPError, ValueError) as exc:  # never log the token or the secret
        log.warning("reCAPTCHA verify unreachable (%s); allowing the check", type(exc).__name__)
        return Decision(True, "unverified")
    answer = body if isinstance(body, Mapping) else {}
    return judge(answer, action=ACTION, host=host, min_score=min_score)
