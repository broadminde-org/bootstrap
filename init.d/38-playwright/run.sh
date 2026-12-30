#!/usr/bin/env bash
set -euo pipefail
STEP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/common.sh
. "$STEP_DIR/../lib/common.sh"
# shellcheck source=../lib/conf.sh
. "$STEP_DIR/../lib/conf.sh"
validate_capabilities "$_DEFAULT_CONF"
load_conf
validate_playwright_versions "$_DEFAULT_CONF"
if ! step_requires_caps "$STEP_DIR"; then
  echo 'Skipping shared Playwright (playwright disabled).'
  exit 0
fi
exec /usr/bin/python3 -I "$STEP_DIR/playwright.py" apply \
  --playwright "$(get_pinned_version playwright latest)" \
  --mcp "$(get_pinned_version playwright_mcp latest)"
