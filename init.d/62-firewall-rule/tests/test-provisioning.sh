#!/usr/bin/env bash
# shellcheck disable=SC2016
set -euo pipefail
[[ "$EUID" != 0 ]] || { echo 'Run as non-root.' >&2; exit 1; }
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
[[ -d "$HOME/.tmpdir" ]] || { echo 'Provision ~/.tmpdir first.' >&2; exit 1; }
scratch="$(mktemp -d "$HOME/.tmpdir/firewall-provisioning-tests.XXXXXX")"
repo="$scratch/repo"
test_root="$scratch/root"
mkdir -p "$repo/init.d/62-firewall-rule" "$repo/init.d/lib" "$test_root" "$scratch/bin"
cp "$ROOT/init.d/62-firewall-rule/run.sh" "$ROOT/init.d/62-firewall-rule/firewall-rule" \
  "$ROOT/init.d/62-firewall-rule/initial-state.example.json" "$repo/init.d/62-firewall-rule/"
cp "$ROOT/init.d/62-firewall-rule"/bootstrap-firewall-* "$repo/init.d/62-firewall-rule/"
cp "$ROOT/init.d/lib/common.sh" "$ROOT/init.d/lib/env.sh" "$repo/init.d/lib/"
sed -i 's/if \[ "$(id -u)" -ne 0 \]; then/if false; then/' "$repo/init.d/lib/common.sh"
export FIREWALL_RULE_TEST_MODE=1 FIREWALL_RULE_TEST_ROOT="$test_root"
export TEST_LOG="$scratch/log"
export FIREWALL_RULE_TEST_CADDY_ROUTE="$scratch/bin/caddy-route"
export FIREWALL_RULE_TEST_EXECUTOR="$scratch/bin/firewall-rule"
export FIREWALL_RULE_TEST_SYSTEMCTL="$scratch/bin/systemctl"
export FIREWALL_RULE_TEST_STATUS_SOCKET="$scratch/status.sock"
export PATH="$scratch/bin:/usr/bin:/bin"
for cmd in caddy-route systemctl install chown; do
  cp "$ROOT/init.d/62-firewall-rule/tests/mock" "$scratch/bin/$cmd"
  chmod +x "$scratch/bin/$cmd"
done
cp "$ROOT/init.d/62-firewall-rule/tests/mock_firewall.py" "$scratch/bin/firewall-rule"
chmod +x "$scratch/bin/firewall-rule"
DEFAULT_TOPOLOGY_JSON='{"version":1,"default_bridge_gateway":"172.17.0.1","default_bridge_interface":"docker0","caddy_network":"edge","caddy_address":"172.29.0.2","caddy_interface":"br-edge","host_gateway":"172.17.0.1"}'
export TOPOLOGY_JSON="$DEFAULT_TOPOLOGY_JSON"
export DEFAULT_REGISTRY_JSON='{"version":1,"status":"converged","authoritative":true,"pending_journal":false,"drift":false,"effective_drift":false,"desired":{"apps":{}}}'
checks=0
reset() {
  rm -rf "$test_root"
  mkdir -p "$test_root/usr/local/sbin"
  : > "$TEST_LOG"
  export TOPOLOGY_JSON="$DEFAULT_TOPOLOGY_JSON"
  unset TOPOLOGY_FAIL INITIALIZE_FAIL ADOPT_FAIL LIST_FAIL SYSTEMCTL_FAIL REGISTRY_JSON LARGE_REPORT INACTIVE_UNIT OBSERVER_FAIL STATUS_SERVICE_ACTIVE
}
observer() {
  export FIREWALL_RULE_TEST_STATUS_SOCKET="$scratch/status-$checks.sock"
  /usr/bin/python3 - "$FIREWALL_RULE_TEST_STATUS_SOCKET" <<'PY' &
import json
import os
import socket
import sys

path = sys.argv[1]
listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
listener.bind(path)
os.chmod(path, 0o666)
listener.settimeout(2)
listener.listen(1)
print("ready", flush=True)
try:
    connection, _ = listener.accept()
except TimeoutError:
    raise SystemExit(0)
with connection:
    request = connection.recv(1024)
    if os.environ.get("OBSERVER_FAIL") == "1":
        raise SystemExit(0)
    response = {"version": 1, "app": "bootstrap-provisioning-probe", "status": "unavailable",
                "authoritative": False, "observed_at": 0, "policy": None,
                "tombstone": None, "caller_identity": None, "pending_journal": None}
    connection.sendall(json.dumps(response).encode() + b"\n")
listener.close()
PY
  observer_pid=$!
}

