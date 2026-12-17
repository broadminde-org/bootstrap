#!/usr/bin/env bash
# shellcheck disable=SC1091
set -euo pipefail
scripts="$(cd "$(dirname "$0")/../scripts" && pwd)"
scratch_root="${DEV_TEST_SCRATCH_ROOT:-${TMPDIR:-/tmp}}"
scratch_root=$(cd "$scratch_root" && pwd -P)
scratch=$(mktemp -d "$scratch_root/dev-runtime.XXXXXX")
cleanup() {
  if [[ -f "$scratch/project with spaces/.dev/backend.pid" ]]; then
    source "$scripts/dev.d/common.sh"
    kill_pid "$scratch/project with spaces/.dev/backend.pid" fixture || true
  fi
  [[ -z "${sentinel:-}" ]] || kill "$sentinel" 2>/dev/null || true
  [[ -z "${resistant:-}" ]] || kill -9 "$resistant" 2>/dev/null || true
  rm -rf "$scratch"
}
trap cleanup EXIT
mkdir -p "$scratch/bin" "$scratch/home" "$scratch/project with spaces/.dev" "$scratch/copied/dev.d"
cp "$scripts/dev" "$scratch/copied/dev"
cp "$scripts/dev.d/"* "$scratch/copied/dev.d/"
if [[ "${1:-}" == --baseline ]]; then
  repo=$(git -C "$scripts" rev-parse --show-toplevel)
  for file in dev dev.d/common.sh dev.d/10-infra.sh dev.d/40-air.sh; do
    git -C "$repo" show "HEAD:user/init.d/30-scripts/scripts/$file" > "$scratch/copied/$file"
  done
fi
scripts="$scratch/copied"
export PROJECT_DIR="$scratch/project with spaces" DEV_DIR="$scratch/project with spaces/.dev"
export HOME="$scratch/home" PATH="$scratch/bin:$PATH" CALLS="$scratch/calls"
export BACKEND_PORT_FILE="$DEV_DIR/backend.port" FRONTEND_PORT_FILE="$DEV_DIR/frontend.port"
export FRONTEND_DIR="$PROJECT_DIR/frontend" LISTEN_ADDR=:0 DETECTED_APP=fixture
cat > "$scratch/bin/docker" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$CALLS"
case "$*" in
  'compose version') exit "${PLUGIN_FAIL:-0}" ;;
  'context show') printf '%s\n' "${CONTEXT:-colima}" ;;
  'info') exit "${DAEMON_FAIL:-0}" ;;
esac
EOF
cat > "$scratch/bin/lsof" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$CALLS"
EOF
cat > "$scratch/bin/curl" <<'EOF'
#!/usr/bin/env bash
exit "${CURL_FAIL:-0}"
EOF
cat > "$scratch/bin/pm2" <<'EOF'
#!/usr/bin/env bash
printf 'pm2:%s\n' "$*" >> "$CALLS"
exit 0
EOF
cat > "$scratch/bin/air" <<'EOF'
#!/usr/bin/env bash
printf 'air:%s\n' "$PWD" >> "$CALLS"
printf '43123\n' > "$BACKEND_PORT_FILE"
sleep 90 &
printf '%s\n' "$!" > "$DEV_DIR/child.pid"
wait
EOF
cat > "$scratch/bin/uv" <<'EOF'
#!/usr/bin/env bash
printf 'uv:%s:%s\n' "$PWD" "$*" >> "$CALLS"
printf 'INFO: Uvicorn running on http://127.0.0.1:43124 (Press CTRL+C to quit)\n'
sleep 90 &
printf '%s\n' "$!" > "$DEV_DIR/child.pid"
wait
EOF
chmod +x "$scratch/bin/"*
source "$scripts/dev.d/common.sh"
if [[ "${1:-}" == --supervisor-baseline ]]; then
  sleep 90 & sentinel=$!
  launch_backend "$PROJECT_DIR" "$DEV_DIR/backend.pid" "$DEV_DIR/backend.log" bash -c '
    trap "exit 0" TERM
    bash -c '\''trap "" TERM; echo "$BASHPID" > "$DEV_DIR/resistant.pid"; while :; do sleep 1; done'\'' &
    wait
  '
  for ((i=0; i<100; i++)); do [[ ! -s "$DEV_DIR/resistant.pid" ]] || break; sleep 0.02; done
  resistant=$(< "$DEV_DIR/resistant.pid")
  kill_pid "$DEV_DIR/backend.pid" baseline || true
  kill -0 "$resistant"
  kill -0 "$sentinel"
  printf 'REPRO: TERM-exiting leader leaves TERM-resistant descendant alive\n'
  exit 0
