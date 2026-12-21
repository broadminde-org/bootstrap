# shellcheck shell=bash
# common.sh — Shared helpers for dev and dev.d/* steps
#
# Source at the top of any dev.d/ step:
#   source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
#
# The caller (scripts/dev) must export: PROJECT_DIR, DEV_DIR, FRONTEND_DIR.

# Colors (disabled when stdout is not a TTY)
if [[ -t 1 ]]; then
  RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
else
  RED=''; GREEN=''; YELLOW=''; BLUE=''; NC=''
fi

log()      { echo -e "${BLUE}==>${NC} $*"; }
ok()       { echo -e "${GREEN}  ✓${NC} $*"; }
warn()     { echo -e "${YELLOW}  ⚠${NC} $*"; }
log_skip() { echo -e "${YELLOW}  ⏭${NC} $*"; }
fail()     { echo -e "${RED}  ✗${NC} $*" >&2; }

# wait_for_port <port> [host] [timeout_s] [label] — TCP connect probe loop.
wait_for_port() {
  local port="$1" host="${2:-localhost}" timeout="${3:-30}" label="${4:-service}"
  local start
  start=$(date +%s)
  while true; do
    if bash -c 'exec 3<>"/dev/tcp/$1/$2"' -- "$host" "$port" 2>/dev/null; then
      ok "${label} ready on :${port} ($(( $(date +%s) - start ))s)"
      return 0
    fi
    if [[ $(( $(date +%s) - start )) -ge $timeout ]]; then
      fail "${label} not ready after ${timeout}s"
      return 1
    fi
    sleep 1
  done
}

