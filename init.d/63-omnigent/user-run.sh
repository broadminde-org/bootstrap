#!/usr/bin/env bash
set -euo pipefail
# This script is invoked only through root 63-omnigent's scrubbed runuser
# boundary. It deliberately sources the non-root user-tier common library.
# shellcheck disable=SC1091
. "$(dirname "$0")/../../user/init.d/lib/common.sh"

mode="${1:-install}"
[[ "$mode" == preflight || "$mode" == install ]] || {
  echo 'ERROR: user-run.sh accepts only preflight or install.' >&2; exit 1;
}
step_dir="$(cd "$(dirname "$0")" && pwd)"
preflight="$step_dir/caddy_preflight.py"
central_json="${OMNIGENT_CENTRAL_JSON:-/opt/infra/caddy/central.json}"
caddy_route="${OMNIGENT_CADDY_ROUTE:-/usr/local/bin/caddy-route}"
firewall_rule="${OMNIGENT_FIREWALL_RULE:-/usr/local/sbin/firewall-rule}"
active=false
die() {
  echo "ERROR: $*" >&2
  if [[ "$active" == true ]]; then
    echo 'Omnigent was already running; it was not stopped or quarantined.' >&2
  fi
  exit 1
}
safe_path() { [[ "$1" =~ ^/[a-zA-Z0-9_./-]+$ ]] || die "Unsupported unsafe path: $1"; }
systemctl --user show-environment >/dev/null || die 'User manager unavailable; log in as the deploy user with a working user bus.'

