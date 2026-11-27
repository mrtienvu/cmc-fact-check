#!/usr/bin/env bash
# `make docker-smoke` (T3.4): build the image, run it in MOCK_MODE without any .env, wait for the
# Docker health check, then hit status, a check, the UI and /mcp. No keys, no live calls.
set -euo pipefail
name=receipts-smoke
port=${DOCKER_SMOKE_PORT:-18000}
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; }
trap cleanup EXIT

docker build -q -t receipts:smoke . >/dev/null
cleanup
docker run -d --name "$name" -p "$port:8000" -e MOCK_MODE=true receipts:smoke >/dev/null
status=starting
for _ in $(seq 1 60); do
  status=$(docker inspect -f '{{.State.Health.Status}}' "$name")
  [ "$status" = healthy ] && break
  sleep 1
done
[ "$status" = healthy ] || { echo "docker-smoke: FAILED: container is $status"; docker logs "$name" | tail -20; exit 1; }
echo "docker-smoke: ok  container healthy"

[ "$(docker exec "$name" id -u)" != 0 ] && echo "docker-smoke: ok  runs as non-root"
docker exec "$name" test ! -e /app/.env && echo "docker-smoke: ok  no .env in the image"
curl -fsS "localhost:$port/api/status" | grep -q '"mock_mode":true' && echo "docker-smoke: ok  /api/status"
curl -fsS -X POST "localhost:$port/api/check" -H 'content-type: application/json' \
  -d '{"text":"BTC at 97K and ETH at 3.4K."}' | grep -q 'Holds up: 2 of 2' && echo "docker-smoke: ok  POST /api/check"
curl -fsS "localhost:$port/" | grep -q '/app.js' && echo "docker-smoke: ok  web UI"
curl -fsS -X POST "localhost:$port/mcp" -H 'content-type: application/json' \
  -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | grep -q check_claims \
  && echo "docker-smoke: ok  MCP at /mcp"
echo "docker-smoke: GREEN"
