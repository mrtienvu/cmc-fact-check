# Receipts: one image for the web app (API, UI, MCP at /mcp), the snapshot job and the bot.
# Secrets are never baked in: pass them at runtime (docker compose env_file, or the platform).
FROM python:3.12-slim AS base

COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app

# dependencies first (cached unless the lock changes), then the project itself
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY web ./web
COPY eval/run_eval.py eval/scoring.py eval/dataset.jsonl eval/baseline.json ./eval/
RUN uv sync --frozen --no-dev

# run as a non-root user; data/ (SQLite) is the only writable path, mounted as a volume
RUN useradd --create-home --uid 10001 receipts \
    && mkdir -p /app/data && chown receipts:receipts /app/data
USER receipts

ENV MOCK_MODE=true \
    DB_PATH=/app/data/receipts.db \
    HOST=0.0.0.0 \
    PORT=8000 \
    FORWARDED_ALLOW_IPS=127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16
EXPOSE 8000
VOLUME ["/app/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT', '8000')}/api/status\", timeout=4)"]

# --proxy-headers: behind the platform's proxy, the per-IP rate limit must see the client IP.
# X-Forwarded-For is trusted only from private addresses (nginx via the Docker bridge, a PaaS
# proxy), never from a public client, so nobody can fake their IP to dodge the limit.
CMD ["sh", "-c", "exec uvicorn receipts.api.app:create_app --factory --host \"$HOST\" --port \"$PORT\" --proxy-headers --forwarded-allow-ips \"$FORWARDED_ALLOW_IPS\""]
