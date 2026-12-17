#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
python3 "$ROOT/init.d/60-caddy/context.py" --home "$HOME" --hostname "$(hostname)" \
  --running 0 --install --source-root "$ROOT" >/dev/null
