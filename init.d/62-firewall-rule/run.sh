#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEST_MODE="${FIREWALL_RULE_TEST_MODE:-0}"
[[ "$TEST_MODE" == 0 || "$TEST_MODE" == 1 ]] || {
  printf '%s\n' 'ERROR: FIREWALL_RULE_TEST_MODE must be 0 or 1.' >&2
  exit 1
}
python_bin=/usr/bin/python3
nft_bin=/usr/sbin/nft
firewall_bin=/usr/local/sbin/firewall-rule
installed_firewall_bin="$firewall_bin"
caddy_route=/usr/local/bin/caddy-route
central_json=/opt/infra/caddy/central.json
config_dir=/etc/bootstrap-firewall-rule
state_dir=/var/lib/bootstrap-firewall-rule
cache_dir=/var/cache/bootstrap-firewall-rule
unit_dir=/etc/systemd/system
status_socket=/run/bootstrap-firewall/status.sock
systemctl_bin=systemctl
if [[ "$TEST_MODE" == 1 ]]; then
  TEST_ROOT="${FIREWALL_RULE_TEST_ROOT:-}"
  [[ "$TEST_ROOT" =~ ^/[a-zA-Z0-9_./-]+$ && ! -L "$TEST_ROOT" ]] || {
    printf '%s\n' 'ERROR: test root is missing or unsafe.' >&2
    exit 1
  }
  python_bin="${FIREWALL_RULE_TEST_PYTHON:-$python_bin}"
  nft_bin="${FIREWALL_RULE_TEST_NFT:-$python_bin}"
  installed_firewall_bin="$TEST_ROOT$installed_firewall_bin"
  firewall_bin="${FIREWALL_RULE_TEST_EXECUTOR:-$installed_firewall_bin}"
  caddy_route="${FIREWALL_RULE_TEST_CADDY_ROUTE:-$TEST_ROOT$caddy_route}"
  central_json="$TEST_ROOT$central_json"
  config_dir="$TEST_ROOT$config_dir"
  state_dir="$TEST_ROOT$state_dir"
  cache_dir="$TEST_ROOT$cache_dir"
  unit_dir="$TEST_ROOT$unit_dir"
  status_socket="${FIREWALL_RULE_TEST_STATUS_SOCKET:-$status_socket}"
  systemctl_bin="${FIREWALL_RULE_TEST_SYSTEMCTL:-$systemctl_bin}"
fi
[[ -x "$python_bin" && -x "$nft_bin" ]] || {
  printf '%s\n' 'ERROR: operator must provision /usr/bin/python3 and /usr/sbin/nft.' >&2
  exit 1
}

for directory in "$config_dir" "$config_dir/docker-empty" "$state_dir" "$cache_dir" "$unit_dir"; do
  [[ ! -L "$directory" ]] || { printf '%s\n' 'ERROR: symlink installation directory.' >&2; exit 1; }
done
install -d -m 0700 -o root -g root "$config_dir" "$config_dir/docker-empty" "$state_dir"
install -d -m 0755 -o root -g root "$cache_dir" "$unit_dir"

install_managed() {
  local source="$1" destination="$2" mode="$3" stage
  MANAGED_CHANGED=0
  [[ ! -L "$destination" ]] || { printf '%s\n' 'ERROR: symlink installation target.' >&2; exit 1; }
  if [[ -f "$destination" && ! -L "$destination" ]] && cmp -s "$source" "$destination"; then
    chown root:root "$destination"
    chmod "$mode" "$destination"
    return
  fi
  stage="$(mktemp "${destination}.stage.XXXXXXXX")"
  install -m "$mode" -o root -g root "$source" "$stage"
  mv -T "$stage" "$destination"
  MANAGED_CHANGED=1
}
executor_changed=0
timer_changed=0
socket_changed=0
status_changed=0
install_managed "$SCRIPT_DIR/firewall-rule" "$installed_firewall_bin" 0755
executor_changed="$MANAGED_CHANGED"
for unit in bootstrap-firewall-rule.service bootstrap-firewall-rule.timer bootstrap-firewall-check@.service bootstrap-firewall-status.socket bootstrap-firewall-status.service; do
  install_managed "$SCRIPT_DIR/$unit" "$unit_dir/$unit" 0644
  [[ "$MANAGED_CHANGED" == 0 ]] || case "$unit" in
    bootstrap-firewall-rule.timer) timer_changed=1 ;;
    bootstrap-firewall-status.socket) socket_changed=1 ;;
    bootstrap-firewall-status.service) status_changed=1 ;;
  esac
