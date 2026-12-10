#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_URL="${1:-${DRONESIM_BACKEND_URL:-}}"

if [[ -z "${BACKEND_URL}" ]]; then
  echo "Usage: $0 <https://your-backend-url>" >&2
  echo "Example: $0 https://dronesim-backend-xxxx.run.app" >&2
  exit 1
fi

python3 "${ROOT_DIR}/scripts/prepare_firebase_dist.py" --backend "${BACKEND_URL}"
cd "${ROOT_DIR}"
firebase deploy --only hosting
