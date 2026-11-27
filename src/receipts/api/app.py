"""FastAPI app (SPEC §8 REST): check a text, fetch receipts, the CMC call log, status, samples.

One Pipeline per app (it shares the CMC cache); receipts are stored in SQLite by the pipeline.
Bad input → 422, unknown receipt → 404, more than API_RATE_LIMIT_PER_MIN checks per IP → 429.
Run with `make run` (respects MOCK_MODE).
"""

from __future__ import annotations

import json
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from receipts import mcp_server
from receipts.api.page import CSP, not_found_page, render_receipt
from receipts.api.rules import rules_table
from receipts.check.pipeline import DailyBudgetReached, Pipeline
from receipts.cmc.client import build_client
from receipts.config import Settings
from receipts.models import Receipt
from receipts.store import db

WINDOW_SECONDS = 60.0
WEB_DIR = Path(__file__).resolve().parents[3] / "web"  # the static UI (repo root/web)
UI_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)


class CheckRequest(BaseModel):
    """POST /api/check body. Length limits beyond these are enforced by the pipeline."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    written_at: date | None = None
    source: str | None = Field(default=None, max_length=100)
    guard: bool = True  # False only with DEMO_TOGGLES=true (the demo video's switch)


class RateLimiter:
    """Sliding one-minute window per key (client IP)."""

    def __init__(self, per_min: int) -> None:
        self.per_min = per_min
        self.hits: defaultdict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, now: float | None = None) -> bool:
        """Record a hit and say whether it is within the limit."""
        now = time.monotonic() if now is None else now
        hits = self.hits[key]
        while hits and now - hits[0] >= WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= self.per_min:
            return False
        hits.append(now)
        return True


def load_samples() -> list[dict[str, Any]]:
    """The 5 demo samples of the prototype (package data)."""
    text = resources.files("receipts.api").joinpath("samples.json").read_text("utf-8")
    samples: list[dict[str, Any]] = json.loads(text)
    return samples


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app; the DB, CMC client and pipeline live for the app's lifetime."""
    cfg = settings or Settings()
    limiter = RateLimiter(cfg.api_rate_limit_per_min)
    samples = load_samples()
    mcp = mcp_server.build_server(mcp_server.Checker(cfg, shared=lambda: app.state.pipeline))
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,  # no session state to lose on a restart during judging
        json_response=True,
        transport_security=mcp_server.http_security(cfg.base_url),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        conn = db.connect(cfg.db_path)
        client = build_client(cfg, conn)
        app.state.conn, app.state.client = conn, client
        app.state.pipeline = Pipeline(cfg, client, conn=conn)
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            await client.aclose()
            conn.close()

    app = FastAPI(title="Receipts", version="0.1.0", lifespan=lifespan)
    app.router.routes.extend(mcp_app.routes)  # POST/GET/DELETE /mcp (streamable HTTP)

    @app.post("/api/check")
    async def check(body: CheckRequest, request: Request) -> Receipt:
        ip = request.client.host if request.client else "unknown"
        if not limiter.allow(ip):
            raise HTTPException(429, "Too many checks; try again in a minute.")
        if not body.guard and not cfg.demo_toggles:
            raise HTTPException(422, "guard can only be switched off when DEMO_TOGGLES=true.")
        pipeline: Pipeline = request.app.state.pipeline
        try:
            return await pipeline.check(body.text, body.written_at, body.source, guard=body.guard)
        except DailyBudgetReached as exc:
            raise HTTPException(429, str(exc)) from exc
        except ValueError as exc:  # empty, too long, written_at in the future
            raise HTTPException(422, str(exc)) from exc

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
        request: Request, limit: int = Query(default=50, ge=1, le=500)
    ) -> list[dict[str, Any]]:
        return db.recent_api_log(request.app.state.conn, limit)

    @app.get("/api/status")
    async def status(request: Request) -> dict[str, Any]:
        return {
            "plan": cfg.cmc_plan,
            "mock_mode": cfg.mock_mode,
            "last_plan_error": request.app.state.client.last_plan_error,
            "snapshot_coverage": db.snapshot_coverage(request.app.state.conn),
            "demo_toggles": cfg.demo_toggles,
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
        response.headers.setdefault("Content-Security-Policy", UI_CSP)  # /r/{id} sets its own
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    if WEB_DIR.is_dir():  # mounted last, so every API route above wins
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app
