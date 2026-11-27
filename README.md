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
docker compose --profile live up -d     # live: also the hourly snapshot job (~4 CMC credits/run)
make docker-smoke                       # build + run in MOCK_MODE + check health, API, UI, MCP
```

Keys come from `.env` (or your platform's secrets) at runtime; the image never contains them.
Behind a proxy, the per-IP rate limit uses `X-Forwarded-For` (`FORWARDED_ALLOW_IPS`, default `*`;
set it to your proxy's address if the container is reachable directly).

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
