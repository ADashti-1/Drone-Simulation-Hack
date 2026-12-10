#!/usr/bin/env bash
set -euo pipefail

# Single-command launcher for DroneSim:
#   1. Starts the Full HD MuJoCo Python backend (0.0.0.0:<port>, 1920x1080 default, up to 2560x1440)
#   2. Opens a public Cloudflare HTTPS/WSS tunnel to the backend
#   3. Updates Firebase Hosting (https://dronesim-flight-lab.web.app) to point to the live tunnel
#   4. Cleanly stops both processes on Ctrl+C

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="${HOME}/.local/bin:${PATH}"

PORT="${DRONESIM_PORT:-8080}"
FPS="${DRONESIM_FPS:-20}"
RENDER_WIDTH="${DRONESIM_RENDER_WIDTH:-1920}"
RENDER_HEIGHT="${DRONESIM_RENDER_HEIGHT:-1080}"
JPEG_QUALITY="${DRONESIM_JPEG_QUALITY:-90}"
HOST_PASSWORD="${DRONESIM_HOST_PASSWORD:-}"
LOCAL_ONLY=0
SKIP_FIREBASE=0

usage() {
  cat <<'EOF'
Usage: ./launch.sh [options]

Starts the local Full HD MuJoCo backend, opens a public Cloudflare HTTPS/WSS tunnel,
and automatically updates Firebase Hosting so https://dronesim-flight-lab.web.app
connects from anywhere.

Options:
  --port <port>           Backend port (default: 8080)
  --fps <fps>             Max broadcast FPS (default: 20)
  --res <preset>          Default stream preset: 540p, 720p, 1080p, 1440p (default: 1080p)
  --host-password <pass>  Host admin password (or set DRONESIM_HOST_PASSWORD)
  --local-only            Run backend locally without Cloudflare tunnel or Firebase deploy
  --no-deploy             Run backend + tunnel, but skip firebase deploy
  -h, --help              Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port) PORT="$2"; shift 2 ;;
    --fps) FPS="$2"; shift 2 ;;
    --res)
      case "$2" in
        540p) RENDER_WIDTH=960; RENDER_HEIGHT=540; JPEG_QUALITY=82 ;;
        720p) RENDER_WIDTH=1280; RENDER_HEIGHT=720; JPEG_QUALITY=86 ;;
        1080p) RENDER_WIDTH=1920; RENDER_HEIGHT=1080; JPEG_QUALITY=90 ;;
        1440p) RENDER_WIDTH=2560; RENDER_HEIGHT=1440; JPEG_QUALITY=90 ;;
        *) echo "Unknown --res preset '$2' (expected 540p, 720p, 1080p, or 1440p)" >&2; exit 1 ;;
      esac
      shift 2 ;;
    --host-password) HOST_PASSWORD="$2"; shift 2 ;;
    --local-only) LOCAL_ONLY=1; shift ;;
    --no-deploy) SKIP_FIREBASE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

PYTHON_BIN="${ROOT_DIR}/.venv/bin/python"
if [[ ! -x "${PYTHON_BIN}" ]]; then
  PYTHON_BIN="$(command -v python3 || true)"
fi
if [[ -z "${PYTHON_BIN}" ]]; then
  echo "Error: Python 3 not found. Create .venv and run: pip install -r requirements.txt" >&2
  exit 1
fi

if [[ -z "${HOST_PASSWORD}" ]]; then
  HOST_PASSWORD="$("${PYTHON_BIN}" -c "import secrets, string; a=string.ascii_letters+string.digits; print(''.join(secrets.choice(a) for _ in range(16)))")"
fi

if [[ "${LOCAL_ONLY}" -eq 0 ]]; then
  CLOUDFLARED_BIN="$(command -v cloudflared || true)"
  if [[ -z "${CLOUDFLARED_BIN}" ]]; then
    echo "Error: cloudflared not found in PATH or ~/.local/bin." >&2
    echo "Run with --local-only, or install cloudflared from https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/" >&2
    exit 1
  fi
  if [[ "${SKIP_FIREBASE}" -eq 0 ]] && ! command -v firebase >/dev/null 2>&1; then
    echo "Warning: firebase CLI not found — running tunnel without updating Firebase Hosting." >&2
    SKIP_FIREBASE=1
  fi
fi

SERVER_LOG="$(mktemp -t dronesim-server-XXXXXX.log)"
TUNNEL_LOG="$(mktemp -t dronesim-tunnel-XXXXXX.log)"
SERVER_PID=""
TUNNEL_PID=""

cleanup() {
  trap - EXIT INT TERM
  echo ""
  echo "Shutting down DroneSim..."
  if [[ -n "${TUNNEL_PID}" ]] && kill -0 "${TUNNEL_PID}" 2>/dev/null; then
    kill "${TUNNEL_PID}" 2>/dev/null || true
    wait "${TUNNEL_PID}" 2>/dev/null || true
  fi
  if [[ -n "${SERVER_PID}" ]] && kill -0 "${SERVER_PID}" 2>/dev/null; then
    kill "${SERVER_PID}" 2>/dev/null || true
    wait "${SERVER_PID}" 2>/dev/null || true
  fi
  rm -f "${SERVER_LOG}" "${TUNNEL_LOG}"
  echo "Stopped cleanly."
}
trap cleanup EXIT INT TERM