fi
touch "$PROJECT_DIR/docker-compose.yml" "$PROJECT_DIR/.air.toml"
if [[ "${1:-}" == --baseline ]]; then
  own_port_pids 43123 >/dev/null
  if ! grep -q -- '-iTCP:43123' "$CALLS"; then printf 'REPRO: lsof lacks TCP selector\n'; fi
  DEV_INFRA_SERVICES=db bash "$scripts/dev.d/10-infra.sh" down >/dev/null
  if grep -q -- 'down --remove-orphans' "$CALLS"; then printf 'REPRO: down removes project-wide resources\n'; fi
  printf 'Uvicorn running on http://127.0.0.1:43124\n' > "$DEV_DIR/backend.log"
  if ! grep -m1 -oP 'Uvicorn running on http://\S+:\K\d+' "$DEV_DIR/backend.log" 2>/dev/null; then printf 'REPRO: BSD grep rejects Python port parsing\n'; fi
  if ! command -v setsid >/dev/null; then printf 'REPRO: backend launcher requires absent setsid\n'; fi
  if ! grep -q 'has_custom_backend' "$scripts/dev.d/40-air.sh"; then printf 'REPRO: Air does not yield to custom backend\n'; fi
  exit 0
fi
# Synthetic recycled group leaders: ps and signals are fixture-local functions.
(
  pidfile="$DEV_DIR/identity.pid"
  # shellcheck disable=SC2329 # Invoked indirectly by production helpers.
  ps() {
    if [[ "$2" == pgid= ]]; then
      if [[ "$4" == 424242 ]]; then printf '424242\n'; else printf '999\n'; fi
    elif [[ "$2" == lstart= && "$4" == 424242 ]]; then
      [[ ! -e "$scratch/identity-gone" ]] || return 1
      if [[ -e "$scratch/identity-changed" ]]; then
        printf 'Sun Dec 13 23:31:00 2026\n'
      else
        printf '%s\n' "${LIVE_START:-Sun Dec 13 23:30:00 2026}"
      fi
    else
      return 1
    fi
  }
  # shellcheck disable=SC2329 # Invoked indirectly by production helpers.
  kill() {
    printf '%s\n' "$*" >> "$scratch/signals"
    if [[ "$1" == -0 ]]; then
      # Null-signal probe: the group answers unless marked fully absent.
      [[ ! -e "$scratch/group-absent" ]]
      return
    fi
    if [[ "$receipt" == changed ]]; then
      touch "$scratch/identity-changed"
    elif [[ "$1" == -9 ]]; then
      [[ "$receipt" != kill-failed ]] || return 23
      [[ "$receipt" == still-alive ]] || touch "$scratch/identity-gone"
    fi
  }
  # shellcheck disable=SC2329 # Keep synthetic escalation immediate.
  sleep() { :; }
  for receipt in recycled missing invalid vanished stale valid changed kill-failed still-alive; do
    rm -f "$scratch/identity-gone" "$scratch/identity-changed" "$scratch/group-absent" "$pidfile.start"
    : > "$scratch/signals"
    printf '424242\n' > "$pidfile"
    printf '424242\n' > "$pidfile.pgid"
    case "$receipt" in
      recycled) printf 'Sun Dec 13 22:30:00 2026\n' > "$pidfile.start" ;;
      missing) ;;
      invalid) printf 'invalid\n' > "$pidfile.start" ;;
      vanished) printf 'Sun Dec 13 23:30:00 2026\n' > "$pidfile.start"; touch "$scratch/identity-gone" ;;
      stale) printf 'Sun Dec 13 23:30:00 2026\n' > "$pidfile.start"; touch "$scratch/identity-gone" "$scratch/group-absent" ;;
      valid|changed|kill-failed|still-alive) printf 'Sun Dec 13 23:30:00 2026\n' > "$pidfile.start" ;;
    esac
    if [[ "$receipt" == valid ]]; then
      kill_pid "$pidfile" "$receipt"
      [[ "$(< "$scratch/signals")" == $'-- -424242\n-9 -- -424242' ]]
      [[ ! -e "$pidfile" && ! -e "$pidfile.pgid" && ! -e "$pidfile.start" ]]
    elif [[ "$receipt" == stale ]]; then
      # Confirmed-absent group: clean stale receipts without signaling.
      kill_pid "$pidfile" "$receipt"
      [[ "$(< "$scratch/signals")" == '-0 -- -424242' ]]
      [[ ! -e "$pidfile" && ! -e "$pidfile.pgid" && ! -e "$pidfile.start" ]]
    else
      if kill_pid "$pidfile" "$receipt"; then exit 1; fi
      if [[ "$receipt" == changed ]]; then
        [[ "$(< "$scratch/signals")" == '-- -424242' ]]
      elif [[ "$receipt" == kill-failed || "$receipt" == still-alive ]]; then
        [[ "$(< "$scratch/signals")" == $'-- -424242\n-9 -- -424242' ]]
      else
        # Unverified with a surviving group: only the absence probe ran.
        [[ "$(< "$scratch/signals")" == '-0 -- -424242' ]]
      fi
      [[ -e "$pidfile" && -e "$pidfile.pgid" ]]
      rm -f "$pidfile" "$pidfile.pgid" "$pidfile.start"
    fi
  done
  rm -f "$scratch/group-absent"
  rm -f "$scratch/identity-gone" "$scratch/identity-changed"
  LIVE_START=invalid
  if record_pid "$pidfile" 424242; then exit 1; fi
  [[ ! -e "$pidfile" ]]
  printf 'PASS: unsafe receipts refuse signals; valid receipt cleans up; changed identity, KILL failure and live group retain evidence\n'
)
own_port_pids 43123 >/dev/null
grep -q -- '-iTCP:43123 -sTCP:LISTEN' "$CALLS"
: > "$CALLS"
DEV_INFRA_SERVICES=db bash "$scripts/dev.d/10-infra.sh" down
grep -F -- "compose -f $PROJECT_DIR/docker-compose.yml rm --stop --force db" "$CALLS"
if grep -q -- 'remove-orphans\|--volumes\| down' "$CALLS"; then exit 1; fi
: > "$CALLS"
DEV_INFRA_SERVICES='' bash "$scripts/dev.d/10-infra.sh" down
[[ ! -s "$CALLS" ]]
# Deliberately remove all executables to exercise missing-CLI admission.
# shellcheck disable=SC2123
if (PATH=/nonexistent; compose_preflight) > "$scratch/output" 2>&1; then exit 1; fi
grep -F 'Docker CLI missing' "$scratch/output"
for action in start stop; do
  : > "$CALLS"
  DEV_INFRA_SERVICES='db cache' bash "$scripts/dev.d/10-infra.sh" "$action"
  grep -F -- "compose -f $PROJECT_DIR/docker-compose.yml $action db cache" "$CALLS"
