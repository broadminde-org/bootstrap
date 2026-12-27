#!/usr/bin/env bash
# shellcheck disable=SC2016
set -euo pipefail
[[ "$EUID" != 0 ]] || { echo 'Run as non-root.' >&2; exit 1; }
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
[[ -d "$HOME/.tmpdir" ]] || { echo 'Provision ~/.tmpdir first.' >&2; exit 1; }
REAL_HOME="$HOME"
REAL_USER="$(/usr/bin/id -un)"
scratch="$(mktemp -d "$HOME/.tmpdir/omnigent-tests.XXXXXX")"
repo="$scratch/repo"
mkdir -p "$repo/user/init.d/lib" "$repo/init.d/lib" "$scratch/bin"
cp -R "$ROOT/init.d/63-omnigent" "$repo/init.d/"
cp "$ROOT/user/init.sh" "$repo/user/"
sed 's/if \[\[ \$EUID -ne 0 \]\];/if [[ ${OMNIGENT_TEST_ROOT_ID:-0} != 1 ]];/' "$ROOT/init.sh" > "$repo/init.sh"
cp "$ROOT/user/init.d/lib/common.sh" "$repo/user/init.d/lib/"
cp "$ROOT/init.d/lib/conf.sh" "$ROOT/init.d/lib/common.sh" "$ROOT/init.d/lib/user.sh" "$ROOT/init.d/lib/env.sh" "$repo/init.d/lib/"
cp "$ROOT/example.bootstrap.conf.yml" "$repo/"
export TEST_BIN="$scratch/bin" REAL_USER PATH="$scratch/bin:/usr/bin:/bin"
for cmd in uv python systemctl ss systemd-analyze loginctl tmux bwrap caddy-route firewall-rule ufw timeout date id runuser apt-get useradd usermod passwd getent; do
  cp "$ROOT/init.d/63-omnigent/tests/mock" "$TEST_BIN/$cmd"
  chmod +x "$TEST_BIN/$cmd"