host="$(get_omnigent_conf host "")"
port="$(get_omnigent_conf port 6767)"
caddy_mode="$(get_omnigent_caddy_conf mode auto)"
hostname="$(get_omnigent_caddy_conf hostname "")"
route_app="$(get_omnigent_caddy_conf route_app omnigent)"
firewall_app="$(get_omnigent_caddy_conf firewall_app omnigent)"
[[ "$caddy_mode" == auto || "$caddy_mode" == disabled || "$caddy_mode" == required ]] || die 'Invalid omnigent.caddy.mode; use auto, disabled or required.'
if [[ ! "$port" =~ ^[0-9]{1,5}$ ]] || (( 10#$port < 1 || 10#$port > 65535 )); then die 'Invalid omnigent.port.'; fi
port=$((10#$port))
[[ "$route_app" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ && "$route_app" != *-wildcard ]] || die 'Invalid omnigent.caddy.route_app.'
[[ "$firewall_app" =~ ^[a-z][a-z0-9_-]{0,47}$ ]] || die 'Invalid omnigent.caddy.firewall_app.'
if [[ -n "$hostname" ]]; then
  /usr/bin/python3 "$preflight" hostname --hostname "$hostname" >/dev/null || die 'Invalid omnigent.caddy.hostname.'
fi
if [[ -n "$host" ]]; then
  [[ "$host" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || die 'omnigent.host accepts only 127.0.0.1 standalone or the discovered numeric default-bridge gateway; remove legacy wildcard/LAN binds and follow the migration guide.'
  IFS=. read -ra host_octets <<< "$host"
  for octet in "${host_octets[@]}"; do
    if [[ ! "$octet" =~ ^[0-9]{1,3}$ ]] || (( 10#$octet > 255 )); then die 'Invalid omnigent.host IPv4 address.'; fi
  done
fi

integrated=false
if [[ "$caddy_mode" == disabled ]]; then
  [[ -z "$hostname" && "$route_app" == omnigent && "$firewall_app" == omnigent ]] || die 'Disabled Caddy mode contradicts supplied integration settings.'
else
  discovery="$(/usr/bin/python3 "$preflight" discovery "$central_json")" || die 'Central Caddy discovery is inaccessible, malformed, stopped or incompatible.'
  if [[ "$discovery" == absent ]]; then
    [[ "$caddy_mode" != required ]] || die 'Central Caddy is required but its discovery file is absent.'
    [[ -z "$hostname" && "$route_app" == omnigent && "$firewall_app" == omnigent ]] || die 'Central Caddy is absent; remove integration settings or set omnigent.caddy.mode: required.'
  elif [[ "$discovery" == present ]]; then
    [[ -n "$hostname" ]] || die 'Central Caddy is present; set omnigent.caddy.hostname and optional app identities, or explicitly select disabled mode.'
    integrated=true
  else
    die 'Unexpected Central Caddy discovery response.'
  fi
fi
if [[ "$integrated" != true ]]; then
  [[ -z "$host" || "$host" == 127.0.0.1 ]] || die 'Standalone mode requires omitted/empty omnigent.host or 127.0.0.1; remove legacy wildcard/LAN binds and follow the migration guide.'
  host=127.0.0.1
fi

# Validate the owned unit and current listener before any tool/provider writes.
unit_dir="$HOME/.config/systemd/user"
unit="$unit_dir/omnigent.service"
for path in "$HOME" "$unit_dir"; do safe_path "$path"; done
[[ -d "$HOME" && ! -L "$HOME" && -O "$HOME" ]] || die 'Unsafe deploy home.'
if [[ -e "$HOME/.tmpdir" || -L "$HOME/.tmpdir" ]]; then
  [[ -d "$HOME/.tmpdir" && ! -L "$HOME/.tmpdir" && -O "$HOME/.tmpdir" ]] || die 'Unsafe user scratch directory ~/.tmpdir.'
else
  (umask 077 && mkdir "$HOME/.tmpdir") || die 'Cannot create user scratch directory ~/.tmpdir.'
fi
path="$unit"
while [[ "$path" != / ]]; do
  [[ ! -L "$path" ]] || die "Refusing symlink unit path: $path"
  path="$(dirname "$path")"
done
marker='# bootstrap-managed: init.d/63-omnigent'
retired_marker='# bootstrap-managed: user/init.d/45-omnigent'
if [[ -e "$unit" ]]; then
  if [[ ! -f "$unit" ]] || ! grep -Fxq "$marker" "$unit"; then
    if [[ ! -f "$unit" ]] || ! grep -Fxq "$retired_marker" "$unit"; then
      die 'Foreign omnigent.service; review manually.'
    fi
  fi
fi
fragment="$(systemctl --user show omnigent.service -p FragmentPath --value)"
[[ -z "$fragment" || "$fragment" == "$unit" ]] || die 'Foreign/vendor omnigent.service; review manually.'
dropins="$(systemctl --user show omnigent.service -p DropInPaths --value)"
[[ -z "$dropins" ]] || die 'Foreign omnigent.service drop-ins; review manually.'
if systemctl --user is-active --quiet omnigent.service; then active=true; fi
[[ "$active" != true || -f "$unit" ]] || die 'Active omnigent.service has no owned unit; review manually.'
pid="$(systemctl --user show omnigent.service -p MainPID --value)"

if [[ "$integrated" == true ]]; then
  [[ -x "$caddy_route" ]] || die 'caddy-route must be installed by root-tier Central Caddy provisioning.'
  topology_json="$(timeout 20s "$caddy_route" topology --json)" || die 'Fresh Central Caddy topology inspection failed.'
  topology="$(/usr/bin/python3 "$preflight" topology --topology "$topology_json")" || die 'Central Caddy topology is inconsistent or unsupported.'
  gateway="$(/usr/bin/python3 -c 'import json,sys; print(json.loads(sys.argv[1])["gateway"])' "$topology")"
  [[ -z "$host" || "$host" == "$gateway" ]] || die 'Integrated omnigent.host must be omitted/empty or exactly the discovered default-bridge IPv4 gateway.'
  host="$gateway"
fi

# Never restart an active listener onto a new endpoint. The operator must stop
# it explicitly after denying any old private route.
if [[ "$active" == true ]]; then
  exec_line="$(grep -E '^ExecStart=.*/omni server --host [^ ]+ --port [0-9]+$' "$unit")" || die 'Active owned unit has an unrecognized ExecStart endpoint.'
  [[ "$exec_line" =~ ^ExecStart=.*/omni\ server\ --host\ ([^\ ]+)\ --port\ ([0-9]+)$ ]] || die 'Cannot parse active Omnigent endpoint.'
  old_host="${BASH_REMATCH[1]}"
  old_port="${BASH_REMATCH[2]}"
  [[ "$old_host" == "$host" && "$old_port" == "$port" ]] || die "Active Omnigent endpoint $old_host:$old_port differs from selected $host:$port; deny the old private route if applicable and stop omnigent.service before migration."
fi

listeners="$(ss -H -ltnp "sport = :$port")" || die 'Cannot inspect listeners.'
check_listeners() {
  local line address rest socket_pid owned found=false
  while IFS= read -r line; do
    [[ -n "$line" ]] || continue
    found=true
    [[ "$active" == true && "$pid" =~ ^[1-9][0-9]*$ ]] || die "Port $port occupied; review manually."
    read -r -a socket_fields <<< "$line"
    address="${socket_fields[3]:-}"
    [[ "$address" == "$host:$port" ]] || die "Omnigent listener $address differs from selected $host:$port; deny any private route, stop the service and review manually."
    rest="$line"; owned=false
    while [[ "$rest" =~ pid=([0-9]+) ]]; do
      socket_pid="${BASH_REMATCH[1]}"
      [[ "$socket_pid" == "$pid" ]] || die "Foreign listener on port $port; review manually."
      owned=true
      rest="${rest#*pid="$socket_pid"}"
    done
    [[ "$owned" == true ]] || die "Cannot verify listener ownership on port $port."
  done <<< "$1"
  if [[ "$active" == true && "$found" != true ]]; then die "Active Omnigent has no listener on selected $host:$port; inspect service startup logs and do not expose a fallback listener."; fi
}
check_listeners "$listeners"

if [[ "$mode" == preflight ]]; then
  printf 'OMNIGENT_HOST=%s\n' "$host"
  printf 'OMNIGENT_PORT=%s\n' "$port"
  printf 'OMNIGENT_INTEGRATED=%s\n' "$integrated"
  printf 'OMNIGENT_HOSTNAME=%s\n' "$hostname"
  printf 'OMNIGENT_ROUTE_APP=%s\n' "$route_app"
  printf 'OMNIGENT_FIREWALL_APP=%s\n' "$firewall_app"
  exit 0
fi

if [[ "$integrated" == true ]]; then
  [[ -x "$firewall_rule" ]] || die 'firewall-rule must be installed by root-tier 62-firewall-rule before integrated activation.'
  /usr/bin/python3 "$preflight" gate --hostname "$hostname" --bind "$host" --port "$port" \
    --route-app "$route_app" --firewall-app "$firewall_app" --caddy-route "$caddy_route" \
    --firewall-rule "$firewall_rule" || die 'Integrated topology, firewall or private route preflight failed.'
fi

uv="$HOME/.local/bin/uv"
[[ -x "$uv" ]] || uv="$(command -v uv || true)"
[[ -n "$uv" && -x "$uv" ]] || die 'uv missing; run ./user/init.sh 20-python.'
request=cpython
[[ "$EE_PYTHON_VERSION" == latest ]] || request="cpython@$EE_PYTHON_VERSION"
python_bin="$("$uv" python find --no-project --system --managed-python --no-python-downloads --no-config "$request")" || die 'Managed CPython missing; run ./user/init.sh 20-python.'
"$python_bin" -c 'import sys; sys.exit(not (sys.implementation.name == "cpython" and sys.version_info >= (3, 12)))' || die 'Managed CPython 3.12+ required; run ./user/init.sh 20-python.'
[[ -f "$HOME/.nvm/nvm.sh" ]] || die 'nvm/Node missing; run ./user/init.sh 35-node.'
export NVM_DIR="$HOME/.nvm"
# shellcheck disable=SC1091
. "$NVM_DIR/nvm.sh" --no-use
node_version="$(nvm version default)" || die 'Node default missing; run ./user/init.sh 35-node.'
[[ "$node_version" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || die 'Node default missing; run ./user/init.sh 35-node.'
node_bin="$NVM_DIR/versions/node/$node_version/bin"
[[ -x "$node_bin/node" ]] || die 'Node missing; run ./user/init.sh 35-node.'
tool_bin="$("$uv" tool dir --bin --no-config)"
tool_root="$("$uv" tool dir --no-config)"
for path in "$node_bin" "$tool_bin" "$tool_root"; do safe_path "$path"; done
worker_path="$node_bin:$tool_bin:/usr/local/bin:/usr/bin:/bin"
export PATH="$worker_path"

echo 'Native harness readiness (separate from web-server readiness):'
tmux_version="$(tmux -V 2>/dev/null || true)"
if [[ "$tmux_version" =~ ^tmux\ ([0-9]+)\.([0-9]+) ]] && (( BASH_REMATCH[1] > 3 || (BASH_REMATCH[1] == 3 && BASH_REMATCH[2] >= 3) )); then
  echo 'tmux >=3.3 present.'
else
  echo 'tmux >=3.3 missing; ask the operator to run root step 05-packages.'
fi
if command -v bwrap >/dev/null; then echo 'bubblewrap present.'; else echo 'bubblewrap missing unexpectedly; root 63-omnigent installs it before this user phase.'; fi

# Inventory and tree metadata catch version, dependency and environment changes;
# hashing the uv receipt avoids recursively reading every installed file.
fingerprint() {
  "$uv" tool list --no-config || return 1
  if [[ -d "$tool_root/omnigent" ]]; then
    find "$tool_root/omnigent" -printf '%P %y %s %T@ %l\n' | LC_ALL=C sort
    if [[ -f "$tool_root/omnigent/uv-receipt.toml" ]]; then
      sha256sum "$tool_root/omnigent/uv-receipt.toml"
    fi
  fi
}
before="$(fingerprint)" || die 'Cannot fingerprint existing uv tools.'
"$uv" tool install --no-config --upgrade --link-mode copy --managed-python --no-python-downloads --python "$python_bin" omnigent
after="$(fingerprint)" || die 'Cannot fingerprint installed uv tools.'
[[ -x "$tool_bin/omni" ]] || die 'uv installation did not provide omni.'

# Provider rendering: nested omnigent.providers from the bootstrap conf is
# merged into ~/.omnigent/config.yaml by the tool's own interpreter (PyYAML +
# omnigent parser); referenced secrets are resolved from the process
# environment or repo-root .env into the 0600 env file the unit loads.
providers_changed=false
tool_python="$tool_root/omnigent/bin/python"
[[ -x "$tool_python" ]] || die 'omnigent tool interpreter missing after install.'
codex_out="$("$tool_python" "$step_dir/provision_codex.py" --node-bin "$node_bin")" || die 'Native Codex provisioning failed; server and existing worker state were retained.'
printf '%s\n' "$codex_out"
if [[ -n "${BOOTSTRAP_CONFIG_FILE:-}" ]]; then
  conf_file="$BOOTSTRAP_CONFIG_FILE"
elif ! conf_file="$(resolve_conf_file)"; then
  conf_file=""
fi
if [[ -n "$conf_file" ]]; then
  render_out="$("$tool_python" "$step_dir/render_config.py" \
    --bootstrap-conf "$conf_file" \
    --config "$HOME/.omnigent/config.yaml" \
    --env-file "$HOME/.omnigent/env" \
    --dotenv "$(dirname "$conf_file")/.env" \
    --state "$HOME/.omnigent/.bootstrap-providers")" || die 'Provider rendering failed.'
  printf '%s\n' "$render_out"
  [[ "$render_out" == *"RESULT: changed"* ]] && providers_changed=true
  while IFS= read -r line; do
    [[ "$line" == HARNESS_READY:* ]] || continue
    read -r -a ready_harnesses <<< "${line#HARNESS_READY:}"
    for harness in "${ready_harnesses[@]}"; do
      [[ "$harness" == pi || "$harness" == claude-native ]] || die 'Invalid renderer harness decision.'
      harness_out="$("$tool_python" "$step_dir/provision_optional.py" --node-bin "$node_bin" \
        --harness "$harness")" || die 'Optional ready harness provisioning failed; existing services retained.'
      printf '%s\n' "$harness_out"
      [[ "$harness_out" == *"RESULT: changed"* ]] && providers_changed=true
    done
  done <<< "$render_out"
else
  echo 'No bootstrap conf resolved; skipping provider rendering.'
fi

picker_out="$("$tool_python" "$step_dir/provision_picker.py")" || die 'Native picker correction refused; audit the installed version and source before activation.'
printf '%s\n' "$picker_out"
[[ "$picker_out" == *"RESULT: changed"* ]] && providers_changed=true

rendered="$(< "$step_dir/omnigent.service")"
rendered="${rendered//@NODE_BIN@/$node_bin}"
rendered="${rendered//@TOOL_BIN@/$tool_bin}"
rendered="${rendered//@HOST@/$host}"
rendered="${rendered//@PORT@/$port}"
rendered="${rendered//@CADDY_PREFLIGHT@/$preflight}"
rendered="${rendered//@HOSTNAME@/$hostname}"
rendered="${rendered//@ROUTE_APP@/$route_app}"
rendered="${rendered//@FIREWALL_APP@/$firewall_app}"
rendered="${rendered//@CADDY_ROUTE@/$caddy_route}"
rendered="${rendered//@FIREWALL_RULE@/$firewall_rule}"
if [[ "$integrated" != true ]]; then
  rendered="$(grep -v '^ExecStartPre=.*caddy_preflight.py gate' <<< "$rendered")"
fi
scratch="$(mktemp -d "$HOME/.tmpdir/omnigent-unit.XXXXXX")"
printf '%s\n' "$rendered" > "$scratch/omnigent.service"
systemd-analyze --user verify "$scratch/omnigent.service" || die 'Rendered unit validation failed; destination unchanged.'
changed=false
if ! cmp -s "$scratch/omnigent.service" "$unit"; then
  mkdir -p "$unit_dir"
  install -m 0644 "$scratch/omnigent.service" "$unit"
  changed=true
  systemctl --user daemon-reload
fi
systemctl --user enable omnigent.service
if [[ "$integrated" == true ]]; then
  /usr/bin/python3 "$preflight" gate --hostname "$hostname" --bind "$host" --port "$port" \
    --route-app "$route_app" --firewall-app "$firewall_app" --caddy-route "$caddy_route" \
    --firewall-rule "$firewall_rule" || die 'Integrated protection changed before activation; refusing start/restart.'
fi
if [[ "$active" != true ]]; then
  systemctl --user start omnigent.service
elif [[ "$changed" == true || "$before" != "$after" || "$providers_changed" == true ]]; then
  systemctl --user restart omnigent.service
fi
systemctl --user is-active --quiet omnigent.service || die 'Omnigent service is not active; inspect journalctl --user -u omnigent.service.'
pid="$(systemctl --user show omnigent.service -p MainPID --value)"
active=true
listeners=''
for _ in {1..40}; do
  listeners="$(ss -H -ltnp "sport = :$port")" || die 'Cannot inspect the activated listener.'
  [[ -z "$listeners" ]] || break
  sleep 0.25
done
check_listeners "$listeners"
linger="$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null || true)"
echo "Linger: ${linger:-unknown}"
[[ "$linger" == yes ]] || die 'Deploy-user linger is not enabled; root 63-omnigent must enable it before activation.'
[[ -n "$conf_file" ]] || die 'Pinned bootstrap config required for worker enrollment.'
server="http://$host:$port"
[[ "$integrated" != true ]] || server="https://$hostname"
"$tool_python" "$step_dir/enroll_host.py" --server "$server" \
  --dotenv "$(dirname "$conf_file")/.env" --omni "$tool_bin/omni" --worker-path "$worker_path" || die 'Persistent worker enrollment failed; server and existing worker state were retained.'
if [[ "$integrated" == true ]]; then
  echo '63-omnigent: private Central Caddy backend provisioned; live HTTPS, packet-path and persistence acceptance remain operator milestones.'
else
  echo '63-omnigent: loopback-only web-server unit provisioned; live UI and persistence not qualified.'
fi
