"""L5 smoke (`make smoke`): start the real app with uvicorn in MOCK_MODE and hit it over HTTP.

No keys and no live calls: MOCK_MODE serves frozen CMC fixtures, and the LLM is replayed from
recordings (else rules). A temp DB is used so data/ is never touched. The MCP tool is called
with the real SDK client over HTTP (/mcp) and over stdio (`receipts.mcp_server`). The bot
handler is added when it exists (T2.8).
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from mcp import Client, StdioServerParameters

MCP_TEXT = "BTC at 97K and ETH at 3.4K."
MCP_HEADLINE = "Holds up: 2 of 2 claims check out."


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def wait_up(base: str, proc: subprocess.Popen[bytes]) -> None:
    for _ in range(100):
        if proc.poll() is not None:
            raise SystemExit("smoke: the app exited during startup")
        try:
            if httpx.get(f"{base}/api/status", timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise SystemExit("smoke: the app did not start within 10 s")


def check(cond: bool, what: str) -> None:
    if not cond:
        raise SystemExit(f"smoke: FAILED: {what}")
    print(f"smoke: ok  {what}")


async def mcp_headline(server: str | StdioServerParameters) -> str:
    async with Client(server) as client:
        result = await client.call_tool("check_claims", {"text": MCP_TEXT})
    headline: str = json.loads(result.content[0].text)["headline"]
    return headline


def main() -> int:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as tmp:
        child_vars = os.environ | {
            "MOCK_MODE": "true",
            "CMC_FIXTURE_SET": "demo",
            "DB_PATH": str(Path(tmp) / "smoke.db"),
            "CMC_API_KEY": "",
            "LLM_API_KEY": "",
        }
        cmd = [sys.executable, "-m", "uvicorn", "receipts.api.app:create_app", "--factory"]
        proc = subprocess.Popen(
            [*cmd, "--port", str(port), "--log-level", "warning"], env=child_vars
        )
        try:
            wait_up(base, proc)
            home = httpx.get(f"{base}/")
            check(home.status_code == 200 and "/app.js" in home.text, "web UI at /")
            check(httpx.get(f"{base}/app.js").status_code == 200, "web UI script")
            status = httpx.get(f"{base}/api/status").json()
            check(status["mock_mode"] is True, "/api/status says MOCK_MODE")
            samples = httpx.get(f"{base}/api/samples").json()
            check(len(samples) == 5, "/api/samples has the 5 demo samples")
            resp = httpx.post(f"{base}/api/check", json={"text": samples[1]["text"]}, timeout=30)
            check(resp.status_code == 200, "POST /api/check → 200")
            receipt = resp.json()
            check(receipt["headline"] == "Mixed: 5 of 6 check out, 1 wrong.", "AI sample headline")
            rid = receipt["id"]
            check(httpx.get(f"{base}/api/receipts/{rid}").json() == receipt, "receipt stored")
            page = httpx.get(f"{base}/r/{rid}")
            check(page.status_code == 200 and receipt["headline"] in page.text, "/r/{id} page")
            check(len(httpx.get(f"{base}/api/log?limit=5").json()) >= 1, "/api/log has calls")
            bad = httpx.post(f"{base}/api/check", json={"text": ""})
            check(bad.status_code == 422, "empty text → 422")
            over_http = asyncio.run(mcp_headline(f"{base}/mcp"))
            check(over_http == MCP_HEADLINE, "MCP check_claims over HTTP (/mcp)")
            stdio = StdioServerParameters(
                command=sys.executable, args=["-m", "receipts.mcp_server"], env=child_vars
            )
            check(asyncio.run(mcp_headline(stdio)) == MCP_HEADLINE, "MCP check_claims over stdio")
        finally:
            proc.terminate()
            proc.wait(timeout=10)
    print("smoke: bot handler (T2.8) not built yet")
    return 0


if __name__ == "__main__":
    sys.exit(main())