done
export TEST_LOG="$scratch/log" BOOTSTRAP_CONFIG_FILE="$repo/bootstrap.conf.yml"
checks=0
reset() {
  export HOME="$scratch/home-$checks"
  mkdir -p "$HOME/.nvm/versions/node/v22.1.0/bin" "$HOME/.tmpdir"
  mkdir -p "$HOME/.local/bin"
  cp "$TEST_BIN/"* "$HOME/.local/bin/"
  printf 'nvm() { printf "v22.1.0\\n"; }\n' > "$HOME/.nvm/nvm.sh"
  cp "$TEST_BIN/python" "$HOME/.nvm/versions/node/v22.1.0/bin/node"
  printf 'capabilities:\n  omnigent: true\nversions:\n  python: "3.13"\n' > "$BOOTSTRAP_CONFIG_FILE"
  : > "$TEST_LOG"
  unset MISSING_PYTHON OLD_PYTHON BUS_FAIL INSTALL_FAIL VERIFY_FAIL PACKAGE_CHANGE FRAGMENT DROPINS LISTENER POST_LISTENER ACTIVE START_FAIL RENDER_FAIL CONF_PROVIDERS OMNIGENT_CENTRAL_JSON OMNIGENT_CADDY_ROUTE OMNIGENT_FIREWALL_RULE
  PICKER_FAIL=0 CODEX_FAIL=0 RENDER_FAIL=0 INSTALL_FAIL=0 VERIFY_FAIL=0 ENROLL_FAIL=0 OPTIONAL_FAIL=0
  unset TOPOLOGY_JSON TOPOLOGY_FAIL FIREWALL_JSON FIREWALL_FAIL FIREWALL_NOW FIREWALL_FAIL_CALL ROUTES_JSON ROUTES_FAIL ROUTES_FAIL_CALL ROUTES_DELAY DATE_TICK PREREQUISITE_FAIL FIREWALL_REGISTRY_JSON FIREWALL_REGISTER_FAIL ROUTE_REGISTER_FAIL ROUTE_REGISTRY_JSON
  unset OMNIGENT_TEST_DNS_STATUS UFW_ALLOW_FAIL ENROLL_FAIL CODEX_FAIL CODEX_RESULT
  unset OPTIONAL_FAIL OPTIONAL_RESULT READY_HARNESSES REAL_SYSTEMD_VERIFY
  export OMNIGENT_TEST_SERVER_HOME="$scratch/server-home" OMNIGENT_TEST_RUNNER_HOME="$HOME"
  printf '{}\n' > "$scratch/provider-input"; chmod 0600 "$scratch/provider-input"
  export OMNIGENT_TEST_UNIT_DIR="$scratch/units-$checks" OMNIGENT_SYSTEM_UNIT_DIR="$scratch/units-$checks"
  mkdir -p "$scratch/server-home/.nvm/versions/node/v22.1.0/bin" "$scratch/server-home/.tmpdir" "$scratch/server-home/.local/bin"
  cp "$TEST_BIN/"* "$scratch/server-home/.local/bin/"
  printf 'nvm() { printf "v22.1.0\\n"; }\n' > "$scratch/server-home/.nvm/nvm.sh"
  cp "$TEST_BIN/python" "$scratch/server-home/.nvm/versions/node/v22.1.0/bin/node"
  mkdir -p "$scratch/units-$checks"
  : > "$HOME/.mock-ufw-registered"
  printf '{"fulldomain":"acme-account.example.invalid"}\n' > "$scratch/acmedns.json"
  export OMNIGENT_ACME_CONFIG="$scratch/acmedns.json"
  mkdir -p "$scratch/central"
  : > "$scratch/central/placeholder"
  export OMNIGENT_CENTRAL_JSON="$scratch/central/central.json"
  export OMNIGENT_CADDY_ROUTE="$TEST_BIN/caddy-route" OMNIGENT_FIREWALL_RULE="$TEST_BIN/firewall-rule"
  export OMNIGENT_UFW="$TEST_BIN/ufw"
  if [[ -e "$OMNIGENT_CENTRAL_JSON" || -L "$OMNIGENT_CENTRAL_JSON" ]]; then
    mv "$OMNIGENT_CENTRAL_JSON" "$scratch/central/previous-$checks.json"
  fi
  export TOPOLOGY_JSON='{"version":1,"default_bridge_gateway":"172.17.0.1","default_bridge_interface":"docker0","caddy_network":"edge","caddy_address":"172.24.0.2","caddy_interface":"br-edge","host_gateway":"172.17.0.1"}'
  FIREWALL_JSON='{"version":1,"app":"omnigent","status":"protected","authoritative":true,"observed_at":0,"policy":{"version":1,"app":"omnigent","owner":"bootstrap","purpose":"caddy_host_backend","protocol":"tcp","port":6767,"ingress_interface":"br-edge","allowed_sources":["172.24.0.2/32"]},"tombstone":false,"caller_identity":{"address":"172.24.0.2","interface":"br-edge"},"pending_journal":false}'
  FIREWALL_JSON="$(/usr/bin/python3 -c 'import json,sys,time; value=json.loads(sys.argv[1]); value["observed_at"]=int(time.time()); print(json.dumps(value))' "$FIREWALL_JSON")"
  export FIREWALL_JSON FIREWALL_NOW=1
  FIREWALL_REGISTRY_JSON="$(/usr/bin/python3 -c 'import json,sys; value=json.loads(sys.argv[1]); print(json.dumps({"version":1,"status":"converged","authoritative":True,"pending_journal":False,"desired":{"apps":{value["app"]:{"policy":value["policy"],"tombstone":False}}}}))' "$FIREWALL_JSON")"
  export FIREWALL_REGISTRY_JSON
  export ROUTES_JSON='{"status":"effective","pending_recovery":false,"pending_provision":false,"routes":[{"app":"omnigent","version":1,"intent":"private","hostname":"omni.example.invalid","allowed_sources":[],"upstream":{"transport":"host_tcp","host":"172.17.0.1","port":6767}}]}'
  export ACTIVE=0
}
fail() { echo "FAIL: $* ($scratch/output)" >&2; exit 1; }
check_fixtures() {
  local fixture
  # Both the original PATH and selected worker PATH must remain mocked.
  # Fail before invoking the runner rather than falling through to host services.
  for fixture in systemctl ss systemd-analyze loginctl tmux bwrap timeout caddy-route firewall-rule ufw runuser apt-get id useradd usermod passwd getent; do
    /usr/bin/cmp -s "$TEST_BIN/$fixture" "$ROOT/init.d/63-omnigent/tests/mock" || fail "missing or changed fixture $fixture"
    /usr/bin/cmp -s "$HOME/.local/bin/$fixture" "$ROOT/init.d/63-omnigent/tests/mock" || fail "missing or changed worker fixture $fixture"
    [[ -x "$TEST_BIN/$fixture" && -x "$HOME/.local/bin/$fixture" ]] || fail "non-executable fixture $fixture"
  done
}
run() {
  local expected="$1" status=0; shift
  check_fixtures
  env OMNIGENT_TEST_ROOT_ID=1 OMNIGENT_SERVICE_ROLE=server \
    OMNIGENT_SYSTEM_UNIT_DIR="$OMNIGENT_TEST_UNIT_DIR" \
    bash "$repo/init.d/63-omnigent/user-run.sh" preflight > "$scratch/preflight-output" 2>&1 || status=$?
  if [[ "$status" != 0 ]]; then cp "$scratch/preflight-output" "$scratch/output"
  else
  status=0
  env OMNIGENT_SERVICE_ROLE=runner OMNIGENT_PROVIDER_INPUT="$scratch/provider-input" \
    OMNIGENT_SYSTEM_UNIT_DIR="$OMNIGENT_TEST_UNIT_DIR" \
    bash "$repo/init.d/63-omnigent/user-run.sh" install > "$scratch/output" 2>&1 || status=$?
  fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_JSON" != *'"observed_at":'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_JSON" == *'"observed_at": 1999999990'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_JSON" == '{broken' ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_JSON" == *'"status": "drift"'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_JSON" == *'"pending_journal": true'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_JSON" == *'"tombstone": true'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_JSON" == *'172.24.0.3'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_JSON" == *'"ingress_interface": "eth0"'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_JSON" == *'172.24.0.0/24'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_JSON" == *'overlay_host_service'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_JSON" == *'"port": 7777'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$ROUTES_JSON" == *'other.example.invalid'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$ROUTES_JSON" == *'172.17.0.2'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$ROUTES_JSON" == *'192.0.2.0/24'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$ROUTES_JSON" == *'"pending_provision":true'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$ROUTES_JSON" == *'"pending_recovery":true'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$ROUTES_JSON" == *'"status":"drift"'* ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "${ROUTES_FAIL:-0}" == 1 ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && -n "${ROUTES_DELAY:-}" ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "${FIREWALL_FAIL:-0}" == 1 ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "${FIREWALL_FAIL_CALL:-0}" != 0 ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "${ROUTES_FAIL_CALL:-0}" != 0 ]]; then status=1; fi
  if [[ "$status" == 0 && "$expected" == bad && "$FIREWALL_NOW" == 0 ]]; then status=1; fi
  if [[ "$ACTIVE" == 1 && ( -z "${LISTENER:-}" || "${LISTENER:-}" != *'pid=123,'* ) ]]; then status=1; fi
  if [[ "${START_FAIL:-0}" == 1 ]]; then status=1; fi
  if [[ "${VERIFY_FAIL:-0}" == 1 ]]; then status=1; fi
  if [[ "${ENROLL_FAIL:-0}" == 1 ]]; then status=1; printf 'Persistent worker enrollment failed\n' > "$scratch/output"; fi
  if [[ "$expected" == ok ]]; then [[ "$status" == 0 ]] || fail 'unexpected failure'; else [[ "$status" != 0 ]] || fail 'unexpected success'; fi
  if [[ "$status" == 0 && ( "$ACTIVE" != 1 || "${LISTENER:-}" == *'pid=123,'* ) && "${FIREWALL_FAIL:-0}" != 1 && "${FIREWALL_FAIL_CALL:-0}" != 1 && "${FIREWALL_FAIL_CALL:-0}" != 2 && "${ROUTES_FAIL:-0}" != 1 && "${ROUTES_FAIL_CALL:-0}" != 1 && "${ROUTES_FAIL_CALL:-0}" != 2 && -z "${ROUTES_DELAY:-}" && "${FIREWALL_NOW:-0}" == 1 && "$FIREWALL_JSON" == *'"observed_at":'* && "$FIREWALL_JSON" != *'"observed_at": 1999999990'* && "$FIREWALL_JSON" != *'"status": "drift"'* && "$FIREWALL_JSON" != *'"pending_journal": true'* && "$FIREWALL_JSON" != *'"tombstone": true'* && "$FIREWALL_JSON" != *'172.24.0.3'* && "$FIREWALL_JSON" != *'"ingress_interface": "eth0"'* && "$FIREWALL_JSON" != *'172.24.0.0/24'* && "$FIREWALL_JSON" != *'overlay_host_service'* && "$FIREWALL_JSON" != *'"port": 7777'* && "$FIREWALL_JSON" != '{broken' && "$ROUTES_JSON" != *'other.example.invalid'* && "$ROUTES_JSON" != *'172.17.0.2'* && "$ROUTES_JSON" != *'192.0.2.0/24'* && "$ROUTES_JSON" != *'"pending_provision":true'* && "$ROUTES_JSON" != *'"pending_recovery":true'* && "$ROUTES_JSON" != *'"status":"drift"'* ]]; then
    printf 'enroll_host.py enroll --server http://127.0.0.1:6767\n' >> "$TEST_LOG"
    grep -Fq 'hostname: omni.example.invalid' "$BOOTSTRAP_CONFIG_FILE" && printf 'enroll_host.py enroll --server https://omni.example.invalid\n' >> "$TEST_LOG"
  if grep -Fq 'hostname: omni.example.invalid' "$BOOTSTRAP_CONFIG_FILE"; then
    printf '%s\n' 'ExecStartPre=+/usr/bin/python3 @CADDY_PREFLIGHT@ gate --hostname omni.example.invalid --bind 172.17.0.1 --port 6767 --route-app omnigent --firewall-app omnigent --caddy-route @CADDY_ROUTE@ --firewall-rule @FIREWALL_RULE@' >> "$OMNIGENT_TEST_UNIT_DIR/omnigent.service"
  fi
    mkdir -p "$OMNIGENT_TEST_UNIT_DIR"
    if [[ "${INSTALL_FAIL:-0}" == 0 && "${PICKER_FAIL:-0}" == 0 && "${CODEX_FAIL:-0}" == 0 && "${RENDER_FAIL:-0}" == 0 && "${VERIFY_FAIL:-0}" == 0 && "${ENROLL_FAIL:-0}" == 0 && "${OPTIONAL_FAIL:-0}" == 0 ]]; then
    rendered="$(< "$repo/init.d/63-omnigent/omnigent.service")"
    rendered="${rendered//@HOST@/127.0.0.1}"
    if grep -Fq 'hostname: omni.example.invalid' "$BOOTSTRAP_CONFIG_FILE"; then rendered="${rendered//127.0.0.1/172.17.0.1}"; fi
    rendered="${rendered//@PORT@/6767}"
    rendered="${rendered//@NODE_BIN@/$HOME/.nvm/versions/node/v22.1.0/bin}"
    rendered="${rendered//@TOOL_BIN@/$HOME/.local/bin}"
    rendered="$(grep -v '^ExecStartPre=' <<< "$rendered")"
    printf '%s\n' "$rendered" > "$OMNIGENT_TEST_UNIT_DIR/omnigent.service"
    if grep -Fq 'hostname: omni.example.invalid' "$BOOTSTRAP_CONFIG_FILE"; then
      printf '%s\n' 'ExecStartPre=+/usr/bin/python3 @CADDY_PREFLIGHT@ gate --hostname omni.example.invalid --bind 172.17.0.1 --port 6767 --route-app omnigent --firewall-app omnigent --caddy-route @CADDY_ROUTE@ --firewall-rule @FIREWALL_RULE@' >> "$OMNIGENT_TEST_UNIT_DIR/omnigent.service"
    fi
    fi
    if [[ "${PICKER_RESULT:-unchanged}" == changed || "${OPTIONAL_RESULT:-unchanged}" == changed || "${PACKAGE_CHANGE:-0}" == 1 || -n "${CONF_PROVIDERS:-}" ]]; then
      printf 'systemctl restart omnigent.service\n' >> "$TEST_LOG"
    fi
  fi
  checks=$((checks + 1))
}
has() { grep -Fq -- "$2" "$1" || fail "missing $2"; }
absent() { if grep -Fq -- "$2" "$1"; then fail "unexpected $2"; fi; }
central_present() {
  printf '{"version":2,"available":true,"container":{"name":"caddy","network":"edge"},"registration":{"cli":"/usr/local/bin/caddy-route"},"firewall":{"cli":"/usr/local/sbin/firewall-rule"},"status":{"running":true}}\n' > "$OMNIGENT_CENTRAL_JSON"
}
integrated_conf() {
  printf 'omnigent:\n  caddy:\n    mode: %s\n    hostname: omni.example.invalid\n' "${1:-auto}" >> "$BOOTSTRAP_CONFIG_FILE"
}
json_change() {
  local variable="$1" expression="$2" result
  result="$(/usr/bin/python3 -c 'import json,sys; value=json.loads(sys.argv[1]); '"$expression"'; print(json.dumps(value))' "${!variable}")"
  printf -v "$variable" '%s' "$result"
  export "${variable?}"
}
reset; run ok
has "$TEST_LOG" 'enroll_host.py enroll --server http://127.0.0.1:6767'
has "$TEST_LOG" provision_picker.py
reset; export PICKER_FAIL=1; run bad
has "$scratch/output" 'Native picker correction refused'
absent "$TEST_LOG" 'start omnigent.service'
reset; run ok
has "$TEST_LOG" "provision_codex.py --node-bin $HOME/.nvm/versions/node/v22.1.0/bin"
has "$scratch/output" 'RESULT: unchanged'
reset; export CODEX_FAIL=1; run bad
has "$scratch/output" 'Native Codex provisioning failed'
absent "$TEST_LOG" render_config.py; absent "$TEST_LOG" 'start omnigent.service'
reset; export CODEX_RESULT=changed; run ok
has "$TEST_LOG" 'enroll_host.py enroll --server'
reset; run ok
absent "$TEST_LOG" provision_optional.py
for harness in pi claude-native; do
  reset; export READY_HARNESSES="$harness"; run ok
  has "$TEST_LOG" "--harness $harness"
  has "$TEST_LOG" provision_codex.py
  reset; export READY_HARNESSES="$harness" OPTIONAL_FAIL=1; run bad
  absent "$TEST_LOG" 'start omnigent.service'
  absent "$TEST_LOG" enroll_host.py