# Check if the target port is already bound before spawning background processes
if "${PYTHON_BIN}" -c "import socket, sys; s=socket.socket(); s.settimeout(0.5); rc=s.connect_ex(('127.0.0.1', int(sys.argv[1]))); s.close(); sys.exit(0 if rc == 0 else 1)" "${PORT}" 2>/dev/null; then
  echo "Error: Port ${PORT} is already in use." >&2
  echo "Stop the existing server first, or run: ./launch.sh --port $((PORT + 1))" >&2
  exit 1
fi

# 1. Start the Full HD MuJoCo server
echo "[1/3] Starting DroneSim Full HD backend on 0.0.0.0:${PORT} (${RENDER_WIDTH}x${RENDER_HEIGHT} q=${JPEG_QUALITY} @ ${FPS} FPS)..."
cd "${ROOT_DIR}"
MUJOCO_GL="${MUJOCO_GL:-egl}" \
DRONESIM_HOST_PASSWORD="${HOST_PASSWORD}" \
"${PYTHON_BIN}" "${ROOT_DIR}/run_server.py" \
  --host 0.0.0.0 \
  --port "${PORT}" \
  --trust-proxy \
  --fps "${FPS}" \
  --render-width "${RENDER_WIDTH}" \
  --render-height "${RENDER_HEIGHT}" \
  --jpeg-quality "${JPEG_QUALITY}" \
  >"${SERVER_LOG}" 2>&1 &
SERVER_PID=$!

# Wait for backend health check
READY=0
for _ in $(seq 1 40); do
  if ! kill -0 "${SERVER_PID}" 2>/dev/null; then
    echo "Error: DroneSim backend exited unexpectedly. Log:" >&2
    cat "${SERVER_LOG}" >&2
    exit 1
  fi
  if curl -fsS --max-time 2 "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 0.5
done

if [[ "${READY}" -ne 1 ]]; then
  echo "Error: Backend did not become healthy on port ${PORT}. Log:" >&2
  cat "${SERVER_LOG}" >&2
  exit 1
fi
echo "      Backend ready at http://127.0.0.1:${PORT}"

if [[ "${LOCAL_ONLY}" -eq 1 ]]; then
  echo ""
  echo "============================================================"
  echo " DroneSim Local Mode Active"
  echo " Local URL : http://127.0.0.1:${PORT}"
  echo " Host Auth : host / ${HOST_PASSWORD}"
  echo "============================================================"
  echo "Press Ctrl+C to stop."
  wait "${SERVER_PID}"
  exit 0
fi

# 2. Start Cloudflare Quick Tunnel
echo "[2/3] Opening public Cloudflare HTTPS/WSS tunnel..."
"${CLOUDFLARED_BIN}" tunnel --no-autoupdate --url "http://127.0.0.1:${PORT}" >"${TUNNEL_LOG}" 2>&1 &
TUNNEL_PID=$!

TUNNEL_URL=""
for _ in $(seq 1 60); do
  if ! kill -0 "${TUNNEL_PID}" 2>/dev/null; then
    echo "Error: cloudflared exited unexpectedly. Log:" >&2
    cat "${TUNNEL_LOG}" >&2
    exit 1
  fi
  TUNNEL_URL="$(grep -Eo 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' "${TUNNEL_LOG}" | head -n 1 || true)"
  if [[ -n "${TUNNEL_URL}" ]]; then
    break
  fi
  sleep 0.5
done

if [[ -z "${TUNNEL_URL}" ]]; then
  echo "Error: Timed out waiting for Cloudflare Tunnel URL. Log:" >&2
  cat "${TUNNEL_LOG}" >&2
  exit 1
fi

# Wait briefly for DNS/edge propagation so remote users connect on first try
for _ in $(seq 1 20); do
  if curl -fsS --max-time 3 "${TUNNEL_URL}/api/health" >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done
echo "      Public tunnel live at ${TUNNEL_URL}"

# 3. Update Firebase Hosting so the hosted PWA points directly at the live tunnel
FIREBASE_URL=""
if [[ "${SKIP_FIREBASE}" -eq 0 ]]; then
  echo "[3/3] Updating Firebase Hosting to point to ${TUNNEL_URL}..."
  "${ROOT_DIR}/scripts/deploy_firebase.sh" "${TUNNEL_URL}"
  if [[ -f "${ROOT_DIR}/.firebaserc" ]]; then
    PROJ_ID="$("${PYTHON_BIN}" -c "import json; print(json.load(open('${ROOT_DIR}/.firebaserc')).get('projects',{}).get('default',''))" 2>/dev/null || true)"
    if [[ -n "${PROJ_ID}" ]]; then
      FIREBASE_URL="https://${PROJ_ID}.web.app"
    fi
  fi
else
  echo "[3/3] Skipped Firebase deploy (--no-deploy)."
fi

echo ""
echo "============================================================"
echo " DroneSim Live Web App Ready"
if [[ -n "${FIREBASE_URL}" ]]; then
  echo " Web App (PWA) : ${FIREBASE_URL}"
fi
echo " Direct Tunnel : ${TUNNEL_URL}"
echo " Local URL     : http://127.0.0.1:${PORT}"
echo " Host Login    : host / ${HOST_PASSWORD}"
echo "============================================================"
echo "Keep this window open while serving remote users. Press Ctrl+C to stop both."

# Stay running until either the server or the tunnel exits
while kill -0 "${SERVER_PID}" 2>/dev/null && kill -0 "${TUNNEL_PID}" 2>/dev/null; do
  sleep 2
done

echo "One of the background processes stopped unexpectedly. Recent logs:" >&2
tail -n 20 "${SERVER_LOG}" >&2 || true
tail -n 20 "${TUNNEL_LOG}" >&2 || true
exit 1