done
if PLUGIN_FAIL=1 DEV_INFRA_SERVICES=db bash "$scripts/dev.d/10-infra.sh" start > "$scratch/output" 2>&1; then exit 1; fi
grep -F 'Compose plugin' "$scratch/output"
if DAEMON_FAIL=1 CONTEXT=default DEV_INFRA_SERVICES=db bash "$scripts/dev.d/10-infra.sh" start > "$scratch/output" 2>&1; then exit 1; fi
grep -F 'context' "$scratch/output"
if DAEMON_FAIL=1 DEV_INFRA_SERVICES=db bash "$scripts/dev.d/10-infra.sh" start > "$scratch/output" 2>&1; then exit 1; fi
grep -F 'unreachable' "$scratch/output"
sleep 90 & sentinel=$!
export DEV_BACKEND_CMD='sleep 90' LISTEN_ADDR=:43125
: > "$CALLS"
bash "$scripts/dev.d/40-air.sh" up
[[ ! -s "$CALLS" ]]
bash "$scripts/dev.d/42-uv.sh" up
bash "$scripts/dev.d/45-backend.sh" up
pid=$(< "$DEV_DIR/backend.pid"); pgid=$(< "$DEV_DIR/backend.pid.pgid")
[[ "$pid" == "$pgid" ]]
[[ "$(< "$DEV_DIR/backend.pid.start")" == "$(process_start "$pid")" ]]
bash "$scripts/dev.d/45-backend.sh" down
kill -0 "$sentinel"
unset DEV_BACKEND_CMD
export LISTEN_ADDR=:0
: > "$CALLS"
bash "$scripts/dev.d/42-uv.sh" up
[[ ! -s "$CALLS" ]]
bash "$scripts/dev.d/40-air.sh" up
child=$(< "$DEV_DIR/child.pid")
bash "$scripts/dev.d/40-air.sh" down
if kill -0 "$child" 2>/dev/null; then exit 1; fi
kill -0 "$sentinel"
if wait_for_healthz 'not-a-port' '' 0 fixture > "$scratch/output" 2>&1; then exit 1; fi
grep -F 'invalid port' "$scratch/output"
rm "$PROJECT_DIR/.air.toml"
mkdir -p "$PROJECT_DIR/backend/src"
printf 'dependencies = ["uvicorn"]\n' > "$PROJECT_DIR/backend/pyproject.toml"
touch "$PROJECT_DIR/backend/src/main.py"
bash "$scripts/dev.d/42-uv.sh" up
[[ "$(< "$BACKEND_PORT_FILE")" == 43124 ]]
grep -F "uv:$PROJECT_DIR/backend:run uvicorn src.main:app" "$CALLS"
child=$(< "$DEV_DIR/child.pid")
bash "$scripts/dev.d/42-uv.sh" down
if kill -0 "$child" 2>/dev/null; then exit 1; fi
kill -0 "$sentinel"
# A stale/nonleader record must not signal the caller or its sentinel.
printf '%s\n' "$sentinel" > "$DEV_DIR/backend.pid"
ps -o pgid= -p "$sentinel" | tr -d '[:space:]' > "$DEV_DIR/backend.pid.pgid"
if kill_pid "$DEV_DIR/backend.pid" unverified; then exit 1; fi
rm -f "$DEV_DIR/backend.pid" "$DEV_DIR/backend.pid.pgid" "$DEV_DIR/backend.pid.start" "$DEV_DIR/backend.pid.ready"
kill -0 "$sentinel"
if launch_backend "$PROJECT_DIR" "$DEV_DIR/backend.pid" "$DEV_DIR/backend.log" bash -c 'exit 7'; then
  # Scheduling may record a valid group before the short-lived command exits.
  kill_pid "$DEV_DIR/backend.pid" short-lived || true
