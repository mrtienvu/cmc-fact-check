"""T2.14: reCAPTCHA v3 verdicts (pure `judge`) and the siteverify call (respx, never Google)."""

import logging
from typing import Any

import httpx
import pytest
import respx

from receipts import captcha
from receipts.captcha import Decision

HOST = "receipts.example.org"
SECRET = "test-recaptcha-secret-value"  # noqa: S105 (fake; no network in tests)
TOKEN = "tok-123"  # noqa: S105 (fake)


def good(**kw: Any) -> dict[str, Any]:
    return {"success": True, "action": "check", "hostname": HOST, "score": 0.9} | kw


def judge(resp: dict[str, Any], min_score: float = 0.5) -> Decision:
    return captcha.judge(resp, action="check", host=HOST, min_score=min_score)


@pytest.mark.parametrize(
    ("resp", "reason"),
    [
        (good(), "ok"),
        (good(score=0.5), "ok"),  # the threshold itself passes
        (good(success=False, **{"error-codes": ["timeout-or-duplicate"]}), "invalid"),
        ({}, "invalid"),
        (good(action="login"), "wrong_action"),
        (good(hostname="evil.example.com"), "wrong_host"),
        (good(score=0.3), "low_score"),
        (good(score=None), "low_score"),  # a v2 token has no score
        (good(score="0.9"), "low_score"),  # not a number
        (good(score=True), "low_score"),  # bool is not a score
    ],
)
def test_judge(resp: dict[str, Any], reason: str) -> None:
    assert judge(resp) == Decision(reason == "ok", reason)


def test_judge_host_compare_ignores_case() -> None:
    assert judge(good(hostname="Receipts.Example.ORG")).ok


def test_host_of() -> None:
    assert captcha.host_of("https://Receipts.example.org:8443/x") == "receipts.example.org"
    assert captcha.host_of("http://localhost:8000") == "localhost"


async def verify(token: str | None, **kw: Any) -> Decision:
    async with httpx.AsyncClient() as http:
        return await captcha.verify(
            http, SECRET, token, "203.0.113.7", host=HOST, min_score=0.5, **kw
        )


async def test_missing_token_never_calls_google() -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(captcha.VERIFY_URL)
        assert await verify(None) == Decision(False, "missing_token")
        assert await verify("") == Decision(False, "missing_token")
        assert not route.called


@respx.mock
async def test_verify_sends_the_form_and_judges() -> None:
    route = respx.post(captcha.VERIFY_URL).respond(json=good())
    assert await verify(TOKEN) == Decision(True, "ok")
    body = route.calls.last.request.content.decode()
    assert f"secret={SECRET}" in body
    assert f"response={TOKEN}" in body
    assert "remoteip=203.0.113.7" in body


@respx.mock
async def test_verify_refuses_a_low_score() -> None:
    respx.post(captcha.VERIFY_URL).respond(json=good(score=0.1))
    assert await verify(TOKEN) == Decision(False, "low_score")


@respx.mock
async def test_verify_refuses_googles_no() -> None:
    resp = {"success": False, "error-codes": ["invalid-input-response"]}
    respx.post(captcha.VERIFY_URL).respond(json=resp)
    assert await verify(TOKEN) == Decision(False, "invalid")


@pytest.mark.parametrize(
    "side_effect",
    [
        httpx.ConnectError("down"),
        httpx.ReadTimeout("slow"),
        httpx.Response(503),
        httpx.Response(200, text="not json"),
    ],
)
async def test_google_unreachable_fails_open(
    side_effect: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="receipts.captcha")
    with respx.mock:
        respx.post(captcha.VERIFY_URL).mock(side_effect=[side_effect])
        assert await verify(TOKEN) == Decision(True, "unverified")
    assert caplog.records, "a fail-open is logged"
    assert SECRET not in caplog.text
    assert TOKEN not in caplog.text


@respx.mock
async def test_a_4xx_from_google_is_not_an_outage() -> None:
    respx.post(captcha.VERIFY_URL).respond(400, json={"success": False})
    assert await verify(TOKEN) == Decision(False, "invalid")


@respx.mock
async def test_no_remote_ip_and_a_non_object_answer() -> None:
    route = respx.post(captcha.VERIFY_URL).respond(json=["not", "an", "object"])
    async with httpx.AsyncClient() as http:
        decision = await captcha.verify(http, SECRET, TOKEN, None, host=HOST, min_score=0.5)
    assert decision == Decision(False, "invalid")
    assert "remoteip" not in route.calls.last.request.content.decode()


def test_judge_detail_carries_googles_answer_for_the_log() -> None:
    resp = {"success": False, "error-codes": ["invalid-input-secret"], "hostname": "x.org"}
    detail = judge(resp).detail
    assert "error-codes=['invalid-input-secret']" in detail
    assert "hostname='x.org'" in detail
    assert judge(good()).detail == ""  # nothing to explain on a pass


async def test_a_non_json_2xx_fails_open(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="receipts.captcha")
    with respx.mock:
        respx.post(captcha.VERIFY_URL).respond(200, text="<html>proxy</html>")
        assert await verify(TOKEN) == Decision(True, "unverified")
    assert "HTTP 200" in caplog.text


@pytest.mark.parametrize("status", [400, 403, 407])
async def test_a_non_json_4xx_is_refused(status: int, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="receipts.captcha")
    with respx.mock:
        respx.post(captcha.VERIFY_URL).respond(status, text="<html>nope</html>")
        decision = await verify(TOKEN)
    assert decision == Decision(False, "bad_answer")
    assert f"HTTP {status}" in decision.detail
    assert TOKEN not in caplog.text
