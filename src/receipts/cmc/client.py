"""Async CoinMarketCap client: TTL cache, api_log, typed plan errors, MOCK_MODE.

Only endpoints recorded in docs/CMC_API_NOTES.md are called. Every call (cache hits included)
gets an api_log row whose id becomes the Evidence `call_id`. Plan errors (CLAUDE.md §4.12) raise
`PlanError`; the checkers turn that into a snapshot lookup or `cant_check` (reason `plan`).
"""

from __future__ import annotations

import asyncio
import contextlib
import sqlite3
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx

from receipts.config import Settings
from receipts.models import Evidence, ServedFrom
from receipts.secrets_scan import PATTERNS
from receipts.store import db

KEY_HEADER = "X-CMC_PRO_API_KEY"
PLAN_HTTP = {401, 402, 403}
PLAN_CODES = {1001, 1002, 1003, 1004, 1005, 1006, 1007, 1009, 1010, 1014}
RATE_CODES = {1008, 1011}
MAX_RETRY_WAIT_S = 5.0
LOOKBACK_MARKER = "plan allows"  # [probe] 400 "Your plan allows 12 months of historical access"

# SPEC §9 cache TTLs (seconds), matched by path prefix; first match wins.
TTLS: list[tuple[str, int]] = [
    ("/v1/cryptocurrency/map", 24 * 3600),
    ("/v5/real-world-assets/map", 24 * 3600),
    ("/v3/fear-and-greed/latest", 600),
    ("/v3/cryptocurrency/quotes/historical", 24 * 3600),
    ("/v1/global-metrics/quotes/historical", 24 * 3600),
    ("/v3/fear-and-greed/historical", 24 * 3600),
    ("/v5/real-world-assets/quotes/historical", 24 * 3600),
    ("/v1/altcoin-season-index", 600),
]
DEFAULT_TTL = 60

KEY_INFO = "/v1/key/info"  # [probe] 0 credits; gives limits, not the plan's name (T2.10a)
PLAN_TTL_S = 3600.0  # re-read hourly, so the end of an upgrade is noticed without a redeploy
# monthly credit limit → plan (CMC_API_NOTES §0, the plan table)
PLANS_BY_CREDITS = {15_000: "basic", 150_000: "builder", 450_000: "startup"}
ATH_PERF = "/v2/cryptocurrency/price-performance-stats/latest"  # Startup+ [docs:pricing][probe]
NO_ATH_PLANS = {"basic", "builder"}  # [probe 2026-11-22: 403/1006 on Basic]


class CmcError(Exception):
    """Base class for CMC client errors."""


class PlanError(CmcError):
    """The plan (or rate/credit limit) blocks this call. Never guess: fall back or cant_check."""

    def __init__(self, http_status: int, error_code: int | None, message: str) -> None:
        super().__init__(f"CMC plan error {http_status}/{error_code}: {message}")
        self.http_status, self.error_code, self.message = http_status, error_code, message


class CmcUnavailable(CmcError):
    """The data could not be fetched (a request CMC rejected, or an outage: see CmcDown)."""


class CmcDown(CmcUnavailable):
    """CMC didn't answer usefully: network failure or a 5xx server error."""


class RateLimited(PlanError):
    """Per-minute or IP rate limit (429, codes 1008/1011): temporary, unlike a plan limit."""


@dataclass(frozen=True)
class CmcResponse:
    """Response `data` plus the evidence for it."""

    data: Any
    evidence: Evidence


class FixtureSource(Protocol):
    """Serves CMC-shaped (status_code, body) pairs in MOCK_MODE."""

    def respond(self, path: str, params: dict[str, str]) -> tuple[int, dict[str, Any]]: ...


def ttl_for(path: str) -> int:
    """Cache lifetime for an endpoint (SPEC §9)."""
    return next((ttl for prefix, ttl in TTLS if path.startswith(prefix)), DEFAULT_TTL)


def parse_error_code(status: Any) -> int | None:
    """`status.error_code` is a string on v3/v5 and an int elsewhere [probe]."""
    raw = status.get("error_code") if isinstance(status, dict) else None
    try:
        return None if raw is None else int(str(raw))
    except ValueError:
        return None