fi
kill -0 "$sentinel"
# Force escalation and verify that caller/unrelated groups remain untouched.
launch_backend "$PROJECT_DIR" "$DEV_DIR/backend.pid" "$DEV_DIR/backend.log" bash -c 'trap "" TERM; while :; do sleep 1; done'
pid=$(< "$DEV_DIR/backend.pid")
sleep 0.1
kill_pid "$DEV_DIR/backend.pid" stubborn
if kill -0 "$pid" 2>/dev/null; then sleep 0.1; fi
if kill -0 "$pid" 2>/dev/null; then exit 1; fi
kill -0 "$sentinel"
# TERM may exit the backend while its grandchild ignores it. The retained
# supervisor must authenticate the group until bounded KILL cleans up both.
launch_backend "$PROJECT_DIR" "$DEV_DIR/backend.pid" "$DEV_DIR/backend.log" bash -c '
  trap "exit 0" TERM
  echo "$BASHPID" > "$DEV_DIR/term-child.pid"
  bash -c '\''trap "" TERM; echo "$BASHPID" > "$DEV_DIR/resistant.pid"; while :; do sleep 1; done'\'' &
  wait
'
for ((i=0; i<100; i++)); do [[ ! -s "$DEV_DIR/resistant.pid" ]] || break; sleep 0.02; done
resistant=$(< "$DEV_DIR/resistant.pid")
term_child=$(< "$DEV_DIR/term-child.pid")
supervisor=$(< "$DEV_DIR/backend.pid")
[[ "$(ps -o pgid= -p "$term_child" | tr -d '[:space:]')" == "$supervisor" ]]
[[ "$(ps -o pgid= -p "$resistant" | tr -d '[:space:]')" == "$supervisor" ]]
kill_pid "$DEV_DIR/backend.pid" resistant-grandchild
sleep 0.1
for pid in "$supervisor" "$term_child" "$resistant"; do
  if kill -0 "$pid" 2>/dev/null; then exit 1; fi