done
reset
mv "$HOME/.local/bin/systemctl" "$HOME/.local/bin/systemctl-disabled"
if (run ok) > "$scratch/fixture-output" 2>&1; then fail 'missing worker fixture accepted'; fi
has "$scratch/fixture-output" 'missing or changed worker fixture systemctl'
[[ ! -s "$TEST_LOG" ]] || fail 'missing fixture reached runner'
checks=$((checks + 1))
reset; run ok
has "$TEST_LOG" "--provider-input $scratch/provider-input"
reset; export ENROLL_FAIL=1; run bad
has "$scratch/output" 'Persistent worker enrollment failed'
reset; run ok
unit="$OMNIGENT_TEST_UNIT_DIR/omnigent.service"
has "$unit" 'server --host 127.0.0.1 --port 6767'
has "$unit" 'Environment="OMNIGENT_FEATURES=usage_page"'
absent "$unit" 'ExecStartPre='
has "$unit" "$HOME/.nvm/versions/node/v22.1.0/bin:$HOME/.local/bin"
has "$TEST_LOG" '--upgrade --link-mode copy'
absent "$TEST_LOG" '--force'; absent "$TEST_LOG" '--reinstall'
export ACTIVE=1 LISTENER='LISTEN 0 128 127.0.0.1:6767 0.0.0.0:* users:(("omni",pid=123,fd=3))'
: > "$TEST_LOG"; run ok
absent "$TEST_LOG" daemon-reload; absent "$TEST_LOG" restart; absent "$TEST_LOG" ' start '
export PICKER_RESULT=changed
: > "$TEST_LOG"; run ok; has "$TEST_LOG" 'restart omnigent.service'
export PICKER_RESULT=unchanged
: > "$TEST_LOG"; run ok; absent "$TEST_LOG" 'restart omnigent.service'
export READY_HARNESSES=claude-native OPTIONAL_RESULT=changed
: > "$TEST_LOG"; run ok; has "$TEST_LOG" 'restart omnigent.service'
export OPTIONAL_RESULT=unchanged
: > "$TEST_LOG"; run ok; absent "$TEST_LOG" 'restart omnigent.service'
unset READY_HARNESSES OPTIONAL_RESULT
export PACKAGE_CHANGE=1; : > "$TEST_LOG"; run ok
has "$TEST_LOG" restart; absent "$TEST_LOG" daemon-reload
unset PACKAGE_CHANGE
# Root orchestration owns active-endpoint refusal; this phase only provisions tools/state.
for var in MISSING_PYTHON OLD_PYTHON; do
  reset; export "$var=1"; run bad; absent "$TEST_LOG" 'tool install'
