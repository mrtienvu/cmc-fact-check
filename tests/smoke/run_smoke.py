"""L5 smoke (`make smoke`): start the real app with uvicorn in MOCK_MODE and hit it over HTTP.

No keys and no live calls: MOCK_MODE serves frozen CMC fixtures, and the LLM is replayed from
recordings (else rules). A temp DB is used so data/ is never touched. The MCP tool is called
with the real SDK client over HTTP (/mcp) and over stdio (`receipts.mcp_server`). The bot's
handler gets a fake private-chat update (a real python-telegram-bot object; nothing is sent).
The app runs with REQUIRE_API_KEY=true and a throwaway key (T2.13): no key → 401, the UI session
and the key both work, over REST and MCP.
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
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from receipts import auth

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


async def mcp_headline(server: str | StdioServerParameters, key: str | None = None) -> str:
    target: object = server
    if isinstance(server, str) and key:
        http = create_mcp_http_client(headers={"Authorization": f"Bearer {key}"})
        target = streamable_http_client(server, http_client=http)
    async with Client(target) as client:  # type: ignore[arg-type]
        result = await client.call_tool("check_claims", {"text": MCP_TEXT})
    headline: str = json.loads(result.content[0].text)["headline"]
    return headline


def main() -> int:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    key = auth.new_key()  # throwaway, lives only in this process and the child's environment
    with tempfile.TemporaryDirectory() as tmp:
        child_vars = os.environ | {
            "MOCK_MODE": "true",
            "CMC_FIXTURE_SET": "demo",
            "DB_PATH": str(Path(tmp) / "smoke.db"),
            "CMC_API_KEY": "",
            "LLM_API_KEY": "",
            "LLM_FALLBACK_API_KEY": "",
            # a developer's .env must not make the UI session path require a captcha token
            "RECAPTCHA_SITE_KEY": "",
            "RECAPTCHA_SECRET_KEY": "",
            "BASE_URL": base,
            "REQUIRE_API_KEY": "true",
            "API_KEYS": f"smoke:{auth.hash_key(key)}",
            "SESSION_SECRET": "",
            "RECAPTCHA_SITE_KEY": "",  # a local .env with reCAPTCHA keys would 403 the UI check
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
            body = {"text": samples[1]["text"]}
            anon = httpx.post(f"{base}/api/check", json=body)
            check(anon.status_code == 401, "POST /api/check without a key or session → 401")
            with httpx.Client(base_url=base, timeout=30) as ui:  # the web page's path
                check(ui.get("/api/session").status_code == 204, "/api/session sets the cookie")
                resp = ui.post("/api/check", json=body, headers={"Origin": base})
            check(resp.status_code == 200, "POST /api/check with the UI session → 200")
            bearer = {"Authorization": f"Bearer {key}"}
            keyed = httpx.post(f"{base}/api/check", json=body, headers=bearer, timeout=30)
            check(keyed.status_code == 200, "POST /api/check with an API key → 200")
            receipt = resp.json()
            check(receipt["headline"] == "Mixed: 5 of 6 check out, 1 wrong.", "AI sample headline")
            rid = receipt["id"]
            check(httpx.get(f"{base}/api/receipts/{rid}").json() == receipt, "receipt stored")
            page = httpx.get(f"{base}/r/{rid}")
            check(page.status_code == 200 and receipt["headline"] in page.text, "/r/{id} page")
            check(len(httpx.get(f"{base}/api/log?limit=5").json()) >= 1, "/api/log has calls")
            call_ids = sorted({e["call_id"] for r in receipt["results"] for e in r["evidence"]})
            ids_param = {"ids": ",".join(map(str, call_ids))}
            by_ids = httpx.get(f"{base}/api/log", params=ids_param).json()
            check(sorted(r["id"] for r in by_ids) == call_ids, "/api/log?ids= gives the calls")
            bad = httpx.post(f"{base}/api/check", json={"text": ""}, headers={"X-API-Key": key})
            check(bad.status_code == 422, "empty text → 422")
            check(httpx.post(f"{base}/mcp", json={}).status_code == 401, "/mcp without a key → 401")
            over_http = asyncio.run(mcp_headline(f"{base}/mcp", key))
            check(over_http == MCP_HEADLINE, "MCP check_claims over HTTP (/mcp, with a key)")
            stdio = StdioServerParameters(
                command=sys.executable, args=["-m", "receipts.mcp_server"], env=child_vars
            )
            check(asyncio.run(mcp_headline(stdio)) == MCP_HEADLINE, "MCP check_claims over stdio")
        finally:
            proc.terminate()
            proc.wait(timeout=10)
        check(asyncio.run(bot_reply(Path(tmp) / "bot.db")).startswith("🧾 Checked"), "bot reply")
    return 0


async def bot_reply(db_path: Path) -> str:
    """The Telegram handler on a fake private message, in MOCK_MODE; the reply is captured."""
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from telegram import Chat, Message, Update, User

    from receipts.bot import telegram as bot
    from receipts.check.pipeline import Pipeline
    from receipts.cmc.client import build_client
    from receipts.config import Settings
    from receipts.store import db

    cfg = Settings(mock_mode=True, cmc_fixture_set="demo", db_path=db_path)
    conn = db.connect(db_path)
    core = bot.BotCore(cfg, Pipeline(cfg, build_client(cfg, conn), conn=conn))
    replies: list[str] = []

    async def reply(msg: Message, text: str, **kw: object) -> None:
        replies.append(text)

    async def typing(chat_id: int, action: object) -> None:
        return None

    Message.reply_text = reply  # type: ignore[method-assign,assignment]
    user = User(id=1, first_name="Smoke", is_bot=False)
    msg = Message(1, datetime.now(UTC), Chat(1, Chat.PRIVATE), from_user=user, text=MCP_TEXT)
    ctx = SimpleNamespace(bot_data={"core": core}, bot=SimpleNamespace(send_chat_action=typing))
    await bot.on_message(Update(1, message=msg), ctx)  # type: ignore[arg-type]
    return replies[0] if replies else ""


if __name__ == "__main__":
    sys.exit(main())