done
resistant=""
kill -0 "$sentinel"
# Without TERM, a naturally exiting backend must end the supervisor so health
# probing fails early instead of treating the supervisor as a live backend.
launch_backend "$PROJECT_DIR" "$DEV_DIR/backend.pid" "$DEV_DIR/backend.log" bash -c 'sleep 0.2; exit 7'
pid=$(< "$DEV_DIR/backend.pid")
for ((i=0; i<100; i++)); do kill -0 "$pid" 2>/dev/null || break; sleep 0.02; done
if kill -0 "$pid" 2>/dev/null; then exit 1; fi
if CURL_FAIL=1 wait_for_healthz 43125 "$pid" 3 fixture > "$scratch/output" 2>&1; then exit 1; fi
grep -F 'exited unexpectedly' "$scratch/output"
# The process group is confirmed absent, so the stale receipts must be
# cleaned up by kill_pid itself rather than blocking recovery forever.
kill_pid "$DEV_DIR/backend.pid" naturally-exited
[[ ! -e "$DEV_DIR/backend.pid" && ! -e "$DEV_DIR/backend.pid.pgid" && ! -e "$DEV_DIR/backend.pid.start" && ! -e "$DEV_DIR/backend.pid.ready" ]]
kill -0 "$sentinel"
# Recovery: a fresh backend must start and stop cleanly on the same pidfile.
launch_backend "$PROJECT_DIR" "$DEV_DIR/backend.pid" "$DEV_DIR/backend.log" bash -c 'sleep 90'
kill_pid "$DEV_DIR/backend.pid" recovered
kill -0 "$sentinel"
# Exercise the copied production entry point, with only external tools stubbed.
export DEV_BACKEND_CMD='sleep 90' LISTEN_ADDR=:43125
(cd "$PROJECT_DIR" && bash "$scripts/dev" up && bash "$scripts/dev" stop && bash "$scripts/dev" start && bash "$scripts/dev" down)
kill -0 "$sentinel"
printf '%s\n' "$sentinel" > "$DEV_DIR/backend.pid"
ps -o pgid= -p "$sentinel" | tr -d '[:space:]' > "$DEV_DIR/backend.pid.pgid"
process_start "$sentinel" > "$DEV_DIR/backend.pid.start"
if (cd "$PROJECT_DIR" && bash "$scripts/dev" down) > "$scratch/output" 2>&1; then exit 1; fi
[[ -s "$DEV_DIR/backend.pid" && -s "$DEV_DIR/backend.pid.start" ]]
if grep -F 'Dev environment stopped' "$scratch/output" || grep -F 'Dev environment removed' "$scratch/output"; then exit 1; fi
kill -0 "$sentinel"
rm -f "$DEV_DIR/backend.pid" "$DEV_DIR/backend.pid.pgid" "$DEV_DIR/backend.pid.start"
printf 'PASS: copied dev down reports incomplete teardown and preserves unverified receipts\n'
printf 'PASS: isolated custom/Air/uv groups, precedence, spaced backend path, port parsing, scoped removal, preflight, sentinel survival\n'