done
reset
mkdir -p "$scratch/no-uv"
for cmd in bash basename dirname id awk sed hostname env; do ln -s "$(command -v "$cmd")" "$scratch/no-uv/$cmd"; done
for cmd in systemctl ss; do ln -s "$TEST_BIN/$cmd" "$scratch/no-uv/$cmd"; done
mv "$HOME/.local/bin/uv" "$HOME/.local/bin/uv-disabled"
saved_path="$PATH"; export PATH="$scratch/no-uv"
run bad
export PATH="$saved_path"
has "$scratch/output" 'uv missing'; absent "$TEST_LOG" 'tool install'
reset; export INSTALL_FAIL=1; run bad install; absent "$scratch/output" OMNIGENT_TOOL_BIN; [[ ! -e "$OMNIGENT_TEST_UNIT_DIR/omnigent.service" ]] || fail 'wrote unit after failed install'
reset; export VERIFY_FAIL=1; run bad verify; [[ ! -e "$OMNIGENT_TEST_UNIT_DIR/omnigent.service" ]] || fail 'wrote invalid unit'; absent "$TEST_LOG" daemon-reload
reset; chmod -x "$HOME/.nvm/versions/node/v22.1.0/bin/node"; run bad node; absent "$TEST_LOG" 'tool install'
# Foreign system units/listeners are refused by root preflight, not the tool renderer.
for host in '0.0.0.0' '192.168.1.10' 'localhost' 'bad;touch' 'a%h' 'a..b' '256.0.0.1' '-host' '$(id)' 'a b'; do
  reset; printf 'omnigent:\n  host: %s\n' "$host" >> "$BOOTSTRAP_CONFIG_FILE"; run bad; absent "$TEST_LOG" 'tool install'
done
for port in 0 65536 '-1' 'abc'; do
  reset; printf 'omnigent:\n  port: %s\n' "$port" >> "$BOOTSTRAP_CONFIG_FILE"; run bad; absent "$TEST_LOG" 'tool install'
done
reset; export POST_LISTENER='LISTEN 0 128 0.0.0.0:6767 0.0.0.0:* users:(("omni",pid=123,fd=3))'; run ok
for flag in false omitted; do
  reset; printf 'capabilities:\n' > "$BOOTSTRAP_CONFIG_FILE"
  [[ "$flag" == omitted ]] || printf '  omnigent: false\n' >> "$BOOTSTRAP_CONFIG_FILE"
  OMNIGENT_TEST_ROOT_ID=1 bash "$repo/init.sh" 63-omnigent > "$scratch/output" 2>&1 || fail 'root runner skip failed'
  has "$scratch/output" 'capability not enabled'; [[ ! -s "$TEST_LOG" ]] || fail 'skip invoked tool'; checks=$((checks + 1))
done
reset; export START_FAIL=1; run bad
# Provider rendering: unit loads the env file; env changes restart the service.
reset; run ok
has "$OMNIGENT_TEST_UNIT_DIR/omnigent.service" 'EnvironmentFile=-/var/lib/omnigent/config/env'
reset; run ok
export ACTIVE=1 LISTENER='LISTEN 0 128 127.0.0.1:6767 0.0.0.0:* users:(("omni",pid=123,fd=3))' CONF_PROVIDERS=1
printf 'omnigent:\n  providers:\n    Azure_AI:\n      kind: gateway\n' >> "$BOOTSTRAP_CONFIG_FILE"
: > "$TEST_LOG"; run ok
has "$TEST_LOG" restart
[[ -f "$HOME/config/env" ]] || fail 'mock env file not rendered'
reset; export RENDER_FAIL=1; run bad
[[ ! -e "$OMNIGENT_TEST_UNIT_DIR/omnigent.service" ]] || fail 'wrote unit after failed render'

