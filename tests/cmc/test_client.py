"""Tests for receipts.cmc.client (respx; no real network)."""

import sqlite3
from typing import Any

import httpx
import pytest
import respx

from receipts.cmc import client as cc
from receipts.config import Settings
from receipts.store import db

BASE = "https://pro-api.test"
KEY = "abcdef0123456789" * 2  # secrets-scan:allow (fake)
PATH = "/v3/cryptocurrency/quotes/latest"


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def ok(data: Any, credits: int = 1, code: Any = "0") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "status": {"error_code": code, "credit_count": credits, "error_message": ""},
            "data": data,
        },
    )


def err(http: int, code: Any, msg: str, **kw: Any) -> httpx.Response:
    return httpx.Response(
        http, json={"status": {"error_code": code, "error_message": msg, "credit_count": 0}}, **kw
    )


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def make(
    conn: sqlite3.Connection | None,
    clock: Clock | None = None,
    sleeps: list[float] | None = None,
    **settings: Any,
) -> cc.CmcClient:
    async def fake_sleep(s: float) -> None:
        (sleeps if sleeps is not None else []).append(s)

    s = Settings(mock_mode=False, cmc_api_key=KEY, cmc_base_url=BASE, **settings)
    return cc.CmcClient(
        s,
        conn=conn,
        http=httpx.AsyncClient(base_url=BASE),
        clock=clock or Clock(),
        sleep=fake_sleep,
    )


@respx.mock(base_url=BASE)
async def test_200_returns_data_and_evidence(
    respx_mock: respx.MockRouter, conn: sqlite3.Connection
) -> None:
    route = respx_mock.get(PATH).mock(return_value=ok([{"id": 1}], credits=1))
    c = make(conn)
    r = await c.get(PATH, {"id": 1})
    assert r.data == [{"id": 1}]
    assert r.evidence.served_from == "live"
    assert r.evidence.credits == 1
    assert r.evidence.params == {"id": "1"}
    assert route.calls[0].request.headers[cc.KEY_HEADER] == KEY
    rows = db.recent_api_log(conn)
    assert rows[0]["id"] == r.evidence.call_id
    assert rows[0]["http_status"] == 200
    assert rows[0]["error_code"] == "0"


@respx.mock(base_url=BASE)
async def test_cache_hit_then_expiry(
    respx_mock: respx.MockRouter, conn: sqlite3.Connection
) -> None:
    route = respx_mock.get(PATH).mock(return_value=ok([1]))
    clock = Clock()
    c = make(conn, clock)
    await c.get(PATH, {"id": "1"})
    hit = await c.get(PATH, {"id": "1"})
    assert hit.evidence.served_from == "cache"
    assert hit.evidence.credits == 0
    assert route.call_count == 1
    clock.t += cc.ttl_for(PATH) + 1
    assert (await c.get(PATH, {"id": "1"})).evidence.served_from == "live"
    assert route.call_count == 2
    assert [r["served_from"] for r in db.recent_api_log(conn)] == ["live", "cache", "live"]


@respx.mock(base_url=BASE)
async def test_1006_raises_plan_error(
    respx_mock: respx.MockRouter, conn: sqlite3.Connection
) -> None:
    path = "/v2/cryptocurrency/price-performance-stats/latest"
    respx_mock.get(path).mock(return_value=err(403, 1006, "plan doesn't support this endpoint"))
    c = make(conn)
    with pytest.raises(cc.PlanError) as info:
        await c.get(path, {"id": "1"})
    assert (info.value.http_status, info.value.error_code) == (403, 1006)
    assert c.last_plan_error == "403/1006: plan doesn't support this endpoint"
    assert db.recent_api_log(conn)[0]["error_code"] == "1006"


@respx.mock(base_url=BASE)
async def test_lookback_400_is_a_plan_error(respx_mock: respx.MockRouter) -> None:
    path = "/v3/cryptocurrency/quotes/historical"
    respx_mock.get(path).mock(
        return_value=err(
            400, 400, "Your plan allows 12 months of historical access. Please upgrade"
        )
    )
    with pytest.raises(cc.PlanError):
        await make(None).get(path, {"id": "1"})


@respx.mock(base_url=BASE)
async def test_other_400_is_unavailable(respx_mock: respx.MockRouter) -> None:
    respx_mock.get(PATH).mock(return_value=err(400, 400, 'Invalid value for "id"'))
    with pytest.raises(cc.CmcUnavailable, match="400/400"):
        await make(None).get(PATH, {"id": "x"})


