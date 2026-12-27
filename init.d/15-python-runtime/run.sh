#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
# shellcheck source=../lib/common.sh
. "$(dirname "${BASH_SOURCE[0]}")/../lib/common.sh"
# shellcheck disable=SC1091
# shellcheck source=../lib/conf.sh
. "$(dirname "${BASH_SOURCE[0]}")/../lib/conf.sh"
load_conf
if ! cap_enabled omnigent; then
  echo "15-python-runtime: omnigent disabled; skipping."
  exit 0
fi
uv_request="${EE_UV_VERSION:-$(get_pinned_version uv latest)}"
python_request="${EE_PYTHON_VERSION:-$(get_pinned_version python latest)}"
exec /usr/bin/python3 -I "$(dirname "${BASH_SOURCE[0]}")/install.py" \
  --root /opt/bootstrap/runtimes \
  --uv-request "$uv_request" --python-request "$python_request"