def classify(http_status: int, body: Any) -> CmcError | None:
    """Return the error a response represents, or None if it is a success."""
    status = body.get("status") if isinstance(body, dict) else None
    code = parse_error_code(status)
    message = str((status or {}).get("error_message") or "") if isinstance(status, dict) else ""
    if http_status == 200 and code in (None, 0):
        return None
    if http_status in PLAN_HTTP or code in PLAN_CODES:
        return PlanError(http_status, code, message)
    if http_status == 429 or code in RATE_CODES:
        return RateLimited(http_status, code, message or "rate limited")
    if http_status == 400 and LOOKBACK_MARKER in message.lower():
        return PlanError(http_status, code, message)
    if http_status >= 500:
        return CmcDown(f"CMC error {http_status}/{code}: {message}")
    return CmcUnavailable(f"CMC error {http_status}/{code}: {message}")


def plan_from_key_info(data: Any) -> str | None:
    """The plan name from /v1/key/info `data` (by its monthly credit limit), or None."""
    plan = data.get("plan") if isinstance(data, dict) else None
    limit = plan.get("credit_limit_monthly") if isinstance(plan, dict) else None
    if not isinstance(limit, int):
        return None
    return PLANS_BY_CREDITS.get(limit, f"custom ({limit:,} credits/month)")


def scrub(text: str, secret: str = "") -> str:
    """Remove the configured key and anything secret-looking from a message (CLAUDE.md §4.2)."""
    if secret:
        text = text.replace(secret, "<redacted>")
    for rx in PATTERNS.values():
        text = rx.sub("<redacted>", text)
    return text


def _retry_after(resp: httpx.Response) -> float:
    try:
        return float(resp.headers.get("Retry-After", "60"))
    except ValueError:
        return 60.0


