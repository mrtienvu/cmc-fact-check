"""MCP server (SPEC §8): one tool, `check_claims`, over stdio (`make mcp`) or streamable HTTP at
`/mcp` on the web app (`make run`; the URL to give LibreChat is `BASE_URL/mcp`).

The tool runs the same Pipeline as the web API, so verdicts, receipts and the api_log are
identical; the receipt is stored and the tool returns its public URL. Built on the official
`mcp` SDK (2.x, where FastMCP is named MCPServer).
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from receipts.check.pipeline import CheckTimedOut, DailyBudgetReached, Pipeline
from receipts.cmc.client import CmcClient, build_client
from receipts.config import Settings
from receipts.models import Receipt
from receipts.store import db

DESCRIPTION = (
    "Fact-check number-based crypto claims against CoinMarketCap data. Use it before repeating "
    "a crypto number, or to check another source.\n\n"
    "Args: text: the post, chatbot answer or article excerpt (up to 4000 characters). "
    "written_at: the date it was written, YYYY-MM-DD (default: today, UTC).\n"
    "Returns: a headline, a verdict per claim (correct, roughly_right, outdated, wrong, "
    "cant_check) with CMC's value and the tolerance rule, and a link to the full receipt."
)


class Checker:
    """Holds the DB, CMC client and Pipeline; opened on first use, reused across calls.

    Inside the web app, `shared` returns the app's own pipeline instead (one DB, one cache).
    """

    def __init__(self, settings: Settings, shared: Callable[[], Pipeline] | None = None) -> None:
        self.settings, self.shared = settings, shared
        self._open: tuple[sqlite3.Connection, CmcClient, Pipeline] | None = None

    def pipeline(self) -> Pipeline:
        """The shared pipeline (opens the DB and client the first time)."""
        if self.shared is not None:
            return self.shared()
        if self._open is None:
            conn = db.connect(self.settings.db_path)
            client = build_client(self.settings, conn)
            self._open = (conn, client, Pipeline(self.settings, client, conn=conn))
        return self._open[2]

    async def aclose(self) -> None:
        """Close the client and DB (a later call reopens them)."""
        if self._open is not None:
            conn, client, _ = self._open
            self._open = None
            await client.aclose()
            conn.close()


def tool_result(receipt: Receipt, base_url: str) -> dict[str, Any]:
    """The SPEC §8 MCP shape of a receipt."""
    return {
        "receipt_id": receipt.id,
        "headline": receipt.headline,
        "summary": dict(receipt.summary),
        "results": [
            {
                "span": r.claim.span,
                "verdict": r.verdict,
                "claimed": r.claimed_display,
                "actual": r.actual_display,
                "diff": r.diff_display,
                "rule": r.rule,
            }
            for r in receipt.results
        ],
        "url": f"{base_url.rstrip('/')}/r/{receipt.id}",
    }


def http_security(base_url: str, extra_hosts: Sequence[str] = ()) -> TransportSecuritySettings:
    """DNS-rebinding protection that also admits the public host of BASE_URL.

    `extra_hosts` (MCP_ALLOWED_HOSTS) admits more Host values, e.g. "172.24.65.98:*" for an MCP
    client in another Docker container, with their http/https origins.
    """
    parts = urlsplit(base_url.rstrip("/"))
    extra = list(extra_hosts)
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*", "localhost", parts.netloc, *extra],
        allowed_origins=[
            "http://127.0.0.1:*",
            "http://localhost:*",
            "http://[::1]:*",
            f"{parts.scheme}://{parts.netloc}",
            *(f"{scheme}://{host}" for host in extra for scheme in ("http", "https")),
        ],
    )


RATE_LIMITED = "Too many checks; try again in a minute."


def caller_key(ctx: Context[Any, Any]) -> str | None:
    """The caller's rate-limit bucket over HTTP: `key:<label>` for an API key, else the IP.

    None over stdio. The web app's /mcp middleware puts a valid key's label on request.state.
    """
    try:
        request = ctx.request_context.request
    except ValueError:  # no request context (direct call)
        return None
    label = getattr(getattr(request, "state", None), "api_key_label", None)
    if isinstance(label, str):
        return f"key:{label}"
    client = getattr(request, "client", None)
    host = getattr(client, "host", None)
    return host if isinstance(host, str) else None


def build_server(checker: Checker, allow: Callable[[str], bool] | None = None) -> MCPServer:
    """The MCP server with its one tool.

    `allow(key)` is the web app's rate limit (per API key, else per IP); it applies to HTTP
    calls of the tool (stdio is local and unlimited). Listing tools is free and never counted.
    """
    server = MCPServer(
        name="receipts",
        instructions="Use check_claims to fact-check crypto numbers against CoinMarketCap.",
    )

    @server.tool(name="check_claims", description=DESCRIPTION)
    async def check_claims(
        text: str, ctx: Context[Any, Any], written_at: str | None = None
    ) -> dict[str, Any]:
        key = caller_key(ctx)
        if allow is not None and key is not None and not allow(key):
            raise ToolError(RATE_LIMITED)
        try:
            day = date.fromisoformat(written_at) if written_at else None
        except ValueError as exc:
            raise ToolError("written_at must be a date like 2026-11-01") from exc
        try:
            receipt = await checker.pipeline().check(text, day, source="mcp")
        except (ValueError, DailyBudgetReached, CheckTimedOut) as exc:
            raise ToolError(str(exc)) from exc
        return tool_result(receipt, checker.settings.base_url)

    return server


def main(argv: list[str] | None = None) -> int:
    """CLI: `python -m receipts.mcp_server` serves the tool over stdio."""
    argparse.ArgumentParser(description="Receipts MCP server (stdio)").parse_args(argv)
    build_server(Checker(Settings())).run("stdio")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