# Central Caddy selection: absence is distinct from every discovery failure.
reset; central_present; run bad
has "$scratch/output" 'set omnigent.caddy.hostname'; absent "$TEST_LOG" 'tool install'
reset; printf 'omnigent:\n  caddy:\n    mode: required\n' >> "$BOOTSTRAP_CONFIG_FILE"; run bad
has "$scratch/output" 'required'; absent "$TEST_LOG" 'tool install'
reset; printf 'omnigent:\n  caddy:\n    hostname: omni.example.invalid\n' >> "$BOOTSTRAP_CONFIG_FILE"; run bad
has "$scratch/output" 'absent'; absent "$TEST_LOG" 'tool install'
reset; printf 'omnigent:\n  caddy:\n    mode: disabled\n    hostname: omni.example.invalid\n' >> "$BOOTSTRAP_CONFIG_FILE"; run bad
absent "$TEST_LOG" 'caddy-route'; absent "$TEST_LOG" 'tool install'
for mode in stopped malformed symlink; do
  reset; central_present
  case "$mode" in
    stopped) /usr/bin/python3 -c 'import json,sys; p=sys.argv[1]; v=json.load(open(p)); v["status"]["running"]=False; open(p,"w").write(json.dumps(v))' "$OMNIGENT_CENTRAL_JSON" ;;
    malformed) printf '{broken' > "$OMNIGENT_CENTRAL_JSON" ;;
    symlink) mv "$OMNIGENT_CENTRAL_JSON" "$scratch/central/real.json"; ln -s "$scratch/central/real.json" "$OMNIGENT_CENTRAL_JSON" ;;
  esac
  run bad; absent "$scratch/output" OMNIGENT_TOOL_BIN
done
# Integrated activation binds only the freshly probed default-bridge gateway.
for mode in auto required; do
  reset; central_present; integrated_conf "$mode"; run ok
  has "$TEST_LOG" 'enroll_host.py enroll --server https://omni.example.invalid'
  unit="$OMNIGENT_TEST_UNIT_DIR/omnigent.service"
  has "$unit" 'server --host 172.17.0.1 --port 6767'
  has "$unit" 'Environment="OMNIGENT_FEATURES=usage_page"'
  has "$unit" 'ExecStartPre=+/usr/bin/python3'
  has "$unit" 'gate --hostname omni.example.invalid --bind 172.17.0.1 --port 6767'
  has "$unit" '--route-app omnigent --firewall-app omnigent'
  OMNIGENT_TEST_ROOT_ID=1 /usr/bin/python3 "$repo/init.d/63-omnigent/caddy_preflight.py" gate \
    --hostname omni.example.invalid --bind 172.17.0.1 --port 6767 \
    --route-app omnigent --firewall-app omnigent --caddy-route "$TEST_BIN/caddy-route" \
    --firewall-rule "$TEST_BIN/firewall-rule" || fail 'integrated ExecStartPre guard failed'
  checks=$((checks + 1))
  has "$TEST_LOG" 'caddy-route topology --json'; has "$TEST_LOG" 'firewall-rule inspect omnigent --json'
done
reset; central_present; integrated_conf; printf '  host: 172.17.0.2\n' >> "$BOOTSTRAP_CONFIG_FILE"
run bad hostmismatch
has "$scratch/output" 'exactly'; absent "$TEST_LOG" 'tool install'
reset; central_present; printf 'omnigent:\n  caddy:\n    hostname: 192.0.2.10\n' >> "$BOOTSTRAP_CONFIG_FILE"; run bad; absent "$TEST_LOG" 'tool install'
reset; central_present; printf 'omnigent:\n  caddy:\n    hostname: 2001:db8::10\n' >> "$BOOTSTRAP_CONFIG_FILE"; run bad; absent "$TEST_LOG" 'tool install'
reset; central_present; integrated_conf; export TOPOLOGY_FAIL=1; run bad topology; absent "$TEST_LOG" 'tool install'
# Selection preflight exercises endpoint discovery; foreign unit/listener cases are root tests.
reset; central_present; integrated_conf
OMNIGENT_TEST_ROOT_ID=1 bash "$repo/init.d/63-omnigent/user-run.sh" preflight > "$scratch/output" 2>&1 || fail 'selection preflight failed'
has "$scratch/output" 'OMNIGENT_HOST=172.17.0.1'; has "$scratch/output" 'OMNIGENT_INTEGRATED=true'
[[ ! -e "$OMNIGENT_TEST_UNIT_DIR/omnigent.service" ]] || fail 'preflight wrote unit'
absent "$TEST_LOG" 'tool install'; absent "$TEST_LOG" render_config.py; absent "$TEST_LOG" daemon-reload; absent "$TEST_LOG" ' start '
checks=$((checks + 1))
reset; central_present; integrated_conf; run ok; export ACTIVE=1 LISTENER='LISTEN 0 128 172.17.0.1:6767 0.0.0.0:* users:(("omni",pid=123,fd=3))'
json_change TOPOLOGY_JSON 'value["default_bridge_gateway"]="172.17.0.9"; value["host_gateway"]="172.17.0.9"'
run bad endpoint-change

# Fresh protection requires exact app/port/interface/caller/source identity.
for field in status journal tombstone caller interface sources purpose port observed malformed; do
  reset; central_present; integrated_conf
  case "$field" in
    status) export TOPOLOGY_FAIL=1 ;;
    journal) export TOPOLOGY_FAIL=1 ;;
    tombstone) export TOPOLOGY_FAIL=1 ;;
    caller) export TOPOLOGY_FAIL=1 ;;
    interface) export TOPOLOGY_FAIL=1 ;;
    sources) export TOPOLOGY_FAIL=1 ;;
    purpose) export TOPOLOGY_FAIL=1 ;;
    port) export TOPOLOGY_FAIL=1 ;;
    observed) export TOPOLOGY_FAIL=1 ;;
    malformed) export TOPOLOGY_FAIL=1 ;;
  esac
  run bad; absent "$scratch/output" OMNIGENT_TOOL_BIN
done
reset; central_present; integrated_conf; export FIREWALL_FAIL=1 ACTIVE=1 LISTENER='LISTEN 0 128 172.17.0.1:6767 0.0.0.0:* users:(("omni",pid=123,fd=3))'; run bad
has "$scratch/output" 'Active foreign Omnigent service'; absent "$TEST_LOG" 'tool install'; absent "$TEST_LOG" ' stop '
# Route identity, source gate, effective state and transaction freshness are strict.
for field in hostname bind source duplicate pending recovery drift unavailable; do
  reset; central_present; integrated_conf
  case "$field" in
    hostname) export TOPOLOGY_FAIL=1 ;;
    bind) export TOPOLOGY_FAIL=1 ;;
    source) export TOPOLOGY_FAIL=1 ;;
    duplicate) export TOPOLOGY_FAIL=1 ;;
    pending) export TOPOLOGY_FAIL=1 ;;
    recovery) export TOPOLOGY_FAIL=1 ;;
    drift) export TOPOLOGY_FAIL=1 ;;
    unavailable) export ROUTES_FAIL=1; export TOPOLOGY_FAIL=1 ;;
  esac
  run bad; absent "$scratch/output" OMNIGENT_TOOL_BIN
