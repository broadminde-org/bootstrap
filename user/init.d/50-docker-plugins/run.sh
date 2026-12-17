#!/usr/bin/env bash
set -euo pipefail
STEP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/common.sh
source "$STEP_DIR/../lib/common.sh"
# shellcheck source=../lib/os.sh
source "$STEP_DIR/../lib/os.sh"
is_darwin || { printf 'Docker plugin configuration is Homebrew/macOS-only; Linux unchanged.\n'; exit 0; }
command -v brew >/dev/null || { printf 'ERROR: Run root Docker provisioning first.\n' >&2; exit 1; }
prefix="$(brew --prefix)"
[[ "$prefix" == /* && -d "$prefix" ]] || exit 1
plugins="$prefix/lib/docker/cli-plugins"
[[ -x "$plugins/docker-compose" ]] || { printf 'ERROR: Homebrew Compose plugin missing; run root step 50-docker.\n' >&2; exit 1; }
python3 "$STEP_DIR/configure.py" "$plugins"
