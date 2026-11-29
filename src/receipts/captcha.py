"""reCAPTCHA v3 for the web UI's checks (T2.14): a person, not a script, pressed "Check claims".

The UI sends a fresh v3 token (action `check`) in `X-Recaptcha-Token` with every
`POST /api/check`. The server verifies it with Google's siteverify. `judge` (pure) decides from
Google's answer: success, the expected action, our own hostname and a score >= the minimum.

Fail open (Tien, 2026-11-29): if Google can't be reached (network error, timeout, 5xx, or a 2xx
that isn't JSON), the check runs and a warning naming the status is logged. A JSON answer (even a
4xx) is judged; a 4xx that isn't JSON (e.g. an egress proxy's 407 page) is refused as
`bad_answer` (security review, 2026-11-29), so only an outage opens the gate. The per-IP rate
limit and the daily credit cap still bound that path. A bad token is always refused. API-key
callers never need a token.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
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
    wrong_action | wrong_host | low_score | bad_answer. `detail`: Google's answer for the log on
    a refusal (never the token or the secret)."""

    ok: bool
    reason: str
    detail: str = field(default="", compare=False)


def _detail(resp: Mapping[str, Any]) -> str:
    """The fields of Google's answer that explain a refusal (error codes, host, action, score)."""
    keys = ("error-codes", "hostname", "action", "score")
    return " ".join(f"{k}={resp[k]!r}" for k in keys if k in resp)


def host_of(base_url: str) -> str:
    """The lower-case hostname of a URL (what Google reports as `hostname`)."""
    return (urlsplit(base_url).hostname or "").lower()


def judge(resp: Mapping[str, Any], *, action: str, host: str, min_score: float) -> Decision:
    """Decide from a siteverify answer whether the token came from a person on our page."""
    if resp.get("success") is not True:
        reason = "invalid"
    elif resp.get("action") != action:
        reason = "wrong_action"
    elif str(resp.get("hostname", "")).lower() != host:
        reason = "wrong_host"
    elif not _good_score(resp.get("score"), min_score):
        reason = "low_score"
    else:
        return Decision(True, "ok")
    return Decision(False, reason, _detail(resp))


def _good_score(score: object, min_score: float) -> bool:
    return not isinstance(score, bool) and isinstance(score, int | float) and score >= min_score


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
    except httpx.HTTPError as exc:  # never log the token or the secret
        log.warning("reCAPTCHA verify unreachable (%s); allowing the check", type(exc).__name__)
        return Decision(True, "unverified")
    try:
        body = None if resp.status_code >= 500 else resp.json()
    except ValueError:
        body = None
    if body is None and 400 <= resp.status_code < 500:
        return Decision(False, "bad_answer", f"HTTP {resp.status_code}, not JSON")
    if body is None:
        log.warning("reCAPTCHA verify gave HTTP %d, not JSON; allowing the check", resp.status_code)
        return Decision(True, "unverified")
    answer = body if isinstance(body, Mapping) else {}
    return judge(answer, action=ACTION, host=host, min_score=min_score)