done

state_file="$state_dir/state.json"
if [[ ! -e "$state_file" && ! -L "$state_file" &&
      ( -e "$state_dir/lock" || -L "$state_dir/lock" ||
        -e "$state_dir/journal.json" || -L "$state_dir/journal.json" ) ]]; then
  printf '%s\n' 'ERROR: incomplete firewall registry requires operator review.' >&2
  exit 1
fi

# Without Caddy there is no safe caller identity to seal into a fresh registry.
# Existing registries still reconcile when central discovery is temporarily absent.
if [[ ! -e "$central_json" && ! -L "$central_json" &&
      ! -e "$state_file" && ! -L "$state_file" ]]; then
  printf '%s\n' 'Installed firewall tooling; registry activation deferred until central Caddy is available.'
  exit 0
fi

operator_file="$config_dir/operator.json"
if [[ -e "$central_json" || -L "$central_json" ]]; then
  [[ -f "$central_json" && ! -L "$central_json" && -x "$caddy_route" ]] || {
    printf '%s\n' 'ERROR: central Caddy discovery or caddy-route is unavailable.' >&2
    exit 1
  }
  topology="$("$caddy_route" topology --json)" || {
    printf '%s\n' 'ERROR: fresh central Caddy topology inspection failed.' >&2
    exit 1
  }
  operator_candidate="$("$python_bin" - "$topology" <<'PY'
import ipaddress
import json
import re
import sys

value = json.loads(sys.argv[1])
expected = {"version", "default_bridge_gateway", "default_bridge_interface",
            "caddy_network", "caddy_address", "caddy_interface", "host_gateway"}
if set(value) != expected or type(value["version"]) is not int or value["version"] != 1:
    raise ValueError("unsupported topology")
for key in ("default_bridge_gateway", "caddy_address", "host_gateway"):
    if not isinstance(value[key], str):
        raise ValueError("topology address must be numeric IPv4 text")
    address = ipaddress.IPv4Address(value[key])
    if address.is_unspecified or address.is_loopback or address.is_multicast:
        raise ValueError("unsupported topology address")
for key in ("default_bridge_interface", "caddy_interface"):
    if not isinstance(value[key], str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", value[key]):
        raise ValueError("invalid topology interface")
if (value["default_bridge_gateway"] != value["host_gateway"] or
        value["caddy_network"] != "edge"):
    raise ValueError("inconsistent Caddy topology")
print(json.dumps({"version": 1, "caddy_address": value["caddy_address"],
                  "caddy_interface": value["caddy_interface"]}, indent=2, sort_keys=True))
PY
)" || {
    printf '%s\n' 'ERROR: central Caddy topology is inconsistent.' >&2
    exit 1
  }
  if [[ -e "$operator_file" || -L "$operator_file" ]]; then
    [[ -f "$operator_file" && ! -L "$operator_file" &&
       "$(< "$operator_file")" == "$operator_candidate" ]] || {
      printf '%s\n' 'ERROR: existing Caddy caller identity differs; controlled migration required.' >&2
      exit 1
    }
    chown root:root "$operator_file"
    chmod 0600 "$operator_file"
  else
    stage="$(mktemp "$config_dir/.operator.XXXXXXXX")"
    install -m 0600 -o root -g root /dev/null "$stage"
    printf '%s\n' "$operator_candidate" > "$stage"
    mv -T "$stage" "$operator_file"
  fi
