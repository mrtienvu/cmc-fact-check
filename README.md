# Receipts

Fact-check number-based crypto claims against CoinMarketCap data. An AI model only *extracts*
claims; every verdict is computed by plain code from CMC data, with a receipt for each number.

> Work in progress for the CoinMarketCap API Hackathon. The full README for judges comes in T4.2.

## Quick start (mock mode, no keys needed)

```bash
cp .env.example .env     # MOCK_MODE=true by default
make install
make verify              # lint, tests, golden, eval, smoke
```

## Run it

```bash
make run                 # web API on http://127.0.0.1:8000 (also serves MCP at /mcp)
curl -s localhost:8000/api/check -H 'content-type: application/json' \
  -d '{"text": "BTC at $97K and ETH at $3,450.", "written_at": "2026-11-22"}'
```

Every check is stored; open `http://127.0.0.1:8000/r/<receipt_id>` for the shareable receipt.

## Docker

```bash
docker compose up -d                    # web app on :8000 (MOCK_MODE unless .env says otherwise)
docker compose --profile live up -d     # live: also the snapshot job (~4 CMC credits/run) and the bot
make docker-smoke                       # build + run in MOCK_MODE + check health, API, UI, MCP
```

Keys come from `.env` (or your platform's secrets) at runtime; the image never contains them.
Behind a proxy, the per-IP rate limit uses `X-Forwarded-For` (`FORWARDED_ALLOW_IPS`, default `*`;
set it to your proxy's address if the container is reachable directly).

## Telegram bot

```bash
make bot                 # long polling; needs TELEGRAM_BOT_TOKEN in .env (respects MOCK_MODE)
```

Forward a post to the bot, or paste any text, and it replies with a verdict per claim and a link
to the full receipt; a forwarded message is checked for the date it was first posted. In groups
(privacy mode on), send `/check <text>`, or reply `/check` to a message. 10 checks per minute
per user. Only one process can poll a token: stop the local bot while the deployed one runs.

## Use it from an AI agent (MCP)

One tool, `check_claims(text, written_at?)`. It returns a headline, a verdict per claim with
CoinMarketCap's value and the tolerance rule, and a link to the full receipt.

**LibreChat** (`librechat.yaml`, streamable HTTP):

```yaml
mcpServers:
  receipts:
    type: streamable-http
    url: "https://<your-receipts-host>/mcp"
```

Set `BASE_URL=https://<your-receipts-host>` on the server: `/mcp` only accepts requests whose
Host header is localhost or the host in `BASE_URL` (DNS-rebinding protection).

**Claude Desktop / Claude Code** (stdio, from a clone of this repo):

```json
{
  "mcpServers": {
    "receipts": {
      "command": "uv",
      "args": ["--directory", "/path/to/receipts", "run", "receipts-mcp"]
    }
  }
}
```

The server reads `.env` in that directory. Keep keys there, never in the client config.
Try it in the MCP Inspector: `npx @modelcontextprotocol/inspector uv run receipts-mcp`.

How accurate is it? See `docs/EVAL_RESULTS.md` (`make eval-report`).
See `docs/SPEC.md` for the design and `docs/TASKS.md` for progress.
