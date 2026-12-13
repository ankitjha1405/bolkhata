#!/usr/bin/env bash
# Hackathon demo: run BolKhata on this Mac and share it over a public https link (Cloudflare quick tunnel).
# Photos are read by the Claude Code CLI on this Mac (its own login, no API key). Voice: browser Hindi voice,
# or ElevenLabs if backend/.env.eleven has an uncommented key. Data: backend/bolkhata.db (local SQLite).
# Usage: scripts/demo.sh    (Ctrl-C stops everything)
set -euo pipefail
cd "$(dirname "$0")/.."
PORT=${PORT:-8020}

command -v claude >/dev/null || { echo "claude CLI not found (needed to read photos)"; exit 1; }
command -v cloudflared >/dev/null || { echo "cloudflared not found: brew install cloudflared"; exit 1; }

echo "› Building the app…"
(cd frontend && npm run build >/dev/null)
echo "› Python packages…"
backend/.venv/bin/pip -q install -r backend/requirements.txt

set -a
for f in backend/.env.eleven backend/.env.sarvam; do [ -f "$f" ] && . "$f"; done  # commented-out keys stay off
set +a
export SERVE_FRONTEND="$PWD/frontend/dist" SCAN_VIA_CLAUDE_CLI=1
unset DATABASE_URL POSTGRES_URL  # never touch the production database from a demo

cleanup() { kill "${API:-}" "${TUN:-}" 2>/dev/null || true; }
trap cleanup EXIT INT TERM

echo "› Starting the app on http://localhost:$PORT"
(cd backend && .venv/bin/uvicorn main:app --port "$PORT" >/tmp/bolkhata-demo-api.log 2>&1) & API=$!
for _ in $(seq 30); do curl -sf "localhost:$PORT/api/health" >/dev/null && break; sleep 0.5; done
curl -sf "localhost:$PORT/api/health" >/dev/null || { echo "app did not start, see /tmp/bolkhata-demo-api.log"; exit 1; }

echo "› Opening the tunnel…"
cloudflared tunnel --no-autoupdate --url "http://localhost:$PORT" >/tmp/bolkhata-demo-tunnel.log 2>&1 & TUN=$!
for _ in $(seq 60); do URL=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' /tmp/bolkhata-demo-tunnel.log | head -1 || true); [ -n "$URL" ] && break; sleep 0.5; done
[ -n "${URL:-}" ] || { echo "tunnel did not start, see /tmp/bolkhata-demo-tunnel.log"; exit 1; }

echo
echo "  ✅ BolKhata demo is live:  $URL"
echo "     Open it in Chrome (phone or laptop), allow the microphone. Ctrl-C here to stop."
echo
wait "$API"