class CmcClient:
    """One client per process. Not thread-safe; use from one event loop."""

    def __init__(
        self,
        settings: Settings,
        *,
        conn: sqlite3.Connection | None = None,
        http: httpx.AsyncClient | None = None,
        fixtures: FixtureSource | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.settings, self.conn, self.fixtures = settings, conn, fixtures
        self.http = http or httpx.AsyncClient(base_url=settings.cmc_base_url, timeout=20.0)
        self._clock, self._sleep = clock, sleep
        self._cache: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[float, Any, Evidence]] = {}
        self.last_plan_error: str | None = None
        self._plan: str | None = None
        self._plan_at = 0.0
        self._inflight: set[asyncio.Future[CmcResponse]] = set()  # shielded calls (see `get`)

    async def plan(self) -> str:
        """The key's plan: read from /v1/key/info at most hourly (live), else CMC_PLAN.

        In MOCK_MODE, or until key/info has answered once, it is the configured CMC_PLAN; after
        an error the last known plan is kept. Never raises.
        """
        if self.settings.mock_mode:
            return self.settings.cmc_plan
        if self._plan is not None and self._clock() - self._plan_at < PLAN_TTL_S:
            return self._plan
        try:
            found = plan_from_key_info((await self.get(KEY_INFO, fresh=True)).data)
        except CmcError:
            found = None
        self._plan = found or self._plan or self.settings.cmc_plan
        self._plan_at = self._clock()
        return self._plan

    async def get(
        self, path: str, params: dict[str, str] | None = None, *, fresh: bool = False
    ) -> CmcResponse:
        """Fetch `data` from cache, fixtures (MOCK_MODE) or the live API (`fresh`: skip cache).

        A cache hit is logged, and its evidence points at the original call (its call_id and
        fetched_at), marked served_from="cache" with 0 credits (CLAUDE.md §4.11).
        """
        params = {k: str(v) for k, v in (params or {}).items()}
        key = (path, tuple(sorted(params.items())))
        hit = self._cache.get(key)
        if not fresh and hit is not None and self._clock() - hit[0] < ttl_for(path):
            self._evidence(path, params, "cache", 0, 200)
            original: Evidence = hit[2]
            return CmcResponse(
                hit[1], original.model_copy(update={"served_from": "cache", "credits": 0})
            )
        # Shielded: if the check's deadline cancels us mid-request, the request still finishes,
        # so its credits reach api_log (the daily cap reads it) and a retry hits the cache.
        task = asyncio.ensure_future(self._fetch_and_log(path, params, key))
        self._inflight.add(task)
        task.add_done_callback(self._settle)
        return await asyncio.shield(task)

    def _settle(self, task: asyncio.Future[CmcResponse]) -> None:
        """Forget a finished call; read its error so an abandoned one isn't reported unseen."""
        self._inflight.discard(task)
        with contextlib.suppress(asyncio.CancelledError):
            task.exception()

    async def _fetch_and_log(
        self, path: str, params: dict[str, str], key: tuple[str, tuple[tuple[str, str], ...]]
    ) -> CmcResponse:
        """One uncached call: fetch, write its api_log row, classify, fill the cache."""
        served: ServedFrom = "fixture" if self.settings.mock_mode else "live"
        try:
            status, body = await self._fetch(path, params)
        except httpx.HTTPError as exc:
            self._evidence(path, params, served, 0, None, error="network")
            raise CmcDown(f"network error: {type(exc).__name__}") from exc
        secret = self.settings.cmc_api_key.get_secret_value() if self.settings.cmc_api_key else ""
        st = body.get("status") if isinstance(body, dict) else None
        if isinstance(st, dict) and isinstance(st.get("error_message"), str):
            body = body | {"status": st | {"error_message": scrub(st["error_message"], secret)}}
        error = classify(status, body)
        credits = self._credits(body)
        code = parse_error_code(body.get("status") if isinstance(body, dict) else None)
        evidence = self._evidence(path, params, served, credits, status, error=code)
        if error is not None:
            if isinstance(error, PlanError) and not isinstance(error, RateLimited):
                self.last_plan_error = f"{status}/{error.error_code}: {error.message}"
            raise error
        data = body.get("data")
        self._cache[key] = (self._clock(), data, evidence)
        return CmcResponse(data, evidence)

    async def _fetch(self, path: str, params: dict[str, str]) -> tuple[int, Any]:
        if self.settings.mock_mode:
            if self.fixtures is None:
                raise CmcUnavailable("MOCK_MODE is on but no fixture source is configured")
            return self.fixtures.respond(path, params)
        key = self.settings.cmc_api_key.get_secret_value() if self.settings.cmc_api_key else ""
        headers = {KEY_HEADER: key}
        resp = await self.http.get(path, params=params, headers=headers)
        if resp.status_code == 429 and _retry_after(resp) <= MAX_RETRY_WAIT_S:
            await self._sleep(_retry_after(resp))
            resp = await self.http.get(path, params=params, headers=headers)
        try:
            body: Any = resp.json()
        except ValueError:
            body = {}
        return resp.status_code, body

    @staticmethod
    def _credits(body: Any) -> int:
        status = body.get("status") if isinstance(body, dict) else None
        credits = status.get("credit_count") if isinstance(status, dict) else None
        return credits if isinstance(credits, int) else 0

    def _evidence(
        self,
        path: str,
        params: dict[str, str],
        served: ServedFrom,
        credits: int,
        http_status: int | None,
        error: int | str | None = None,
    ) -> Evidence:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        call_id = 0
        if self.conn is not None:
            call_id = db.log_api_call(
                self.conn,
                ts=now,
                endpoint=path,
                params=params,
                served_from=served,
                http_status=http_status,
                error_code=None if error is None else str(error),
                credits=credits,
            )
        return Evidence(
            endpoint=path,
            params=dict(params),
            fetched_at=now,
            served_from=served,
            credits=credits,
            call_id=call_id,
        )

    async def aclose(self) -> None:
        """Close the underlying HTTP client."""
        await self.http.aclose()


def build_client(settings: Settings, conn: sqlite3.Connection | None = None) -> CmcClient:
    """The app's client: in MOCK_MODE it serves the configured frozen fixture set."""
    fixtures: FixtureSource | None = None
    if settings.mock_mode:
        from receipts.cmc.fixtures_source import DatasetFixtures

        fixtures = DatasetFixtures.from_set(settings.cmc_fixture_set, plan=settings.cmc_plan)
    return CmcClient(settings, conn=conn, fixtures=fixtures)
