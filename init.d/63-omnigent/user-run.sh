#!/usr/bin/env bash
set -euo pipefail
mode="${1:-install}"
[[ "$mode" == preflight || "$mode" == install || "$mode" == export-providers ]] || {
  echo 'ERROR: user-run.sh accepts preflight, install or export-providers.' >&2; exit 1;
}
# Infrastructure inspection stays root-only; tool/provider phases use runuser.
if [[ "$mode" == preflight ]]; then
  # shellcheck disable=SC1091
  . "$(dirname "$0")/../lib/common.sh"
  # shellcheck disable=SC1091
  . "$(dirname "$0")/../lib/conf.sh"
  load_conf
else
  # shellcheck disable=SC1091
  . "$(dirname "$0")/../../user/init.d/lib/common.sh"
fi
role="${OMNIGENT_SERVICE_ROLE:-server}"
[[ "$role" == server || "$role" == runner ]] || { echo 'ERROR: invalid Omnigent service role.' >&2; exit 1; }
[[ "$mode" != preflight || "$role" == server ]] || { echo 'ERROR: only the server performs endpoint preflight.' >&2; exit 1; }
step_dir="$(cd "$(dirname "$0")" && pwd)"
preflight="$step_dir/caddy_preflight.py"
central_json="${OMNIGENT_CENTRAL_JSON:-/opt/infra/caddy/central.json}"
caddy_route="${OMNIGENT_CADDY_ROUTE:-/usr/local/bin/caddy-route}"
die() { echo "ERROR: $*" >&2; exit 1; }
safe_path() { [[ "$1" =~ ^/[a-zA-Z0-9_./-]+$ ]] || die "Unsupported unsafe path: $1"; }

