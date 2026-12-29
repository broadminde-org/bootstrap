#!/usr/bin/env bash
set -euo pipefail

STEP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/common.sh
. "$STEP_DIR/../lib/common.sh"
# shellcheck source=../lib/conf.sh
. "$STEP_DIR/../lib/conf.sh"
validate_capabilities "$_DEFAULT_CONF"
load_conf
validate_node_consumers
if ! cap_enabled playwright && ! cap_enabled omnigent; then
  echo "Skipping shared Node runtime (playwright and omnigent disabled)."
  exit 0
fi
node_request="${EE_NODE_VERSION:-$(get_pinned_version node latest)}"
exec /usr/bin/python3 "$STEP_DIR/provision_node.py" --request "$node_request"