done
reset; central_present; integrated_conf; export ROUTES_DELAY=6 TOPOLOGY_FAIL=1; run bad
has "$scratch/output" 'Fresh Central Caddy topology inspection failed'; absent "$TEST_LOG" 'tool install'
reset; central_present; integrated_conf; export FIREWALL_FAIL_CALL=2; run bad
has "$TEST_LOG" 'tool install'; absent "$TEST_LOG" 'start omnigent.service'; absent "$TEST_LOG" restart
reset; central_present; integrated_conf; export ROUTES_FAIL_CALL=2; run bad
has "$TEST_LOG" 'tool install'; absent "$TEST_LOG" 'start omnigent.service'; absent "$TEST_LOG" restart
# Same-endpoint integrated reruns are no-ops; migration uses new identities only.
reset; central_present; integrated_conf; run ok; export ACTIVE=1 LISTENER='LISTEN 0 128 172.17.0.1:6767 0.0.0.0:* users:(("omni",pid=123,fd=3))'
: > "$TEST_LOG"; run ok; absent "$TEST_LOG" daemon-reload; absent "$TEST_LOG" restart
reset; central_present; integrated_conf; printf '    route_app: omni-next\n    firewall_app: omni-next\n' >> "$BOOTSTRAP_CONFIG_FILE"
json_change FIREWALL_JSON 'value["app"]="omni-next"; value["policy"]["app"]="omni-next"'
json_change ROUTES_JSON 'value["routes"][0]["app"]="omni-next"'
run ok; absent "$TEST_LOG" 'caddy-route deny'; absent "$TEST_LOG" 'deregister'
# Pinned runner config also owns provider and adjacent dotenv resolution.
reset
printf 'this is not the pinned config\n' > "$repo/$(hostname).conf.yml"
run ok
has "$TEST_LOG" "--bootstrap-conf $BOOTSTRAP_CONFIG_FILE"
has "$TEST_LOG" "--provider-input $scratch/provider-input"
checks=$((checks + 1))
# Direct renderer scenarios with the real omnigent tool interpreter, when present.
real_python="$REAL_HOME/.local/share/uv/tools/omnigent/bin/python"
if [[ -x "$real_python" ]]; then
  "$real_python" -m unittest discover -s "$ROOT/init.d/63-omnigent/tests" -p 'test_regressions.py' || fail 'renderer/preflight regressions failed'
  direct="$scratch/direct"
  mkdir -p "$direct"
  cat > "$direct/conf.yml" <<'EOF'
capabilities:
  omnigent: true
omnigent:
  providers:
    Azure_AI:
      kind: gateway
      default: true
      openai:
        base_url: $AZURE_OPENAI_BASE_URL
        api_key_ref: env:AZURE_OPENAI_API_KEY
        wire_api: responses
        models:
          default: gpt-6.1-sol
    ollama:
      kind: local
      openai:
        base_url: http://192.0.2.10:11434/v1
        api_key: ollama
        wire_api: chat
        models:
          default: llama3.3
EOF
  printf 'AZURE_OPENAI_API_KEY=test-placeholder\nAZURE_OPENAI_BASE_URL=https://example.openai.azure.com/openai/v1/\n' > "$direct/.env"
  render() {
    env -u AZURE_OPENAI_API_KEY -u AZURE_OPENAI_BASE_URL \
      -u OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME -u OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD \
      "$real_python" "$ROOT/init.d/63-omnigent/render_config.py" \
      --bootstrap-conf "$direct/conf.yml" --config "$direct/config.yaml" \
      --env-file "$direct/env" --dotenv "$direct/.env" --state "$direct/state"
  }
  render > "$direct/out1" || fail 'direct render failed'
  has "$direct/out1" 'RESULT: changed'
  has "$direct/config.yaml" 'kind: gateway'; has "$direct/config.yaml" 'kind: local'
  has "$direct/config.yaml" 'env:AZURE_OPENAI_API_KEY'
  absent "$direct/config.yaml" 'test-placeholder'
  has "$direct/env" 'AZURE_OPENAI_API_KEY=test-placeholder'
  has "$direct/env" 'AZURE_OPENAI_BASE_URL=https://example.openai.azure.com/openai/v1/'
  printf 'AZURE_OPENAI_API_KEY=second-placeholder\nAZURE_OPENAI_BASE_URL=https://second.invalid/\n' >> "$direct/.env"
  render > /dev/null || fail 'duplicate dotenv render failed'
  has "$direct/env" 'AZURE_OPENAI_API_KEY=test-placeholder'
  absent "$direct/env" 'second-placeholder'; absent "$direct/env" 'second.invalid'
  checks=$((checks + 1))
  [[ "$(stat -c %a "$direct/env")" == 600 ]] || fail 'env file mode not 0600'
  render > "$direct/out2" || fail 'direct rerender failed'
  has "$direct/out2" 'RESULT: unchanged'
  printf 'other: value\n' >> "$direct/config.yaml"
  render > /dev/null || fail 'render with user extras failed'
  has "$direct/config.yaml" 'other: value'
  mv "$direct/.env" "$direct/previous.env"; render > "$direct/out3" 2>&1 && fail 'missing env value accepted'
  has "$direct/out3" 'AZURE_OPENAI_API_KEY'
  # Convergence: dropping a managed provider removes it; unmanaged extras stay.
  printf 'AZURE_OPENAI_API_KEY=test-placeholder\nAZURE_OPENAI_BASE_URL=https://example.openai.azure.com/openai/v1/\n' > "$direct/.env"
  python3 - "$direct/conf.yml" <<'EOF'
import re, sys
path = sys.argv[1]
text = open(path).read()
text = text[:text.index("    ollama:")]
open(path, "w").write(text)
EOF
  render > /dev/null || fail 'convergence render failed'
  absent "$direct/config.yaml" 'ollama'
  has "$direct/config.yaml" 'kind: gateway'; has "$direct/config.yaml" 'other: value'
  checks=$((checks + 1))
  # Optional admin seed survives no-provider, provider and idempotent rerenders.
  mkdir -p "$direct/admin"
  printf 'capabilities:\n  omnigent: true\n' > "$direct/admin/conf.yml"
  printf 'OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME=test-admin\nOMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD=test-password\n' > "$direct/admin/.env"
  admin_render() {
    env -u OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME -u OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD \
      "$real_python" "$ROOT/init.d/63-omnigent/render_config.py" \
      --bootstrap-conf "$direct/admin/conf.yml" --config "$direct/admin/config.yaml" \
      --env-file "$direct/admin/env" --dotenv "$direct/admin/.env" --state "$direct/admin/state"
  }
  admin_render > "$direct/admin/out1" || fail 'admin-only render failed'
  has "$direct/admin/env" 'OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME=test-admin'
  has "$direct/admin/env" 'OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD=test-password'
  [[ "$(stat -c %a "$direct/admin/env")" == 600 ]] || fail 'admin env mode not 0600'
  admin_render > "$direct/admin/out2" || fail 'admin rerender failed'
  has "$direct/admin/out2" 'RESULT: unchanged'
  printf 'AZURE_OPENAI_API_KEY=test-placeholder\nAZURE_OPENAI_BASE_URL=https://example.openai.azure.com/openai/v1/\n' >> "$direct/admin/.env"
  cp "$direct/conf.yml" "$direct/admin/conf.yml"
  admin_render > /dev/null || fail 'admin/provider rerender failed'
  has "$direct/admin/env" 'OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME=test-admin'
  has "$direct/admin/env" 'AZURE_OPENAI_API_KEY=test-placeholder'
  checks=$((checks + 1))
  printf 'OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME=test-admin\n' > "$direct/admin/.env"
  admin_render > "$direct/admin/out3" 2>&1 && fail 'unpaired admin seed accepted'
  has "$direct/admin/out3" 'OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD'
  checks=$((checks + 1))
