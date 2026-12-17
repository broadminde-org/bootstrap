#!/usr/bin/env bash
# 50-vite.sh — Start/stop Vite dev server via PM2
set -euo pipefail
# shellcheck disable=SC1091
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

# pm2 is only needed when there IS a frontend — Go-only projects must
# not be aborted by a missing pm2 (check after the has_frontend skip).
PM2_NAME="${DETECTED_APP}-vite"

case "${1:-up}" in
  up)
    if ! has_frontend; then
      log_skip "No frontend found (${FRONTEND_DIR}/package.json)"
      exit 0
    fi

    if ! command -v pm2 &>/dev/null; then
      log_skip "pm2 not found — skipping Vite dev server (install: npm install -g pm2)"
      exit 0
    fi

    rm -f "${FRONTEND_PORT_FILE}"
    startup_pending=1
    cleanup_startup() {
      local result=$?
      if [[ "$startup_pending" -eq 1 ]]; then
        pm2 delete --silent "$PM2_NAME" 2>/dev/null || true
        rm -f "${FRONTEND_PORT_FILE}"
      fi
      return "$result"
    }
    trap cleanup_startup EXIT
    pm2 delete --silent "$PM2_NAME" 2>/dev/null || true

    if [[ ! -d "${FRONTEND_DIR}/node_modules" ]]; then
      log "Installing frontend dependencies..."
      npm --prefix "${FRONTEND_DIR}" install
    fi

    rotate_log "${DEV_DIR}/vite.log"

    # JSON and an argument array preserve paths/configuration without JS interpolation.
    node - "${DEV_DIR}/ecosystem.config.json" "$PM2_NAME" "$FRONTEND_DIR" \
      "${FRONTEND_DEV_HOST:-::}" "$PROJECT_DIR" "$BACKEND_PORT" "$DEV_DIR" <<'JS'
const fs = require('node:fs');
const [output, name, frontend, host, cwd, backendPort, devDir] = process.argv.slice(2);
const args = ['--prefix', frontend, 'run', 'dev', '--', '--host', host];
const env = {
  VITE_BACKEND_PORT: backendPort,
  FRONTEND_HMR_HOST: process.env.FRONTEND_HMR_HOST ?? '',
  FRONTEND_HMR_PROTOCOL: process.env.FRONTEND_HMR_PROTOCOL ?? '',
  FRONTEND_HMR_CLIENT_PORT: process.env.FRONTEND_HMR_CLIENT_PORT ?? '',
};
if (process.env.FRONTEND_PORT) args.push('--port', process.env.FRONTEND_PORT, '--strictPort');
if (['1', 'true'].includes(process.env.DEV_PRIVATE_MODE)) {
  Object.assign(env, {
    FRONTEND_PORT: process.env.FRONTEND_PORT,
    PRIVATE_DEV_HOSTNAME: process.env.DEV_PRIVATE_HOSTNAME,
    BIND_ADDRESS: host,
    HMR_PROTOCOL: process.env.DEV_HMR_PROTOCOL,
    HMR_CLIENT_PORT: process.env.DEV_HMR_CLIENT_PORT,
    DEV_HMR_HOST: process.env.DEV_HMR_HOST,
    DEV_HMR_PROTOCOL: process.env.DEV_HMR_PROTOCOL,
    DEV_HMR_CLIENT_PORT: process.env.DEV_HMR_CLIENT_PORT,
  });
}
fs.writeFileSync(output, JSON.stringify({ apps: [{
  name, script: 'npm', args,
  cwd, env,
  out_file: `${devDir}/vite.log`, error_file: `${devDir}/vite.log`,
  merge_logs: true, autorestart: false, watch: false,
}] }));
JS

    pm2 start "${DEV_DIR}/ecosystem.config.json"

    # Bounded discovery works without GNU timeout and recognizes explicit binds.
    # Legacy mode still discovers Vite's chosen port; this is not private readiness.
    vite_port=""
    for ((attempt=0; attempt<30; attempt++)); do
      vite_port="$(node - "${DEV_DIR}/vite.log" "${FRONTEND_DEV_HOST:-::}" <<'JS'
const fs = require('node:fs');
const [file, bind] = process.argv.slice(2);
let text = '';
try { text = fs.readFileSync(file, 'utf8'); } catch (error) {
  if (error.code !== 'ENOENT') throw error;
}
for (const match of text.matchAll(/https?:\/\/(?:\[[^\]]+\]|[^\s/:]+):[0-9]+/g)) {
  const url = new URL(match[0]);
  if (['localhost', '127.0.0.1', '[::1]', bind, `[${bind}]`].includes(url.hostname)) {
    process.stdout.write(url.port); break;
  }
}
JS
      )"
      [[ -n "$vite_port" ]] && break
      sleep 1
    done
    if [[ -z "${vite_port:-}" || ! "$vite_port" =~ ^[0-9]+$ ]]; then
      fail "Vite did not announce a port within 30s — see ${DEV_DIR}/vite.log"
      exit 1
    fi
    if [[ -n "${FRONTEND_PORT:-}" && "$vite_port" != "$FRONTEND_PORT" ]]; then
      fail "Vite did not bind configured port ${FRONTEND_PORT} — see ${DEV_DIR}/vite.log"
      exit 1
    fi
    if [[ "${DEV_PRIVATE_MODE:-}" == "1" || "${DEV_PRIVATE_MODE:-}" == "true" ]]; then
      [[ "$vite_port" == "$FRONTEND_PORT" ]] || { fail "Private Vite port changed; refusing readiness"; exit 1; }
      node "$(dirname "${BASH_SOURCE[0]}")/private-preflight.mjs" "$PROJECT_DIR"
    fi
    # TCP readiness only — /healthz is an ee-specific shared-package route.
    probe_host="${FRONTEND_DEV_HOST:-localhost}"
    [[ "$probe_host" == "::" || "$probe_host" == "0.0.0.0" ]] && probe_host=localhost
    wait_for_port "$vite_port" "$probe_host" 30 "Vite dev server"
    pm2_pid="$(pm2 pid "$PM2_NAME")"
    if ! [[ "$pm2_pid" =~ ^[0-9]+$ && "$pm2_pid" -gt 0 ]] || ! kill -0 "$pm2_pid"; then
      fail "Vite PM2 process is not running after readiness"; exit 1;
    fi
    echo "$vite_port" > "${FRONTEND_PORT_FILE}.new"
    mv "${FRONTEND_PORT_FILE}.new" "${FRONTEND_PORT_FILE}"
    export FRONTEND_PORT="$vite_port"
    startup_pending=0
    ;;

  down)
    log "Stopping Vite dev server..."
    pm2 delete --silent "$PM2_NAME" 2>/dev/null || true
    rm -f "${FRONTEND_PORT_FILE:-}"
    ok "Vite stopped"
    ;;
esac
