"""FastAPI app (SPEC §8 REST): check a text, fetch receipts, the CMC call log, status, samples.

One Pipeline per app (it shares the CMC cache); receipts are stored in SQLite by the pipeline.
Bad input → 422, unknown receipt → 404, more than API_RATE_LIMIT_PER_MIN checks per IP (or per
API key) → 429. With REQUIRE_API_KEY=true, /api/check needs an API key or the UI session, and /mcp
needs an API key; otherwise 401 (T2.13, see `receipts.auth`). With reCAPTCHA keys set, /api/check
without an API key also needs a v3 token in X-Recaptcha-Token; otherwise 403 (T2.14).
Run with `make run` (respects MOCK_MODE).
"""

from __future__ import annotations

import json
import logging
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from receipts import auth, captcha, mcp_server
from receipts.api.page import CSP, not_found_page, render_receipt
from receipts.api.rules import rules_table
from receipts.check.pipeline import CheckTimedOut, DailyBudgetReached, Pipeline
from receipts.cmc.client import build_client
from receipts.config import Settings
from receipts.models import Receipt
from receipts.ratelimit import RateLimiter
from receipts.store import db

WEB_DIR = Path(__file__).resolve().parents[3] / "web"  # the static UI (repo root/web)
NEED_KEY = "An API key is required: send Authorization: Bearer <key>."
NEED_HUMAN = "We couldn't confirm this check came from a person. Reload the page and try again."
log = logging.getLogger("receipts.api")

RECAPTCHA_SCRIPTS = "https://www.google.com/recaptcha/ https://www.gstatic.com/recaptcha/"
RECAPTCHA_FRAMES = "https://www.google.com/recaptcha/ https://recaptcha.google.com/recaptcha/"
RECAPTCHA_CONNECT = "https://www.google.com/recaptcha/"  # its script fetches api2/clr