# wait_for_healthz <port> [pid] [timeout_s] [label] [path] — health probe
# loop (default path /healthz); fails early if the given pid dies.
wait_for_healthz() {
  local port="$1" pid="${2:-}" timeout="${3:-30}" label="${4:-Go backend}" path="${5:-/healthz}"
  if [[ ! "$port" =~ ^[0-9]{1,5}$ ]] || ((10#$port < 1 || 10#$port > 65535)); then
    fail "${label} has an invalid port; check LISTEN_ADDR or the backend port file/log"
    return 1
  fi
  local start
  start=$(date +%s)
  while true; do
    if curl -sf "http://localhost:${port}${path}" >/dev/null 2>&1; then
      ok "${label} ready on :${port} ($(( $(date +%s) - start ))s)"
      return 0
    fi
    if [[ -n "$pid" ]] && ! kill -0 "$pid" 2>/dev/null; then
      fail "${label} exited unexpectedly"
      return 1
    fi
    if [[ $(( $(date +%s) - start )) -ge $timeout ]]; then
      fail "${label} not ready after ${timeout}s"
      return 1
    fi
    sleep 1
  done
}

# Capture a locale-independent start identity; reject empty/malformed ps output.
process_start() {
  local identity
  local -a fields=()
  identity=$(LC_ALL=C ps -o lstart= -p "$1" 2>/dev/null) || return 1
  [[ "$identity" =~ ^[[:space:]]*(Mon|Tue|Wed|Thu|Fri|Sat|Sun)[[:space:]]+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[[:space:]]+([1-9]|[12][0-9]|3[01])[[:space:]]+([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9][[:space:]]+[0-9]{4}[[:space:]]*$ ]] || return 1
  read -ra fields <<< "$identity"
  printf '%s %s %s %s %s\n' "${fields[@]}"
}

process_matches() {
  local pid="$1" expected_pgid="$2" expected_start="$3" pgid start
  [[ "$pid" =~ ^[1-9][0-9]*$ && "$expected_pgid" == "$pid" && -n "$expected_start" ]] || return 1
  pgid=$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d '[:space:]') || return 1
  [[ "$pgid" == "$expected_pgid" ]] || return 1
  start=$(process_start "$pid") || return 1
  [[ "$start" == "$expected_start" ]]
}

# group_confirmed_absent <pid> <expected_pgid> — succeed only when the
# recorded process group is provably gone: the receipt must pin a numeric
# PGID identical to the leader PID (the only shape record_pid writes), no
# process may answer a null signal on that PGID, and a full ps scan must
# show no member. Any ambiguity fails closed.
group_confirmed_absent() {
  local pid="$1" expected_pgid="$2"
  [[ "$expected_pgid" =~ ^[1-9][0-9]*$ && "$pid" == "$expected_pgid" ]] || return 1
  ! kill -0 -- "-${expected_pgid}" 2>/dev/null || return 1
  ! ps -A -o pgid= 2>/dev/null | tr -d '[:space:]' | grep -qx "$expected_pgid"
}

# Write the PID last so incomplete receipts can never authorize teardown.
record_pid() {
  local pidfile="$1" pid="$2" start
  start=$(process_start "$pid") || return 1
  process_matches "$pid" "$pid" "$start" || return 1
  printf '%s\n' "$start" > "${pidfile}.start"
  printf '%s\n' "$pid" > "${pidfile}.pgid"
  echo "$pid" > "$pidfile"
}

# Bash job control supplies a dedicated process group without a new dependency.
# Linux keeps setsid; wait for either launcher to establish its group first.
launch_backend() {
  local directory="$1" pidfile="$2" logfile="$3" pid pgid="" i
  # shellcheck disable=SC2016 # Expanded only inside the supervisor shell.
  local supervisor='set +e +m
    trap '\''trap "" TERM; while :; do sleep 1; done'\'' TERM
    printf "%s\n" "$$" > "$1" || exit 1
    shift
    "$@" &
    child=$!
    wait "$child"
    exit $?'
  shift 3
  (
    cd "$directory"
    rm -f "${pidfile}.ready"
    # Only the supervisor gets its own group. Its backend inherits that group.
    # After TERM, retain the leader/identity until kill_pid's verified KILL.
    if [[ "$(uname -s)" != Darwin ]] && command -v setsid >/dev/null 2>&1; then
      setsid bash -c "$supervisor" dev-supervisor "${pidfile}.ready" "$@" >> "$logfile" 2>&1 </dev/null &
    else
      set -m
      bash -c "$supervisor" dev-supervisor "${pidfile}.ready" "$@" >> "$logfile" 2>&1 </dev/null &
    fi
    pid=$!
    for ((i=0; i<50; i++)); do
      pgid=$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d '[:space:]') || true
      [[ "$pgid" == "$pid" && -f "${pidfile}.ready" && "$(< "${pidfile}.ready")" == "$pid" ]] && break
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.02
    done
    if [[ "$pgid" != "$pid" || ! -f "${pidfile}.ready" || "$(< "${pidfile}.ready")" != "$pid" ]]; then
      fail "Backend could not establish an isolated process group; see $logfile"
      exit 1
    fi
    if ! record_pid "$pidfile" "$pid"; then
      fail "Backend start identity unavailable; refusing unverified teardown (PID $pid); see $logfile"
      exit 1
    fi
  )
}

# kill_pid <pidfile> <label> — kill a process recorded in a pidfile,
# including its verified isolated process group.
#
# Both group and start identity must match before every signal. A vanished
# leader cannot authenticate surviving descendants, so leave them untouched.
# Exception: when the recorded process group is CONFIRMED ABSENT (no process
# answers on the PGID and a full ps scan shows no member), the receipts are
# stale debris from a normal exit — clean them up so startup/teardown can
# proceed. Any surviving group member or verification gap keeps the refusal.
kill_pid() {
  local pidfile="$1" label="$2"
  if [[ -f "$pidfile" ]]; then
    local pid expected_pgid="" expected_start="" caller_pgid
    caller_pgid=$(ps -o pgid= -p "$$" 2>/dev/null | tr -d '[:space:]') || return 1
    pid=$(cat "$pidfile" 2>/dev/null || echo "")
    if [[ "$pid" =~ ^[1-9][0-9]*$ ]]; then
      if [[ -f "${pidfile}.pgid" ]]; then
        expected_pgid=$(cat "${pidfile}.pgid" 2>/dev/null || echo "")
      fi
      if [[ -f "${pidfile}.start" ]]; then
        expected_start=$(cat "${pidfile}.start" 2>/dev/null || echo "")
      fi
      if [[ "$pid" != "$caller_pgid" ]] && process_matches "$pid" "$expected_pgid" "$expected_start"; then
        echo "Stopping ${label} (PID ${pid}, PGID ${expected_pgid})..."
        kill -- "-${expected_pgid}" 2>/dev/null || true
        for _ in $(seq 1 10); do
          process_matches "$pid" "$expected_pgid" "$expected_start" || break
          sleep 0.5
        done
        if ! process_matches "$pid" "$expected_pgid" "$expected_start"; then
          fail "${label} leader identity lost before cleanup; retaining receipts"
          return 1
        fi
        if ! kill -9 -- "-${expected_pgid}" 2>/dev/null; then
          fail "${label} group cleanup failed; retaining receipts"
          return 1
        fi
        sleep 0.1
        if process_matches "$pid" "$expected_pgid" "$expected_start"; then
          fail "${label} group still alive; retaining receipts"
          return 1
        fi
      elif [[ "$pid" == "$caller_pgid" ]]; then
        warn "Ignoring unverified ${label} process group (PID ${pid})"
        return 1
      elif group_confirmed_absent "$pid" "$expected_pgid"; then
        warn "Removing stale ${label} receipts (process group ${expected_pgid} is gone)"
      else
        warn "Ignoring unverified ${label} process group (PID ${pid})"
        return 1
      fi
    else
      fail "Invalid ${label} PID receipt; retaining receipts"
      return 1
    fi
    rm -f "$pidfile" "${pidfile}.pgid" "${pidfile}.start" "${pidfile}.ready"
  fi
}

# backend_down <pidfile> <portfile> [fallback_port] — shared 'down'
# logic for the backend steps: kill only the recorded isolated group,
# then remove the port file. Never infer process ownership from a port.
backend_down() {
  local pidfile="$1" portfile="$2" fallback_port="${3:-}"
  kill_pid "$pidfile" "backend" || return 1
  # A port or UID alone is not evidence that dev owns a listener.
  : "$fallback_port"
  rm -f "$portfile"
}

# rotate_log <file> — mv non-empty log to .1, truncate the original.
rotate_log() {
  local log="$1"
  if [[ -f "$log" ]]; then
    local size
    # stat size is BSD/GNU-portable: %z on macOS, --format=%s on Linux.
    if [[ "$(uname -s)" == "Darwin" ]]; then
      size=$(stat -f %z "$log" 2>/dev/null || echo 0)
    else
      size=$(stat --format=%s "$log" 2>/dev/null || echo 0)
    fi
    if [[ "$size" -gt 0 ]]; then
      mv -f "$log" "${log}.1"
    fi
  fi
  : > "$log"
}

# own_port_pids <port> — print PIDs owned by the current user on a port.
own_port_pids() {
  local port="$1"
  [[ "$port" =~ ^[0-9]+$ ]] || return 0
  lsof -ti -a -u "$(id -un)" -iTCP:"${port}" -sTCP:LISTEN 2>/dev/null || true
}

compose_preflight() {
  command -v docker >/dev/null 2>&1 || { fail "Docker CLI missing; enable the docker capability and install prerequisites."; return 1; }
  docker compose version >/dev/null 2>&1 || { fail "Docker Compose plugin missing or unusable; verify docker compose version."; return 1; }
  local context
  context=$(docker context show 2>/dev/null) || { fail "Cannot determine Docker context; inspect docker context ls."; return 1; }
  if ! docker info >/dev/null 2>&1; then
    if [[ "$(uname -s)" == Darwin && "$context" != colima && -z "${DOCKER_HOST:-}" ]]; then
      fail "Docker unreachable in context '$context'; inspect docker context ls and explicitly select the intended Colima context."
    else
      fail "Docker daemon stopped or unreachable in context '$context'; on macOS inspect colima status and explicitly start the intended runtime."
    fi
    return 1
  fi
}

# compose_cmd <args...> — docker compose against the project's compose file.
compose_cmd() {
  docker compose -f "${PROJECT_DIR}/docker-compose.yml" "$@"
}

has_compose()  { [[ -f "${PROJECT_DIR}/docker-compose.yml" ]]; }
has_air()            { [[ -f "${PROJECT_DIR}/.air.toml" || -f "${PROJECT_DIR}/backend/.air.toml" ]]; }
has_uv_project()     { [[ -f "${PROJECT_DIR}/pyproject.toml" || -f "${PROJECT_DIR}/backend/pyproject.toml" ]]; }
has_custom_backend() { [[ -n "${DEV_BACKEND_CMD:-}" ]]; }
has_frontend() { [[ -f "${FRONTEND_DIR}/package.json" ]]; }