if [[ "$mode" == preflight ]]; then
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
  [[ "$host" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || die 'omnigent.host accepts only 127.0.0.1 standalone or the discovered numeric default-bridge gateway.'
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
  [[ -z "$host" || "$host" == 127.0.0.1 ]] || die 'Standalone mode requires omitted/empty omnigent.host or 127.0.0.1.'
  host=127.0.0.1
fi

  marker='# bootstrap-managed: init.d/63-omnigent'
  unit_root="${OMNIGENT_SYSTEM_UNIT_DIR:-/etc/systemd/system}"
  for name in omnigent.service omnigent-host.service; do
    unit="$unit_root/$name"
    [[ ! -L "$unit" ]] || die "Linked system unit refused: $unit"
    if [[ -e "$unit" ]] && { [[ ! -f "$unit" ]] || ! grep -Fq "$marker" "$unit"; }; then
      die "Foreign $name; review manually."
    fi
    fragment="$(systemctl show "$name" -p FragmentPath --value)"
    [[ -z "$fragment" || "$fragment" == "$unit" ]] || die "Foreign/vendor $name; review manually."
    dropins="$(systemctl show "$name" -p DropInPaths --value)"
    [[ -z "$dropins" ]] || die "Foreign $name drop-ins; review manually."
  done
  active=false
  systemctl is-active --quiet omnigent.service && active=true
  [[ "$active" != true || -f "$unit_root/omnigent.service" ]] || die 'Active foreign Omnigent service; review manually.'
  pid="$(systemctl show omnigent.service -p MainPID --value)"
  if [[ "$integrated" == true ]]; then
    [[ -x "$caddy_route" ]] || die 'caddy-route must be installed by root-tier Central Caddy provisioning.'
    topology_json="$(timeout 20s "$caddy_route" topology --json)" || die 'Fresh Central Caddy topology inspection failed.'
    topology="$(/usr/bin/python3 "$preflight" topology --topology "$topology_json")" || die 'Central Caddy topology is inconsistent or unsupported.'
    gateway="$(/usr/bin/python3 -c 'import json,sys; print(json.loads(sys.argv[1])["gateway"])' "$topology")"
    [[ -z "$host" || "$host" == "$gateway" ]] || die 'Integrated omnigent.host must exactly match the discovered default-bridge IPv4 gateway.'
    host="$gateway"
  fi
  if [[ "$active" == true ]]; then
    exec_line="$(grep -E '^ExecStart=.*/omni server --host [^ ]+ --port [0-9]+$' "$unit_root/omnigent.service")" || die 'Active owned unit has an unrecognized ExecStart endpoint.'
    [[ "$exec_line" =~ ^ExecStart=.*/omni\ server\ --host\ ([^\ ]+)\ --port\ ([0-9]+)$ ]] || die 'Cannot parse active Omnigent endpoint.'
    [[ "${BASH_REMATCH[1]}" == "$host" && "${BASH_REMATCH[2]}" == "$port" ]] || die "Active Omnigent endpoint differs from selected $host:$port; staged migration requires new identities."
  fi
  listeners="$(ss -H -ltnp "sport = :$port")" || die 'Cannot inspect listeners.'
  while IFS= read -r line; do
    [[ -n "$line" ]] || continue
    [[ "$active" == true && "$pid" =~ ^[1-9][0-9]*$ ]] || die "Port $port occupied; review manually."
    read -r -a socket_fields <<< "$line"
    [[ "${socket_fields[3]:-}" == "$host:$port" ]] || die "Omnigent listener differs from selected $host:$port."
    [[ "$line" == *"pid=$pid,"* ]] || die "Foreign listener on port $port; review manually."
  done <<< "$listeners"
  [[ "$active" != true || -n "$listeners" ]] || die 'Active Omnigent has no listener; inspect startup privately.'
  printf 'OMNIGENT_HOST=%s\nOMNIGENT_PORT=%s\nOMNIGENT_INTEGRATED=%s\nOMNIGENT_HOSTNAME=%s\nOMNIGENT_ROUTE_APP=%s\nOMNIGENT_FIREWALL_APP=%s\n' \
    "$host" "$port" "$integrated" "$hostname" "$route_app" "$firewall_app"
  exit 0
fi

if [[ -n "${BOOTSTRAP_CONFIG_FILE:-}" ]]; then
  conf_file="$BOOTSTRAP_CONFIG_FILE"
elif ! conf_file="$(resolve_conf_file)"; then
  conf_file=""
fi
[[ -n "$conf_file" ]] || die 'Pinned bootstrap config required.'
uv="$HOME/.local/bin/uv"
[[ -x "$uv" ]] || uv="$(command -v uv || true)"
[[ -n "$uv" && -x "$uv" ]] || die 'uv missing; root 63-omnigent runs user step 20 first.'
request=cpython
[[ "$EE_PYTHON_VERSION" == latest ]] || request="cpython@$EE_PYTHON_VERSION"
python_bin="$("$uv" python find --no-project --system --managed-python --no-python-downloads --no-config "$request")" || die 'Managed CPython missing.'
"$python_bin" -c 'import sys; sys.exit(not (sys.implementation.name == "cpython" and sys.version_info >= (3, 12)))' || die 'Managed CPython 3.12+ required.'
[[ -f "$HOME/.nvm/nvm.sh" ]] || die 'nvm/Node missing; root 63-omnigent runs user step 35 first.'
export NVM_DIR="$HOME/.nvm"
# shellcheck disable=SC1091
. "$NVM_DIR/nvm.sh" --no-use
node_version="$(nvm version default)" || die 'Node default missing.'
[[ "$node_version" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || die 'Node default missing.'
node_bin="$NVM_DIR/versions/node/$node_version/bin"
[[ -x "$node_bin/node" ]] || die 'Node missing.'
tool_bin="$("$uv" tool dir --bin --no-config)"
tool_root="$("$uv" tool dir --no-config)"
for path in "$node_bin" "$tool_bin" "$tool_root"; do safe_path "$path"; done
worker_path="$node_bin:$tool_bin:/usr/local/bin:/usr/bin:/bin"
export PATH="$worker_path"
tool_python="$tool_root/omnigent/bin/python"

if [[ "$mode" == export-providers ]]; then
  [[ "$role" == server ]] || die 'Only the server identity may resolve the adjacent .env.'
  [[ -x "$tool_python" ]] || die 'Omnigent tool interpreter missing.'
  # Output is redirected by root directly into a pre-created runner-owned file.
  exec "$tool_python" "$step_dir/render_config.py" --export-env \
    --bootstrap-conf "$conf_file" --config "$HOME/config/config.yaml" \
    --env-file "$HOME/config/env" --dotenv "$(dirname "$conf_file")/.env" \
    --state "$HOME/config/.bootstrap-providers"
fi

fingerprint() {
  "$uv" tool list --no-config || return 1
  if [[ -d "$tool_root/omnigent" ]]; then
    find "$tool_root/omnigent" -printf '%P %y %s %T@ %l\n' | LC_ALL=C sort
    [[ ! -f "$tool_root/omnigent/uv-receipt.toml" ]] || sha256sum "$tool_root/omnigent/uv-receipt.toml"
  fi
}
before="$(fingerprint)" || die 'Cannot fingerprint existing uv tools.'
"$uv" tool install --no-config --upgrade --link-mode copy --managed-python --no-python-downloads --python "$python_bin" omnigent
after="$(fingerprint)" || die 'Cannot fingerprint installed uv tools.'
[[ -x "$tool_bin/omni" && -x "$tool_python" ]] || die 'uv installation did not provide Omnigent.'
changed=false
[[ "$before" == "$after" ]] || changed=true
codex_out="$("$tool_python" "$step_dir/provision_codex.py" --node-bin "$node_bin")" || die "Native Codex provisioning failed for $role."
printf '%s\n' "$codex_out"
[[ "$codex_out" == *"RESULT: changed"* ]] && changed=true

if [[ "$role" == server ]]; then
  dotenv="$(dirname "$conf_file")/.env"
  render_input=(--dotenv "$dotenv")
else
  dotenv="${OMNIGENT_PROVIDER_INPUT:-}"
  [[ -n "$dotenv" && -f "$dotenv" && ! -L "$dotenv" && -O "$dotenv" ]] || die 'Runner provider handoff is absent or unsafe.'
  [[ "$(stat -c %a "$dotenv")" == 600 ]] || die 'Runner provider handoff must be 0600.'
  render_input=(--provider-input "$dotenv" --no-admin-seed)
fi
render_out="$("$tool_python" "$step_dir/render_config.py" \
  --bootstrap-conf "$conf_file" --config "$HOME/config/config.yaml" \
  --env-file "$HOME/config/env" \
  --state "$HOME/config/.bootstrap-providers" "${render_input[@]}")" || die "Provider rendering failed for $role."
printf '%s\n' "$render_out"
[[ "$render_out" == *"RESULT: changed"* ]] && changed=true
while IFS= read -r line; do
  [[ "$line" == HARNESS_READY:* ]] || continue
  read -r -a ready_harnesses <<< "${line#HARNESS_READY:}"
  for harness in "${ready_harnesses[@]}"; do
    [[ "$harness" == pi || "$harness" == claude-native ]] || die 'Invalid renderer harness decision.'
    harness_out="$("$tool_python" "$step_dir/provision_optional.py" --node-bin "$node_bin" --harness "$harness")" || die 'Optional harness provisioning failed.'
    printf '%s\n' "$harness_out"
    [[ "$harness_out" == *"RESULT: changed"* ]] && changed=true
  done
done <<< "$render_out"
picker_out="$("$tool_python" "$step_dir/provision_picker.py")" || die 'Native picker correction refused.'
printf '%s\n' "$picker_out"
[[ "$picker_out" == *"RESULT: changed"* ]] && changed=true
printf 'OMNIGENT_TOOL_BIN=%s\nOMNIGENT_TOOL_PYTHON=%s\nOMNIGENT_NODE_BIN=%s\nOMNIGENT_CHANGED=%s\n' \
  "$tool_bin" "$tool_python" "$node_bin" "$changed"