run() {
  local expected="$1" status=0
  : > "$TEST_LOG"
  observer > "$scratch/observer-ready"
  for _ in {1..100}; do
    grep -Fq ready "$scratch/observer-ready" && break
    sleep 0.01
  done
  grep -Fq ready "$scratch/observer-ready" || fail 'observer did not start'
  bash "$repo/init.d/62-firewall-rule/run.sh" > "$scratch/output" 2>&1 || status=$?
  wait "$observer_pid" || true
  if [[ "$expected" == ok ]]; then [[ "$status" == 0 ]] || fail 'unexpected failure'; else [[ "$status" != 0 ]] || fail 'unexpected success'; fi
  checks=$((checks + 1))
}
fail() { printf 'FAIL: %s (scenario %s, %s)\n' "$*" "$checks" "$scratch/output" >&2; exit 1; }
has() { grep -Fq -- "$2" "$1" || fail "missing $2"; }
absent() { if grep -Fq -- "$2" "$1"; then fail "unexpected $2"; fi; }
central() {
  mkdir -p "$(dirname "$test_root/opt/infra/caddy/central.json")"
  printf '{"available":true}\n' > "$test_root/opt/infra/caddy/central.json"
}
operator="$test_root/etc/bootstrap-firewall-rule/operator.json"
state="$test_root/var/lib/bootstrap-firewall-rule/state.json"

reset; run ok
has "$scratch/output" 'deferred until central Caddy'
absent "$TEST_LOG" initialize; absent "$TEST_LOG" systemctl

reset; central; run ok
has "$TEST_LOG" 'firewall-rule initialize'
has "$TEST_LOG" 'systemctl enable bootstrap-firewall-rule.service bootstrap-firewall-rule.timer bootstrap-firewall-status.socket'
has "$TEST_LOG" 'systemctl start bootstrap-firewall-rule.service'
has "$TEST_LOG" 'systemctl start bootstrap-firewall-rule.timer bootstrap-firewall-status.socket'
has "$TEST_LOG" 'systemctl is-active --quiet bootstrap-firewall-rule.timer'
has "$TEST_LOG" 'systemctl is-active --quiet bootstrap-firewall-status.socket'
[[ -f "$state" && -f "$operator" ]] || fail 'fresh state or identity missing'
[[ "$(stat -c %a "$operator")" == 600 ]] || fail 'operator mode'
has "$operator" '"caddy_address": "172.29.0.2"'
has "$operator" '"caddy_interface": "br-edge"'

: > "$TEST_LOG"; run ok
absent "$TEST_LOG" initialize
has "$TEST_LOG" 'firewall-rule adopt-operator'
[[ "$(grep -Fc 'firewall-rule list' "$TEST_LOG")" == 1 ]] || fail 'missing convergence check'

reset; central; run ok
printf 'operator drift\n' > "$operator"
run bad; has "$scratch/output" 'caller identity differs'
absent "$TEST_LOG" initialize; absent "$TEST_LOG" systemctl

reset; central; run ok
TOPOLOGY_JSON="${TOPOLOGY_JSON/172.29.0.2/172.29.0.3}"
run bad; has "$scratch/output" 'caller identity differs'

for partial in lock journal.json; do
  reset; central
  mkdir -p "$test_root/var/lib/bootstrap-firewall-rule"
  : > "$test_root/var/lib/bootstrap-firewall-rule/$partial"
  run bad; has "$scratch/output" 'incomplete firewall registry'
  absent "$TEST_LOG" initialize; absent "$TEST_LOG" systemctl
done
reset; central
mkdir -p "$test_root/var/lib/bootstrap-firewall-rule"
ln -s "$scratch/nonexistent" "$state"
run bad; has "$scratch/output" 'missing or unsafe'
absent "$TEST_LOG" initialize; absent "$TEST_LOG" systemctl

