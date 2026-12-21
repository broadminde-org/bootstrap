#!/usr/bin/env bash
# Resolve the single root-owned Caddy log without inspecting deploy-user HOME.
# An explicit CADDY_LOG_PATH overrides the host infra default.
resolve_caddy_log() {
  local __out="$1"
  local resolved="${CADDY_LOG_PATH:-/opt/infra/caddy/logs/access.log}"
  if [[ "$resolved" != /* || "$resolved" == *$'\n'* || "$resolved" == *$'\r'* ]]; then
    echo "ERROR: CADDY_LOG_PATH must be an absolute single-line path" >&2
    return 1
  fi
  printf -v "$__out" '%s' "$resolved"
}