def ui_csp(recaptcha: bool) -> str:
    """The web UI's CSP; Google's reCAPTCHA script, frame and fetch hosts only when it is on."""
    scripts = f"'self' {RECAPTCHA_SCRIPTS}" if recaptcha else "'self'"
    connect = f"'self' {RECAPTCHA_CONNECT}" if recaptcha else "'self'"
    frames = f"frame-src {RECAPTCHA_FRAMES}; " if recaptcha else ""
    return (
        f"default-src 'self'; script-src {scripts}; style-src 'self' 'unsafe-inline'; "
        f"img-src 'self' data:; connect-src {connect}; {frames}base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    )


class CheckRequest(BaseModel):
    """POST /api/check body. Length limits beyond these are enforced by the pipeline."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    written_at: date | None = None
    source: str | None = Field(default=None, max_length=100)
    guard: bool = True  # False only with DEMO_TOGGLES=true (the demo video's switch)


MAX_LOG_IDS = 500


def parse_log_ids(raw: str) -> list[int]:
    """`ids=1,2,3` for GET /api/log: positive integers, at most MAX_LOG_IDS, else 422."""
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) > MAX_LOG_IDS or not all(p.isascii() and p.isdigit() for p in parts):
        raise HTTPException(422, f"ids must be up to {MAX_LOG_IDS} comma-separated call ids.")
    ids = [int(p) for p in parts]
    if 0 in ids:
        raise HTTPException(422, "Call ids start at 1.")
    return ids


def load_samples() -> list[dict[str, Any]]:
    """The 5 demo samples of the prototype (package data)."""
    text = resources.files("receipts.api").joinpath("samples.json").read_text("utf-8")
    samples: list[dict[str, Any]] = json.loads(text)
    return samples


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app; the DB, CMC client and pipeline live for the app's lifetime."""
    cfg = settings or Settings()
    limiter = RateLimiter(cfg.api_rate_limit_per_min)
    keys = auth.parse_keys(cfg.api_keys.get_secret_value() if cfg.api_keys else "")
    secret = cfg.session_secret.get_secret_value().encode() if cfg.session_secret else b""
    secret = secret or secrets.token_bytes(32)  # unset: a restart only renews UI sessions
    ttl_s = cfg.session_ttl_min * 60
    csp = ui_csp(cfg.recaptcha_enabled)
    rc_key = cfg.recaptcha_secret_key
    recaptcha_secret = rc_key.get_secret_value().strip() if rc_key else ""
    recaptcha_host = captcha.host_of(cfg.base_url)

    def key_of(request: Request) -> str | None:
        """The label of a valid API key sent with the request, if any."""
        return auth.key_label(auth.presented_key(request.headers), keys)

    def caller(request: Request) -> tuple[str, bool]:
        """(rate-limit bucket, keyed) of an allowed caller of /api/check; 401 if not allowed."""
        label = key_of(request)
        if label is not None:
            return f"key:{label}", True
        ip = request.client.host if request.client else "unknown"
        if not cfg.require_api_key:
            return ip, False
        cookie = request.cookies.get(auth.SESSION_COOKIE)
        if auth.valid_session(cookie, secret, time.time(), ttl_s) and auth.same_origin(
            request.headers, cfg.base_url
        ):
            return ip, False
        raise HTTPException(401, NEED_KEY, headers={"WWW-Authenticate": "Bearer"})

    samples = load_samples()
    mcp = mcp_server.build_server(
        mcp_server.Checker(cfg, shared=lambda: app.state.pipeline), allow=limiter.allow
    )
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,  # no session state to lose on a restart during judging
        json_response=True,
        transport_security=mcp_server.http_security(cfg.base_url, cfg.mcp_allowed_host_list()),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        conn = db.connect(cfg.db_path)
        client = build_client(cfg, conn)
        app.state.conn, app.state.client = conn, client
        app.state.pipeline = Pipeline(cfg, client, conn=conn)
        app.state.http = httpx.AsyncClient()  # reCAPTCHA siteverify
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            await app.state.http.aclose()
            await client.aclose()
            conn.close()

    app = FastAPI(title="Receipts", version="0.1.0", lifespan=lifespan)
    app.router.routes.extend(mcp_app.routes)  # POST/GET/DELETE /mcp (streamable HTTP)

    @app.post("/api/check")
    async def check(body: CheckRequest, request: Request) -> Receipt:
        bucket, keyed = caller(request)
        need_token = cfg.recaptcha_enabled and not keyed
        token = request.headers.get(captcha.HEADER)
        if need_token and not token:  # costs nothing, so it doesn't use a rate-limit slot
            log.warning("reCAPTCHA refused a check: missing_token")
            raise HTTPException(403, NEED_HUMAN)
        if not limiter.allow(bucket):  # before Google: spam can't make us call Google freely
            raise HTTPException(429, mcp_server.RATE_LIMITED)
        if need_token:
            decision = await captcha.verify(
                request.app.state.http,
                recaptcha_secret,
                token,
                request.client.host if request.client else None,
                host=recaptcha_host,
                min_score=cfg.recaptcha_min_score,
                timeout_s=cfg.recaptcha_timeout_s,
            )
            if not decision.ok:  # the reason is for the operator; never the token or secret
                log.warning("reCAPTCHA refused a check: %s %s", decision.reason, decision.detail)
                raise HTTPException(403, NEED_HUMAN)
        if not body.guard and not cfg.demo_toggles:
            raise HTTPException(422, "guard can only be switched off when DEMO_TOGGLES=true.")
        pipeline: Pipeline = request.app.state.pipeline
        try:
            return await pipeline.check(body.text, body.written_at, body.source, guard=body.guard)
        except DailyBudgetReached as exc:
            raise HTTPException(429, str(exc)) from exc
        except CheckTimedOut as exc:
            raise HTTPException(504, str(exc)) from exc
        except ValueError as exc:  # empty, too long, written_at in the future
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/session", status_code=204)
    async def session() -> Response:
        """Give the web UI a short-lived signed session cookie (see `receipts.auth`)."""
        resp = Response(status_code=204)
        resp.set_cookie(
            auth.SESSION_COOKIE,
            auth.issue_session(secret, time.time()),
            max_age=ttl_s,
            path="/",
            secure=cfg.base_url.startswith("https://"),
            httponly=True,
            samesite="strict",
        )
        return resp

    @app.get("/api/receipts/{receipt_id}")
    async def get_receipt(receipt_id: str, request: Request) -> Receipt:
        receipt = db.get_receipt(request.app.state.conn, receipt_id)
        if receipt is None:
            raise HTTPException(404, "No receipt with this id.")
        return receipt

    @app.get("/r/{receipt_id}", response_class=HTMLResponse)
    async def receipt_page(receipt_id: str, request: Request) -> HTMLResponse:
        receipt = db.get_receipt(request.app.state.conn, receipt_id)
        headers = {"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff"}
        if receipt is None:
            return HTMLResponse(not_found_page(), status_code=404, headers=headers)
        return HTMLResponse(render_receipt(receipt, cfg.base_url), headers=headers)

    @app.get("/api/log")
    async def api_log(
        request: Request,
        limit: int = Query(default=50, ge=1, le=500),
        ids: str | None = Query(default=None, max_length=4000),
    ) -> list[dict[str, Any]]:
        """Newest calls first; `ids=1,2,3` instead gives just those rows (one check's calls)."""
        if ids is None:
            return db.recent_api_log(request.app.state.conn, limit)
        return db.api_log_by_ids(request.app.state.conn, parse_log_ids(ids))

    @app.get("/api/status")
    async def status(request: Request) -> dict[str, Any]:
        return {
            "plan": await request.app.state.client.plan(),  # from key/info when live
            "mock_mode": cfg.mock_mode,
            "last_plan_error": request.app.state.client.last_plan_error,
            "snapshot_coverage": db.snapshot_coverage(request.app.state.conn),
            "demo_toggles": cfg.demo_toggles,
            # public; the UI loads reCAPTCHA v3 only when this is set (T2.14)
            "recaptcha_site_key": cfg.recaptcha_site_key.strip() if cfg.recaptcha_enabled else None,
        }

    @app.get("/api/samples")
    async def get_samples() -> list[dict[str, Any]]:
        return samples

    @app.get("/api/rules")
    async def get_rules(request: Request) -> list[dict[str, Any]]:
        return rules_table(request.app.state.pipeline.tolerances)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", csp)  # /r/{id} sets its own
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    @app.middleware("http")
    async def mcp_access(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """/mcp: a valid API key's label goes to the tool (its rate-limit bucket); none → 401."""
        if request.url.path == "/mcp" or request.url.path.startswith("/mcp/"):
            label = key_of(request)
            if label is not None:
                request.state.api_key_label = label
            elif cfg.require_api_key:
                headers = {"WWW-Authenticate": "Bearer"}
                return JSONResponse({"detail": NEED_KEY}, status_code=401, headers=headers)
        return await call_next(request)

    if WEB_DIR.is_dir():  # mounted last, so every API route above wins
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app