reset; central; export TOPOLOGY_FAIL=1; run bad
has "$scratch/output" 'topology inspection failed'
absent "$TEST_LOG" initialize; absent "$TEST_LOG" systemctl
reset; central; export TOPOLOGY_JSON='{"version":1}'; run bad
has "$scratch/output" 'topology is inconsistent'
absent "$TEST_LOG" initialize
reset; central; export TOPOLOGY_JSON="${DEFAULT_TOPOLOGY_JSON/\"172.29.0.2\"/172290002}"; run bad
has "$scratch/output" 'topology is inconsistent'
absent "$TEST_LOG" initialize
reset
mkdir -p "$test_root/opt/infra/caddy"
ln -s "$scratch/nonexistent" "$test_root/opt/infra/caddy/central.json"
run bad; has "$scratch/output" 'discovery or caddy-route is unavailable'
absent "$TEST_LOG" initialize; absent "$TEST_LOG" systemctl

reset; central; export INITIALIZE_FAIL=1; run bad
absent "$TEST_LOG" systemctl
for unit in bootstrap-firewall-rule.timer bootstrap-firewall-status.socket; do
  reset; central; export INACTIVE_UNIT="$unit"; run bad
  has "$TEST_LOG" "systemctl is-active --quiet $unit"
done
reset; central; export OBSERVER_FAIL=1; run bad
reset; central; export SYSTEMCTL_FAIL=1; run bad
reset; central; export LIST_FAIL=1; run bad
reset; central; export ADOPT_FAIL=1
mkdir -p "$test_root/var/lib/bootstrap-firewall-rule"
printf 'existing state\n' > "$state"
run bad
absent "$TEST_LOG" systemctl
reset; central; export LARGE_REPORT=1; run ok
for field in status authoritative pending drift effective apps; do
  reset; central; export REGISTRY_JSON="$DEFAULT_REGISTRY_JSON"
  case "$field" in
    status) REGISTRY_JSON="${REGISTRY_JSON/converged/drift}" ;;
    authoritative) REGISTRY_JSON="${REGISTRY_JSON/\"authoritative\":true/\"authoritative\":false}" ;;
    pending) REGISTRY_JSON="${REGISTRY_JSON/\"pending_journal\":false/\"pending_journal\":true}" ;;
    drift) REGISTRY_JSON="${REGISTRY_JSON/\"drift\":false/\"drift\":true}" ;;
    effective) REGISTRY_JSON="${REGISTRY_JSON/\"effective_drift\":false/\"effective_drift\":true}" ;;
    apps) REGISTRY_JSON="${REGISTRY_JSON/\"apps\":\{\}/\"apps\":null}" ;;
  esac
  run bad; has "$scratch/output" 'did not become authoritative and converged'
done

for partial in lock journal.json; do
  reset
  mkdir -p "$test_root/var/lib/bootstrap-firewall-rule"
  : > "$test_root/var/lib/bootstrap-firewall-rule/$partial"
  run bad; has "$scratch/output" 'incomplete firewall registry'
  absent "$TEST_LOG" initialize; absent "$TEST_LOG" systemctl
done

reset; central; run ok
export STATUS_SERVICE_ACTIVE=1
printf '\n# changed timer\n' >> "$repo/init.d/62-firewall-rule/bootstrap-firewall-rule.timer"
run ok; has "$TEST_LOG" 'systemctl restart bootstrap-firewall-rule.timer'
printf '\n# changed status service\n' >> "$repo/init.d/62-firewall-rule/bootstrap-firewall-status.service"
run ok; has "$TEST_LOG" 'systemctl restart bootstrap-firewall-status.service'
printf '\n# changed status socket\n' >> "$repo/init.d/62-firewall-rule/bootstrap-firewall-status.socket"
run ok; has "$TEST_LOG" 'systemctl restart bootstrap-firewall-status.socket'
has "$TEST_LOG" 'systemctl restart bootstrap-firewall-status.service'
printf '\n# changed executor\n' >> "$repo/init.d/62-firewall-rule/firewall-rule"
run ok; has "$TEST_LOG" 'systemctl restart bootstrap-firewall-status.service'

# An existing registry reconciles even while central discovery is absent.
reset
mkdir -p "$test_root/var/lib/bootstrap-firewall-rule"
printf 'existing state\n' > "$state"
run ok
absent "$TEST_LOG" initialize; absent "$TEST_LOG" caddy-route
has "$TEST_LOG" 'systemctl start bootstrap-firewall-rule.service'

printf 'PASS: %s firewall provisioning scenarios\n' "$checks"
