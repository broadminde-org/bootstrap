#!/usr/bin/env bash
# 40-air.sh — Start/stop Go backend with air
set -euo pipefail
# shellcheck disable=SC1091
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

case "${1:-up}" in
  up)
    if has_custom_backend; then
      log_skip "DEV_BACKEND_CMD takes precedence over Air"
      exit 0
    fi
    if ! has_air; then
      log_skip "No .air.toml found"
      exit 0
    fi

    command -v air >/dev/null 2>&1 || { fail "air not found; install user step 25-go or set DEV_BACKEND_CMD"; exit 1; }
    kill_pid "${DEV_DIR}/backend.pid" "old backend"
    rotate_log "${DEV_DIR}/backend.log"

    # Root .air.toml wins; otherwise use backend/ (backend/.air.toml).
    backend_dir="${PROJECT_DIR}"
    if [[ ! -f "${PROJECT_DIR}/.air.toml" ]]; then
      backend_dir="${PROJECT_DIR}/backend"
    fi

    log "Starting Go backend (air)..."
    launch_backend "$backend_dir" "${DEV_DIR}/backend.pid" "${DEV_DIR}/backend.log" air
    go_pid=$(cat "${DEV_DIR}/backend.pid" 2>/dev/null || echo "")

    # Auto-port (LISTEN_ADDR unset or *:0): wait for the Go binary to write
    # the port file. Pinned port: derive it from LISTEN_ADDR.
    if [[ -z "${LISTEN_ADDR:-}" || "${LISTEN_ADDR}" == *:0 ]]; then
      for _ in $(seq 1 30); do
        if [[ -f "${BACKEND_PORT_FILE}" ]]; then
          BACKEND_PORT="$(cat "${BACKEND_PORT_FILE}")"
          export BACKEND_PORT
          break
        fi
        if [[ -n "$go_pid" ]] && ! kill -0 "$go_pid" 2>/dev/null; then
          fail "Backend exited before writing port file — see ${DEV_DIR}/backend.log"
          exit 1
        fi
        sleep 0.5
      done
      if [[ ! -f "${BACKEND_PORT_FILE}" || -z "${BACKEND_PORT:-}" ]]; then
        fail "Backend did not write port file at ${BACKEND_PORT_FILE}"
        exit 1
      fi
      ok "Backend bound to auto-assigned :${BACKEND_PORT}"
    else
      export BACKEND_PORT="${LISTEN_ADDR##*:}"
      # Record the pinned port so `dev` status and `down` resolve it the
      # same way as the auto-port path.
      echo "$BACKEND_PORT" > "${BACKEND_PORT_FILE}"
    fi

    wait_for_healthz "$BACKEND_PORT" "$go_pid" 60 "Go backend" "${DEV_HEALTH_PATH:-/healthz}"
    ;;

  down)
    log "Stopping backend..."
    backend_down "${DEV_DIR}/backend.pid" "${BACKEND_PORT_FILE:-}" "${BACKEND_PORT:-}"
    ok "Backend stopped"
    ;;
esac