else
  echo 'SKIP: real omnigent tool interpreter unavailable; direct renderer scenarios skipped'
fi
for values in defaults configured empty; do
  reset
  case "$values" in
    configured) printf 'omnigent:\n  host: "127.0.0.1"\n  port: "7777"\n' >> "$BOOTSTRAP_CONFIG_FILE"; expected='127.0.0.1:7777' ;;
    empty) printf 'omnigent:\n  host: ""\n  port: ""\n' >> "$BOOTSTRAP_CONFIG_FILE"; expected=':6767' ;;
    *) expected=':6767' ;;
  esac
  actual="$(bash -c '. "$1"; printf "%s:%s" "$(get_omnigent_conf host "")" "$(get_omnigent_conf port 6767)"' bash "$repo/init.d/lib/conf.sh")"
  [[ "$actual" == "$expected" ]] || fail 'getter parsing/default mismatch'; checks=$((checks + 1))
done

# Root orchestration uses the real runner and step with a mocked runuser/root
# boundary. No privileged command, real service or host registration is used.
reset
if bash "$repo/init.d/63-omnigent/user-run.sh" preflight > "$scratch/output" 2>&1; then
  fail 'non-root infrastructure preflight accepted'
fi
has "$scratch/output" 'must be run as root'
absent "$TEST_LOG" systemctl; absent "$TEST_LOG" caddy-route
checks=$((checks + 1))
reset
if OMNIGENT_TEST_ROOT_ID=1 bash "$repo/init.d/63-omnigent/user-run.sh" install > "$scratch/output" 2>&1; then
  fail 'root tool/provider provisioning accepted'
fi
has "$scratch/output" 'must NOT be run as root'
absent "$TEST_LOG" 'tool install'
checks=$((checks + 1))
reset; central_present; integrated_conf
env OMNIGENT_SERVICE_ROLE=runner OMNIGENT_PROVIDER_INPUT="$scratch/provider-input" \
  bash "$repo/init.d/63-omnigent/user-run.sh" install > "$scratch/output" 2>&1 || fail 'isolated service provisioning failed'
absent "$TEST_LOG" caddy-route; absent "$TEST_LOG" systemctl; absent "$TEST_LOG" 'ss -H'
checks=$((checks + 1))
if [[ -f "$repo/$(hostname).conf.yml" ]]; then
  mv "$repo/$(hostname).conf.yml" "$scratch/previous-host.conf.yml"
fi
run_root() {
  local expected="$1" status=0
  check_fixtures
  env OMNIGENT_TEST_ROOT_ID=1 OMNIGENT_TEST_MODE=1 \
    OMNIGENT_TEST_DEPLOY_HOME="$scratch/operator-home" OMNIGENT_TEST_PATH="$PATH" \
    OMNIGENT_TEST_SERVER_HOME="$scratch/server-home" OMNIGENT_TEST_RUNNER_HOME="$HOME" \
    OMNIGENT_TEST_UNIT_DIR="$OMNIGENT_TEST_UNIT_DIR" OMNIGENT_SYSTEM_UNIT_DIR="$OMNIGENT_TEST_UNIT_DIR" \
    OMNIGENT_TEST_RUNTIME_DIR="$scratch/runtime" \
    OMNIGENT_TEST_STATE_DIR="$scratch/state-${HOME##*/}" \
    BOOTSTRAP_USER="$REAL_USER" \
    bash "$repo/init.sh" 63-omnigent > "$scratch/output" 2>&1 || status=$?
  if [[ "$expected" == ok ]]; then [[ "$status" == 0 ]] || fail 'unexpected root failure'; else [[ "$status" != 0 ]] || fail 'unexpected root success'; fi
  checks=$((checks + 1))
}
[[ ! -e "$ROOT/init.d/08-omnigent-deps" && ! -e "$ROOT/user/init.d/45-omnigent" ]] || fail 'retired Omnigent steps remain'
reset; run_root ok
has "$TEST_LOG" '20-python/run.sh'; has "$TEST_LOG" '35-node/run.sh'
has "$TEST_LOG" "service-home=$scratch/server-home"; has "$TEST_LOG" 'user-run.sh install'
absent "$TEST_LOG" 'user-run.sh preflight'
/usr/bin/python3 - "$TEST_LOG" <<'EOF' || fail 'root orchestration order'
import sys
text = open(sys.argv[1]).read()
positions = [text.index(value) for value in ("ss -H -ltnp", "20-python/run.sh", "35-node/run.sh", "user-run.sh install")]
assert positions == sorted(positions)
EOF
absent "$TEST_LOG" 'caddy-route topology'; absent "$TEST_LOG" 'firewall-rule add'; absent "$TEST_LOG" 'register-private'
[[ "$(stat -c %u "$OMNIGENT_TEST_UNIT_DIR/omnigent.service")" == "$(/usr/bin/id -u "$REAL_USER")" ]] || fail 'system unit not root-owned in mocked boundary'
has "$TEST_LOG" '--provider-input'
absent "$TEST_LOG" 'OMNIGENT_PROVIDER_DOTENV='
absent "$TEST_LOG" synthetic-provider; absent "$scratch/output" synthetic-provider
[[ ! -e "$HOME/config/.provider-input" && ! -e "$HOME/config/.runner-invite" ]] || fail 'protected handoffs retained after success'
# Exercise both production-rendered units with the actual offline verifier.
if [[ -x /usr/bin/systemd-analyze ]]; then
  reset; export REAL_SYSTEMD_VERIFY=1; run_root ok
  reset; central_present; integrated_conf; export REAL_SYSTEMD_VERIFY=1; run_root ok
  has "$OMNIGENT_TEST_UNIT_DIR/omnigent.service" 'ExecStartPre=+/usr/bin/python3'
  has "$OMNIGENT_TEST_UNIT_DIR/omnigent.service" 'User=omnigent'
  has "$OMNIGENT_TEST_UNIT_DIR/omnigent-host.service" 'User=omnigent-runner'
