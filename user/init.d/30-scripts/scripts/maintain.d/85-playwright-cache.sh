#!/usr/bin/env bash
# @tier 3
# @sudo false
# @summary Remove Playwright browser binaries from user cache
#
# Removes $REAL_HOME/.cache/ms-playwright/ only.
# Does NOT touch system-level Playwright installs.
set -uo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/../lib/maintain-common.sh"

CACHE_DIR="$REAL_HOME/.cache/ms-playwright"

# Refuse redirected homes and ancestors before even inspecting cache contents.
if [[ $EUID -eq 0 || "$REAL_HOME" != /* || "$REAL_HOME" == / ||
      "$REAL_HOME" == /opt || "$REAL_HOME" == /opt/* ]] ||
   [[ "$(realpath -ms -- "$REAL_HOME")" != "$REAL_HOME" ]]; then
  log_err "refusing unsafe Playwright cache home"
  exit 1
fi

ancestor="$CACHE_DIR"
while [[ "$ancestor" != / ]]; do
  if [[ -L "$ancestor" || ( -e "$ancestor" && ! -d "$ancestor" ) ]]; then
    log_err "refusing unsafe Playwright cache ancestor: $ancestor"
    exit 1
  fi
  ancestor="${ancestor%/*}"
  [[ -n "$ancestor" ]] || ancestor=/
done
if [[ ! -d "$REAL_HOME" || ! -O "$REAL_HOME" ]] ||
   [[ -d "$REAL_HOME/.cache" && ! -O "$REAL_HOME/.cache" ]] ||
   [[ -d "$CACHE_DIR" && ! -O "$CACHE_DIR" ]]; then
  log_err "refusing Playwright cache outside user-owned directories"
  exit 1
fi

if [[ ! -d "$CACHE_DIR" ]]; then
  log_skip "Playwright cache directory not found at $CACHE_DIR"
  exit 0
fi

size_before="$(human_size "$CACHE_DIR")"
log_info "removing Playwright browser cache (${size_before}) from $CACHE_DIR"
log_warn "Project-local browser installs may need 'npx playwright install'; shared bootstrap wrappers need no user-cache restoration"
run_cmd rm -rf -- "$CACHE_DIR"

if [[ "${DRY_RUN:-0}" == "1" ]]; then
  : # post-state check is meaningless in dry-run — nothing was removed
elif [[ ! -d "$CACHE_DIR" ]]; then
  log_ok "removed Playwright browser cache (freed ${size_before})"
else
  log_err "failed to remove Playwright browser cache"
  exit 1
fi