@respx.mock(base_url=BASE)
async def test_429_retry_after_then_success(respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(PATH).mock(
        side_effect=[err(429, 1008, "minute limit", headers={"Retry-After": "2"}), ok([1])]
    )
    sleeps: list[float] = []
    r = await make(None, sleeps=sleeps).get(PATH)
    assert r.data == [1]
    assert sleeps == [2.0]
    assert route.call_count == 2


@respx.mock(base_url=BASE)
async def test_429_long_wait_is_plan_error_without_retry(respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(PATH).mock(return_value=err(429, 1008, "", headers={"Retry-After": "x"}))
    sleeps: list[float] = []
    with pytest.raises(cc.PlanError, match="rate limited"):
        await make(None, sleeps=sleeps).get(PATH)
    assert sleeps == []
    assert route.call_count == 1


@respx.mock(base_url=BASE)
async def test_network_error(respx_mock: respx.MockRouter, conn: sqlite3.Connection) -> None:
    respx_mock.get(PATH).mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(cc.CmcUnavailable, match="ConnectError"):
        await make(conn).get(PATH)
    row = db.recent_api_log(conn)[0]
    assert row["http_status"] is None
    assert row["error_code"] == "network"


@respx.mock(base_url=BASE)
async def test_non_json_body_is_unavailable(respx_mock: respx.MockRouter) -> None:
    respx_mock.get(PATH).mock(return_value=httpx.Response(502, text="bad gateway"))
    with pytest.raises(cc.CmcUnavailable):
        await make(None).get(PATH)


@respx.mock(base_url=BASE)
async def test_auth_error_inside_http_200(respx_mock: respx.MockRouter) -> None:
    respx_mock.get(PATH).mock(return_value=ok(None, code=1002))
    with pytest.raises(cc.PlanError):
        await make(None).get(PATH)


@respx.mock(base_url=BASE)
async def test_key_never_in_log_rows(
    respx_mock: respx.MockRouter, conn: sqlite3.Connection
) -> None:
    respx_mock.get(PATH).mock(return_value=ok([1]))
    respx_mock.get("/v1/x").mock(return_value=err(401, 1001, f"bad key {KEY}"))
    c = make(conn)
    await c.get(PATH, {"id": "1", "api_key": KEY})
    with pytest.raises(cc.PlanError):
        await c.get("/v1/x")
    assert KEY not in "\n".join(conn.iterdump())
    assert c.last_plan_error is not None
    assert KEY not in c.last_plan_error
    assert "<redacted>" in c.last_plan_error


def test_scrub() -> None:
    assert cc.scrub("token sk-" + "a" * 24 + " end") == "token <redacted> end"
    assert cc.scrub("plain") == "plain"
    assert cc.scrub("my-secret-value", "secret-value") == "my-<redacted>"


def test_classify_and_helpers() -> None:
    assert cc.classify(200, {"status": {"error_code": "0"}}) is None
    assert cc.classify(200, {"data": 1}) is None
    assert isinstance(cc.classify(200, {"status": {"error_code": 1011}}), cc.PlanError)
    assert isinstance(cc.classify(500, "x"), cc.CmcUnavailable)
    assert cc.parse_error_code({"error_code": "abc"}) is None
    assert cc.parse_error_code(None) is None
    assert cc.ttl_for("/v1/cryptocurrency/map") == 24 * 3600
    assert cc.ttl_for("/v3/fear-and-greed/latest") == 600
    assert cc.ttl_for("/v9/unknown") == cc.DEFAULT_TTL
    assert cc.CmcClient._credits({"status": {"credit_count": "2"}}) == 0


async def test_mock_mode_uses_fixture_source() -> None:
    class Fake:
        def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]:
            return 200, {"status": {"error_code": 0, "credit_count": 1}, "data": {"p": path}}

    c = cc.CmcClient(Settings(mock_mode=True), fixtures=Fake())
    r = await c.get("/v1/global-metrics/quotes/latest")
    assert r.data == {"p": "/v1/global-metrics/quotes/latest"}
    assert r.evidence.served_from == "fixture"
    assert r.evidence.call_id == 0  # no DB connection
    await c.aclose()


async def test_mock_mode_without_source_fails_clearly() -> None:
    c = cc.CmcClient(Settings(mock_mode=True))
    with pytest.raises(cc.CmcUnavailable, match="no fixture source"):
        await c.get(PATH)


def test_rate_limits_and_outages_are_their_own_errors() -> None:
    rate = cc.classify(429, {"status": {"error_code": 1008, "error_message": "Wait 60 seconds"}})
    assert isinstance(rate, cc.RateLimited)
    assert isinstance(cc.classify(200, {"status": {"error_code": 1011}}), cc.RateLimited)
    credits = cc.classify(429, {"status": {"error_code": 1009}})
    assert isinstance(credits, cc.PlanError)
    assert not isinstance(credits, cc.RateLimited)  # credits exhausted is a plan limit
    assert isinstance(cc.classify(503, {}), cc.CmcDown)
    bad_request = cc.classify(404, {"status": {"error_code": 404}})
    assert isinstance(bad_request, cc.CmcUnavailable)
    assert not isinstance(bad_request, cc.CmcDown)


@respx.mock(base_url=BASE)
async def test_rate_limit_does_not_set_last_plan_error(respx_mock: respx.MockRouter) -> None:
    respx_mock.get(PATH).mock(return_value=err(429, 1008, "Wait 60 seconds"))
    client = make(None, sleeps=[])
    with pytest.raises(cc.RateLimited):
        await client.get(PATH)
    assert client.last_plan_error is None


@respx.mock(base_url=BASE)
async def test_network_error_is_cmc_down(respx_mock: respx.MockRouter) -> None:
    respx_mock.get(PATH).mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(cc.CmcDown):
        await make(None).get(PATH)


@respx.mock(base_url=BASE)
async def test_cache_hit_evidence_points_at_the_original_call(
    respx_mock: respx.MockRouter, conn: sqlite3.Connection
) -> None:
    respx_mock.get(PATH).mock(return_value=ok([1]))
    c = make(conn, Clock())
    first = await c.get(PATH, {"id": "1"})
    hit = await c.get(PATH, {"id": "1"})
    assert (hit.evidence.call_id, hit.evidence.fetched_at) == (
        first.evidence.call_id,
        first.evidence.fetched_at,
    )
    assert (hit.evidence.served_from, hit.evidence.credits) == ("cache", 0)


@respx.mock(base_url=BASE)
async def test_fresh_bypasses_the_cache(respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(PATH).mock(return_value=ok([1]))
    c = make(None, Clock())
    await c.get(PATH, {"id": "1"})
    again = await c.get(PATH, {"id": "1"}, fresh=True)
    assert again.evidence.served_from == "live"
    assert route.call_count == 2


# ------------------------------------------------------------------ T2.10a plan detection

KEY_INFO = "/v1/key/info"


def key_info(monthly: int) -> httpx.Response:
    """The shape recorded by the probe (fixtures/probe/key_info_startup.json): no plan name."""
    plan = {"credit_limit_monthly": monthly, "rate_limit_minute": 600}
    return ok({"plan": plan, "usage": {"current_day": {"credits_used": 1}}}, credits=0, code=0)


@pytest.mark.parametrize(
    ("data", "plan"),
    [
        ({"plan": {"credit_limit_monthly": 15_000}}, "basic"),
        ({"plan": {"credit_limit_monthly": 150_000}}, "builder"),
        ({"plan": {"credit_limit_monthly": 450_000}}, "startup"),
        ({"plan": {"credit_limit_monthly": 1_200_000}}, "custom (1,200,000 credits/month)"),
        ({"plan": {}}, None),
        ({}, None),
        (None, None),
    ],
)
def test_plan_from_key_info(data: Any, plan: str | None) -> None:
    assert cc.plan_from_key_info(data) == plan


async def test_plan_is_read_from_key_info_once_an_hour(conn: sqlite3.Connection) -> None:
    clock = Clock()
    client = make(conn, clock)
    with respx.mock(base_url=BASE) as router:
        route = router.get(KEY_INFO).mock(side_effect=[key_info(450_000), key_info(15_000)])
        assert await client.plan() == "startup"
        clock.t += 3599
        assert await client.plan() == "startup"  # no second call within the hour
        clock.t += 2
        assert await client.plan() == "basic"  # the upgrade ended: picked up without a redeploy
    assert route.call_count == 2
    rows = db.recent_api_log(conn, 5)
    assert {r["endpoint"] for r in rows} == {KEY_INFO}
    assert sum(r["credits"] for r in rows) == 0


async def test_plan_falls_back_when_key_info_fails(conn: sqlite3.Connection) -> None:
    clock = Clock()
    client = make(conn, clock, cmc_plan="basic")
    with respx.mock(base_url=BASE) as router:
        router.get(KEY_INFO).mock(
            side_effect=[httpx.ConnectError("down"), key_info(450_000), err(500, 500, "x")]
        )
        assert await client.plan() == "basic"  # the configured plan until key/info answers
        clock.t += 3601
        assert await client.plan() == "startup"
        clock.t += 3601
        assert await client.plan() == "startup"  # keeps the last known plan on an error


async def test_plan_in_mock_mode_is_the_setting() -> None:
    client = cc.build_client(Settings(mock_mode=True, cmc_fixture_set="demo", cmc_plan="basic"))
    assert await client.plan() == "basic"


class GatedTransport(httpx.AsyncBaseTransport):
    """Answers only once `gate` is set, so a caller can be cancelled mid-request."""

    def __init__(self) -> None:
        import asyncio

        self.gate = asyncio.Event()
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        await self.gate.wait()
        return ok([1], credits=3)


async def test_cancelled_call_still_logs_its_credits_and_fills_the_cache(
    conn: sqlite3.Connection,
) -> None:
    import asyncio

    transport = GatedTransport()
    s = Settings(mock_mode=False, cmc_api_key=KEY, cmc_base_url=BASE)
    client = cc.CmcClient(
        s, conn=conn, http=httpx.AsyncClient(base_url=BASE, transport=transport), clock=Clock()
    )
    caller = asyncio.create_task(client.get(PATH))
    while transport.calls == 0:
        await asyncio.sleep(0)
    caller.cancel()  # the check's deadline fired while CMC was answering
    with pytest.raises(asyncio.CancelledError):
        await caller
    transport.gate.set()
    for _ in range(50):  # let the shielded request finish
        await asyncio.sleep(0)
    rows = conn.execute("SELECT credits, served_from FROM api_log").fetchall()
    assert [tuple(r) for r in rows] == [(3, "live")]
    again = await client.get(PATH)  # a retry is a free cache hit
    assert again.evidence.served_from == "cache"
    assert transport.calls == 1
