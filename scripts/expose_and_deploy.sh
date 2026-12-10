#!/usr/bin/env bash
set -euo pipefail

# One-command launcher: starts a Cloudflare Quick Tunnel to the local MuJoCo backend
# and updates Firebase Hosting (dist-web/app-config.json) so your *.web.app PWA connects automatically.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCAL_URL="${1:-http://127.0.0.1:8080}"
CLOUDFLARED_BIN="${CLOUDFLARED_BIN:-$(command -v cloudflared || echo "${HOME}/.local/bin/cloudflared")}"

if [[ ! -x "${CLOUDFLARED_BIN}" ]]; then
  echo "cloudflared not found. Install it from https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/" >&2
  exit 1
fi

LOG_FILE="$(mktemp -t dronesim-tunnel-XXXXXX.log)"
trap 'kill "${TUNNEL_PID:-}" 2>/dev/null || true; rm -f "${LOG_FILE}"' EXIT

echo "Starting Cloudflare Quick Tunnel -> ${LOCAL_URL} ..."
"${CLOUDFLARED_BIN}" tunnel --no-autoupdate --url "${LOCAL_URL}" >"${LOG_FILE}" 2>&1 &
TUNNEL_PID=$!

TUNNEL_URL=""
for _ in $(seq 1 40); do
  TUNNEL_URL="$(grep -Eo 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' "${LOG_FILE}" | head -n 1 || true)"
  if [[ -n "${TUNNEL_URL}" ]]; then
    break
  fi
  sleep 0.5
done

if [[ -z "${TUNNEL_URL}" ]]; then
  echo "Timed out waiting for Cloudflare Tunnel URL. Log:" >&2
  cat "${LOG_FILE}" >&2
  exit 1
fi

echo "Public backend tunnel active: ${TUNNEL_URL}"
"${ROOT_DIR}/scripts/deploy_firebase.sh" "${TUNNEL_URL}"
echo ""
echo "DroneSim Firebase PWA is now wired to ${TUNNEL_URL}."
echo "Keep this terminal open while serving remote users (Ctrl+C to stop tunnel)."
wait "${TUNNEL_PID}"