fi

if [[ ! -e "$state_file" && ! -L "$state_file" ]]; then
  "$python_bin" -I "$firewall_bin" initialize "$SCRIPT_DIR/initial-state.example.json" >/dev/null
elif [[ -e "$central_json" || -L "$central_json" ]]; then
  "$python_bin" -I "$firewall_bin" adopt-operator >/dev/null
fi
[[ -f "$state_file" && ! -L "$state_file" ]] || {
  printf '%s\n' 'ERROR: firewall registry is missing or unsafe after initialization.' >&2
  exit 1
}

"$systemctl_bin" daemon-reload
"$systemctl_bin" enable bootstrap-firewall-rule.service bootstrap-firewall-rule.timer bootstrap-firewall-status.socket
if [[ "$timer_changed" == 1 ]]; then
  "$systemctl_bin" restart bootstrap-firewall-rule.timer
fi
if [[ "$socket_changed" == 1 ]]; then
  "$systemctl_bin" restart bootstrap-firewall-status.socket
fi
if [[ "$executor_changed" == 1 || "$status_changed" == 1 || "$socket_changed" == 1 ]]; then
  if "$systemctl_bin" is-active --quiet bootstrap-firewall-status.service; then
    "$systemctl_bin" restart bootstrap-firewall-status.service
  fi
fi
"$systemctl_bin" start bootstrap-firewall-rule.service
"$systemctl_bin" start bootstrap-firewall-rule.timer bootstrap-firewall-status.socket
"$systemctl_bin" is-active --quiet bootstrap-firewall-rule.timer
"$systemctl_bin" is-active --quiet bootstrap-firewall-status.socket
"$python_bin" -I "$firewall_bin" list | "$python_bin" -c '
import json
import sys

value = json.load(sys.stdin)
if (value.get("status") != "converged" or value.get("authoritative") is not True or
        value.get("pending_journal") is not False or value.get("drift") is not False or
        value.get("effective_drift") is not False or
        not isinstance(value.get("desired"), dict) or
        not isinstance(value["desired"].get("apps"), dict)):
    raise SystemExit("ERROR: firewall registry did not become authoritative and converged.")
'
observer_probe='{"app":"bootstrap-provisioning-probe"}'
"$python_bin" - "$status_socket" "$observer_probe" <<'PY'
import json
import os
import socket
import stat
import struct
import sys

path = sys.argv[1]
st = os.lstat(path)
if not stat.S_ISSOCK(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o666:
    raise SystemExit("ERROR: firewall status socket is missing or unsafe.")
if os.environ.get("FIREWALL_RULE_TEST_MODE") != "1" and st.st_uid != 0:
    raise SystemExit("ERROR: firewall status socket is not root-owned.")
with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
    connection.settimeout(10)
    connection.connect(path)
    credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    if os.environ.get("FIREWALL_RULE_TEST_MODE") != "1" and struct.unpack("3i", credentials)[1] != 0:
        raise SystemExit("ERROR: firewall status observer is not root.")
    connection.sendall(sys.argv[2].encode() + b"\n")
    response = bytearray()
    while not response.endswith(b"\n"):
        chunk = connection.recv(65536)
        if not chunk or len(response) + len(chunk) > 256 * 1024:
            raise SystemExit("ERROR: invalid firewall status observer response.")
        response.extend(chunk)
value = json.loads(response)
if (set(value) != {"version", "app", "status", "authoritative", "observed_at",
                   "policy", "tombstone", "caller_identity", "pending_journal"} or
        value["app"] != "bootstrap-provisioning-probe"):
    raise SystemExit("ERROR: invalid firewall status observer response.")
PY
printf '%s\n' 'Firewall registry reconciled; reconciliation timer and live status socket enabled.'