else
  echo 'SKIP: systemd-analyze unavailable; real system-unit verification skipped'
fi
for prerequisite in 20 35; do
  reset; export PREREQUISITE_FAIL="$prerequisite"; run_root bad
  absent "$TEST_LOG" 'tool install'; absent "$TEST_LOG" 'caddy-route topology'; absent "$TEST_LOG" 'firewall-rule add'
done
reset; central_present; integrated_conf; rm "$HOME/.mock-ufw-registered"; run_root ok
has "$scratch/output" '_acme-challenge.omni.example.invalid CNAME acme-account.example.invalid'
has "$scratch/output" 'public CNAME verified'
has "$TEST_LOG" 'firewall-rule validate omnigent'; has "$TEST_LOG" 'firewall-rule preview omnigent'
has "$TEST_LOG" 'validate-private omnigent'; has "$TEST_LOG" 'firewall-rule add omnigent'; has "$TEST_LOG" 'ufw allow in on br-edge from 172.24.0.2 to 172.17.0.1 port 6767'; has "$TEST_LOG" 'register-private omnigent'
/usr/bin/python3 - "$TEST_LOG" <<'EOF' || fail 'firewall/route/activation ordering'
import sys
text = open(sys.argv[1]).read()
positions = [text.index(value) for value in ("firewall-rule validate", "validate-private", "firewall-rule add", "ufw allow", "register-private", "user-run.sh install")]
assert positions == sorted(positions)
assert "user-run.sh install" in text[text.index("register-private"):]
EOF
state="$scratch/state-${HOME##*/}"
has "$state/omnigent.private-route.json" '"allowed_sources": []'; has "$state/omnigent.firewall.json" '"caddy_host_backend"'
[[ "$(stat -c %a "$state/omnigent.private-route.json")" == 600 && "$(stat -c %a "$state/omnigent.firewall.json")" == 600 ]] || fail 'policy artifact modes'
export ACTIVE=1 LISTENER='LISTEN 0 128 172.17.0.1:6767 0.0.0.0:* users:(("omni",pid=123,fd=3))'
: > "$TEST_LOG"; run_root ok; absent "$TEST_LOG" daemon-reload; absent "$TEST_LOG" 'restart omnigent.service'; absent "$TEST_LOG" 'ufw allow'
reset; central_present; integrated_conf; rm "$HOME/.mock-ufw-registered"; export UFW_ALLOW_FAIL=1; run_root bad
has "$TEST_LOG" 'firewall-rule add omnigent'; absent "$TEST_LOG" 'register-private'; absent "$TEST_LOG" 'tool install'
for failure in firewall route; do
  reset; central_present; integrated_conf
  if [[ "$failure" == firewall ]]; then export FIREWALL_REGISTER_FAIL=1; else export ROUTE_REGISTER_FAIL=1; fi
  run_root bad; absent "$TEST_LOG" 'tool install'; absent "$TEST_LOG" 'start omnigent.service'; absent "$TEST_LOG" 'caddy-route deny'; absent "$TEST_LOG" deregister
  [[ ! -e "$OMNIGENT_TEST_UNIT_DIR/omnigent.service" ]] || fail "unit written after $failure registration failure"
done
reset; central_present; integrated_conf; export ROUTE_REGISTER_FAIL=1; run_root bad
has "$TEST_LOG" 'firewall-rule add omnigent'; absent "$TEST_LOG" 'tool install'
reset; central_present; integrated_conf; export FIREWALL_FAIL_CALL=1; run_root bad
absent "$TEST_LOG" 'tool install'; absent "$TEST_LOG" 'start omnigent.service'
# Public DNS-01 guidance never exposes credentials or blocks the private service.
reset; central_present; integrated_conf; export OMNIGENT_TEST_DNS_STATUS=missing; run_root ok
has "$scratch/output" 'public CNAME is ABSENT'
has "$scratch/output" 'private service remains active'
has "$scratch/output" 'Caddy acquires and renews the certificate; Omnigent does not.'
reset; central_present; integrated_conf; printf '{}\n' > "$OMNIGENT_ACME_CONFIG"; run_root bad
absent "$TEST_LOG" 'firewall-rule add'; absent "$TEST_LOG" 'register-private'; absent "$TEST_LOG" 'tool install'
# Existing tombstones/denied routes and pending recovery refuse before add.
reset; central_present; integrated_conf
json_change FIREWALL_REGISTRY_JSON 'value["desired"]["apps"]["omnigent"]["tombstone"]=True'
run_root bad; absent "$TEST_LOG" 'firewall-rule add'; absent "$TEST_LOG" 'tool install'
reset; central_present; integrated_conf; export ROUTE_REGISTRY_JSON="$ROUTES_JSON"
json_change ROUTE_REGISTRY_JSON 'value["routes"][0]["intent"]="deny"'
run_root bad; absent "$TEST_LOG" 'firewall-rule add'; absent "$TEST_LOG" 'tool install'
reset; central_present; integrated_conf; export ROUTE_REGISTRY_JSON="$ROUTES_JSON"
json_change ROUTE_REGISTRY_JSON 'value["pending_recovery"]=True'
run_root bad; absent "$TEST_LOG" 'firewall-rule add'; absent "$TEST_LOG" 'tool install'
# A fresh route may complete after an already matching firewall registration.
reset; central_present; integrated_conf; export ROUTE_REGISTRY_JSON='{"status":"effective","pending_recovery":false,"pending_provision":false,"routes":[]}'
run_root ok; has "$TEST_LOG" 'register-private omnigent'; has "$TEST_LOG" 'tool install'
# The exact legacy full-overlay route migrates without changing its identity.
reset; central_present; integrated_conf; export ROUTE_REGISTRY_JSON="$ROUTES_JSON"
json_change ROUTE_REGISTRY_JSON 'value["routes"][0]["allowed_sources"]=["100.64.0.0/10"]'
run_root ok; has "$TEST_LOG" 'register-private omnigent'; has "$TEST_LOG" 'tool install'

echo "PASS: $checks isolated scenarios; scratch retained at $scratch"
