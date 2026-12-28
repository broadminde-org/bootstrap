#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/conf.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/user.sh"

# 63-omnigent — root-owned system services with distinct Linux/application
# identities. Infrastructure ordering remains firewall -> private route ->
# fresh gate -> activation. Legacy deploy-user deployments are never migrated.
step_dir="$(cd "$(dirname "$0")" && pwd)"
preflight="$step_dir/caddy_preflight.py"
acme_dns="$step_dir/acme_dns.py"
user_run="$step_dir/user-run.sh"
test_mode="${OMNIGENT_TEST_MODE:-0}"
[[ "$test_mode" == 0 || "$test_mode" == 1 ]] || { echo 'ERROR: OMNIGENT_TEST_MODE must be 0 or 1.' >&2; exit 1; }
[[ -n "${BOOTSTRAP_CONFIG_FILE:-}" && -f "$BOOTSTRAP_CONFIG_FILE" ]] || { echo 'ERROR: root runner-pinned BOOTSTRAP_CONFIG_FILE is required.' >&2; exit 1; }
load_conf "$BOOTSTRAP_CONFIG_FILE"
require_deploy_user
die() { echo "ERROR: $*" >&2; exit 1; }
for cmd in runuser python3 timeout getent useradd usermod passwd systemctl systemd-analyze apt-get; do
  command -v "$cmd" >/dev/null 2>&1 || die "$cmd is required."
done

deploy_home="$(getent passwd "$DEPLOY_USER" | cut -d: -f6)"
[[ "$test_mode" != 1 ]] || deploy_home="${OMNIGENT_TEST_DEPLOY_HOME:-$deploy_home}"
[[ "$deploy_home" =~ ^/[a-zA-Z0-9_./-]+$ ]] || die 'Unsafe deploy home.'
# This step deliberately supports only new/rebuilt installations. Detect legacy
# locations without reading, stopping, adopting or repairing their contents.
for legacy in "$deploy_home/.omnigent" "$deploy_home/.config/systemd/user/omnigent.service" \
  "$deploy_home/.config/systemd/user/omnigent-host.service"; do
  [[ ! -e "$legacy" && ! -L "$legacy" ]] || die "Legacy Omnigent deployment requires a separately reviewed migration: $legacy"
done

server_user=omnigent
runner_user=omnigent-runner
server_home=/var/lib/omnigent
runner_home=/var/lib/omnigent-runner
unit_dir=/etc/systemd/system
state_dir=/var/lib/bootstrap-omnigent
if [[ "$test_mode" == 1 ]]; then
  server_home="${OMNIGENT_TEST_SERVER_HOME:-$server_home}"
  runner_home="${OMNIGENT_TEST_RUNNER_HOME:-$runner_home}"
  unit_dir="${OMNIGENT_SYSTEM_UNIT_DIR:-${OMNIGENT_TEST_UNIT_DIR:-/etc/systemd/system}}"
  state_dir="${OMNIGENT_TEST_STATE_DIR:-$state_dir}"
fi
server_extra=()
if [[ "$test_mode" == 1 ]]; then
  for name in TEST_LOG TEST_BIN OMNIGENT_CENTRAL_JSON OMNIGENT_CADDY_ROUTE \
    OMNIGENT_FIREWALL_RULE OMNIGENT_TEST_MODE MISSING_PYTHON OLD_PYTHON \
    INSTALL_FAIL VERIFY_FAIL PACKAGE_CHANGE FRAGMENT DROPINS LISTENER POST_LISTENER \
    ACTIVE START_FAIL RENDER_FAIL CONF_PROVIDERS TOPOLOGY_JSON TOPOLOGY_FAIL \
    FIREWALL_JSON FIREWALL_FAIL FIREWALL_NOW FIREWALL_FAIL_CALL ROUTES_JSON \
    ROUTES_FAIL ROUTES_FAIL_CALL ROUTES_DELAY DATE_TICK PREREQUISITE_FAIL \
    FIREWALL_REGISTRY_JSON FIREWALL_REGISTER_FAIL ROUTE_REGISTER_FAIL ROUTE_REGISTRY_JSON OMNIGENT_UFW \
    OMNIGENT_SYSTEM_UNIT_DIR ENROLL_FAIL CODEX_FAIL CODEX_RESULT OPTIONAL_FAIL OPTIONAL_RESULT \
    READY_HARNESSES PICKER_FAIL PICKER_RESULT; do
    [[ -z "${!name+x}" ]] || server_extra+=("$name=${!name}")
  done
fi
run_as_service() {
  local account="$1" home="$2"; shift 2
  runuser -u "$account" -- env -i \
    "HOME=$home" "USER=$account" "LOGNAME=$account" SHELL=/usr/sbin/nologin \
    "PATH=$home/.local/bin:/usr/local/bin:/usr/bin:/bin" LANG=C.UTF-8 \
    "OMNIGENT_UV=$OMNIGENT_UV" "OMNIGENT_PYTHON=$OMNIGENT_PYTHON" \
    "OMNIGENT_PYTHON_VERSION=$OMNIGENT_PYTHON_VERSION" \
    "OMNIGENT_NODE_BIN=$OMNIGENT_NODE_BIN" "OMNIGENT_NODE_VERSION=$OMNIGENT_NODE_VERSION" \
    "OMNIGENT_PYTHON_INSTALL_DIR=$OMNIGENT_PYTHON_INSTALL_DIR" \
    "OMNIGENT_CONFIG_HOME=$home/config" "OMNIGENT_DATA_DIR=$home/data" \
    "TMPDIR=$home/.tmpdir" "${server_extra[@]}" "$@"
}

private_handoff() {
  /usr/bin/python3 - "$@" "$test_mode" 3<&0 <<'PY'
import os
import pwd
import stat
import sys

mode, path, account, inode, test = sys.argv[1:]
identity = pwd.getpwnam(account) if test != "1" else None
uid = identity.pw_uid if identity else os.getuid()
gid = identity.pw_gid if identity else os.getgid()
directory = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
try:
    if not os.path.isabs(path) or os.path.normpath(path) != path:
        raise ValueError("path")
    parts = path.split("/")[1:]
    for part in parts[:-1]:
        child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                        dir_fd=directory)
        os.close(directory)
        directory = child
        metadata = os.fstat(directory)
        if metadata.st_uid not in (0, uid) or metadata.st_mode & 0o022:
            raise ValueError("ancestor")
    metadata = os.fstat(directory)
    if metadata.st_uid != uid or stat.S_IMODE(metadata.st_mode) != 0o700:
        raise ValueError("directory")
    if mode == "create":
        descriptor = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                             os.O_NOFOLLOW, 0o600, dir_fd=directory)
        try:
            if test != "1":
                os.fchown(descriptor, uid, gid)
            metadata = os.fstat(descriptor)
            print(f"{metadata.st_dev}:{metadata.st_ino}")
        finally:
            os.close(descriptor)
    elif mode == "write":
        descriptor = os.open(parts[-1], os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                             dir_fd=directory)
        try:
            metadata = os.fstat(descriptor)
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != uid or
                    metadata.st_nlink != 1 or stat.S_IMODE(metadata.st_mode) != 0o600 or
                    f"{metadata.st_dev}:{metadata.st_ino}" != inode):
                raise ValueError("identity")
            os.ftruncate(descriptor, 0)
            with os.fdopen(os.dup(descriptor), "wb") as handle:
                for chunk in iter(lambda: os.read(3, 65536), b""):
                    handle.write(chunk)
                handle.flush()
                os.fsync(descriptor)
        finally:
            os.close(descriptor)
    elif mode == "delete":
        metadata = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
        if (stat.S_ISREG(metadata.st_mode) and metadata.st_uid == uid and
                f"{metadata.st_dev}:{metadata.st_ino}" == inode):
            os.unlink(parts[-1], dir_fd=directory)
    else:
        raise ValueError("mode")
except (OSError, ValueError):
    if mode in ("create", "write"):
        sys.exit("ERROR: Protected handoff operation refused.")
finally:
    os.close(directory)
PY
}

ensure_account() {
  local account="$1" home="$2" mode="${3:-create}" entry uid gid group groups status
  entry="$(getent passwd "$account" || true)"
  if [[ "$test_mode" == 1 && -n "${OMNIGENT_TEST_SERVER_HOME:-}" ]]; then
    [[ "$account" != "$server_user" ]] || entry="${entry%%:*}:x:900:900::$server_home:/usr/sbin/nologin"
    [[ "$account" != "$runner_user" ]] || entry="${entry%%:*}:x:900:900::$runner_home:/usr/sbin/nologin"
  fi
  if [[ -z "$entry" ]]; then
    [[ -z "$(getent group "$account" || true)" ]] || die "$account has a foreign preexisting group; refusing adoption."
    [[ "$mode" != check ]] || return 0
    useradd --system --user-group --no-create-home --home-dir "$home" \
      --shell /usr/sbin/nologin "$account"
    usermod --lock "$account"
    entry="$(getent passwd "$account")"
  fi
  IFS=: read -r _ _ uid gid _ home_actual shell_actual <<< "$entry"
  group="$(getent group "$account" || true)"
  if [[ "$test_mode" == 1 ]]; then group="$account:x:$gid:"; fi
  [[ "$uid" =~ ^[0-9]+$ && "$uid" -gt 0 && "$uid" -lt 1000 ]] || die "$account is not a nonzero system UID; refusing adoption."
  [[ "$home_actual" == "$home" && "$shell_actual" == /usr/sbin/nologin ]] || die "$account home or shell differs from the isolated service identity."
  group="$(getent group "$account" || true)"
  [[ "$group" == "$account:x:$gid:" ]] || die "$account private primary group is missing or has supplementary members."
  [[ "$(id -gn "$account")" == "$account" && "$(id -u "$account")" == "$uid" ]] || die "$account primary identity is invalid."
  groups="$(id -nG "$account")"
  [[ "$groups" == "$account" ]] || die "$account has forbidden supplementary groups: $groups"
  status="$(passwd -S "$account" | awk '{print $2}')"
  [[ "$status" == L || "$status" == LK ]] || die "$account must already be locked; refusing adoption."
}
ensure_dir() {
  local path="$1" account="$2" mode="${3:-create}"
  if [[ "$test_mode" == 1 ]]; then
    if [[ -e "$path" || -L "$path" ]]; then
      [[ -d "$path" && ! -L "$path" ]] || die "Unsafe service directory: $path"
      [[ "$(stat -c %a "$path")" == 700 ]] || die "Unsafe service directory mode: $path"
    elif [[ "$mode" != check ]]; then install -d -m 0700 "$path"; fi
    return
  fi
  if [[ -e "$path" || -L "$path" ]]; then
    [[ -d "$path" && ! -L "$path" ]] || die "Unsafe service directory: $path"
    [[ "$(stat -c %U:%G:%a "$path")" == "$account:$account:700" ]] || die "Unexpected owner/mode on $path; refusing recursive repair."
  elif [[ "$mode" != check ]]; then
    install -d -m 0700 -o "$account" -g "$account" "$path"
  fi
}

read_applied() {
  local path="$1" expected_uid=0
  [[ "$test_mode" != 1 ]] || expected_uid="$(/usr/bin/id -u)"
  [[ ! -L "$path" ]] || die 'Linked activation receipt refused.'
  if [[ -e "$path" ]]; then
    [[ -f "$path" && "$(stat -c %u:%a:%h "$path")" == "$expected_uid:600:1" ]] || die 'Foreign activation receipt refused.'
    [[ "$(< "$path")" =~ ^[0-9a-f]{64}$ ]] || die 'Invalid activation receipt refused.'
    printf '%s' "$(< "$path")"
  fi
}
admit_state_dir() {
  local destination="${1:-$state_dir}" required_mode="${2-700}" readable="${3:-false}"
  local current=/ part expected_uid=0
  local -a state_parts=()
  [[ "$test_mode" != 1 ]] || expected_uid="$(/usr/bin/id -u)"
  [[ "$destination" =~ ^/[a-zA-Z0-9_./-]+$ ]] || die 'Unsafe managed root path.'
  IFS=/ read -ra state_parts <<< "${destination#/}"
  for part in "${state_parts[@]}"; do
    [[ "$part" != . && "$part" != .. ]] || die 'Unsafe policy state path.'
    current="${current%/}/$part"
    [[ ! -L "$current" && ( ! -e "$current" || -d "$current" ) ]] || die 'Unsafe Omnigent policy state directory.'
    if [[ -e "$current" ]]; then
      [[ "$(stat -c %u "$current")" == 0 || "$(stat -c %u "$current")" == "$expected_uid" ]] || die 'Foreign policy state ancestor.'
      (( (8#$(stat -c %a "$current") & 0022) == 0 )) || die 'Writable policy state ancestor.'
      if [[ "$readable" == true && "$test_mode" != 1 ]]; then
        (( (8#$(stat -c %a "$current") & 0001) != 0 )) || die 'Shared helper ancestor is not service-accessible.'
      fi
    fi
  done
  [[ ! -e "$destination" || "$(stat -c %u "$destination")" == "$expected_uid" ]] || die 'Foreign managed root directory; refusing repair.'
  [[ -z "$required_mode" || ! -e "$destination" || "$(stat -c %a "$destination")" == "$required_mode" ]] || die 'Foreign policy state owner or mode; refusing repair.'
}

runtime_root=/opt/bootstrap/runtimes
helper_dir=/usr/local/lib/bootstrap/omnigent
if [[ "$test_mode" == 1 ]]; then
  runtime_root="${OMNIGENT_TEST_RUNTIME_ROOT:-$runtime_root}"
  helper_dir="${OMNIGENT_TEST_HELPER_DIR:-$helper_dir}"
fi
runtime_selection="$(/usr/bin/python3 "$step_dir/../lib/runtime.py" validate --root "$runtime_root" \
  --python-request "${EE_PYTHON_VERSION:-${_TOOL_VERSION[python]:-latest}}" \
  --uv-request "${EE_UV_VERSION:-${_TOOL_VERSION[uv]:-latest}}" \
  --node-request "${EE_NODE_VERSION:-${_TOOL_VERSION[node]:-latest}}")" || \
  die 'Shared runtimes missing or invalid. From the repository root run sudo ./init.sh 15-python-runtime and sudo ./init.sh 25-node-runtime, then retry sudo ./init.sh 63-omnigent.'
while IFS='=' read -r name value; do
  case "$name" in
    OMNIGENT_UV|OMNIGENT_PYTHON|OMNIGENT_PYTHON_VERSION|OMNIGENT_NODE_BIN|OMNIGENT_NODE_VERSION|OMNIGENT_PYTHON_INSTALL_DIR)
      [[ "$value" =~ ^[a-zA-Z0-9_./-]+$ ]] || die 'Unsafe runtime metadata.'
      printf -v "$name" '%s' "$value" ;;
    *) die 'Unexpected runtime metadata.' ;;
  esac
done <<< "$runtime_selection"
for name in OMNIGENT_UV OMNIGENT_PYTHON OMNIGENT_PYTHON_VERSION OMNIGENT_NODE_BIN OMNIGENT_NODE_VERSION OMNIGENT_PYTHON_INSTALL_DIR; do
  [[ -n "${!name:-}" ]] || die 'Incomplete runtime metadata.'
done
/usr/bin/python3 -c 'import sys; sys.exit(tuple(map(int, sys.argv[1].split("."))) < (3, 12))' \
  "$OMNIGENT_PYTHON_VERSION" || die 'Omnigent requires shared CPython 3.12+; select a supported Python request and rerun 15-python-runtime.'
/usr/bin/python3 -c 'import yaml' 2>/dev/null || die 'System python3-yaml is required. From the repository root run sudo ./init.sh 05-packages, then retry 63-omnigent.'
/usr/bin/python3 "$step_dir/project_inputs.py" --check --bootstrap-conf "$BOOTSTRAP_CONFIG_FILE" || die 'Private service input preflight failed (system python3-yaml is required).'
selection="$(OMNIGENT_SERVICE_ROLE=server OMNIGENT_SYSTEM_UNIT_DIR="$unit_dir" \
  bash "$user_run" preflight)" || die 'Omnigent preflight failed.'
host='' port='' integrated='' hostname='' route_app='' firewall_app=''
while IFS= read -r line; do
  case "$line" in
    OMNIGENT_HOST=*) host="${line#*=}" ;; OMNIGENT_PORT=*) port="${line#*=}" ;;
    OMNIGENT_INTEGRATED=*) integrated="${line#*=}" ;; OMNIGENT_HOSTNAME=*) hostname="${line#*=}" ;;
    OMNIGENT_ROUTE_APP=*) route_app="${line#*=}" ;; OMNIGENT_FIREWALL_APP=*) firewall_app="${line#*=}" ;;
    *) die 'Unexpected Omnigent preflight output.' ;;
  esac
done <<< "$selection"
[[ "$host" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ && "$port" =~ ^[0-9]+$ ]] || die 'Invalid selected Omnigent endpoint.'
[[ "$integrated" == true || "$integrated" == false ]] || die 'Invalid selected Caddy mode.'
[[ "$integrated" == true || ( "$host" == 127.0.0.1 && -z "$hostname" ) ]] || die 'Invalid standalone selection.'
admit_state_dir
admit_state_dir "$unit_dir" ''
admit_state_dir "$helper_dir" '' true
server_receipt="$state_dir/server.applied.sha256"
runner_receipt="$state_dir/runner.applied.sha256"
server_env="$state_dir/server.environment"
runner_env="$state_dir/runner.environment"
for path in "$server_env" "$runner_env"; do
  [[ ! -L "$path" ]] || die 'Linked system environment projection refused.'
  if [[ -e "$path" ]]; then
    expected_uid=0; [[ "$test_mode" != 1 ]] || expected_uid="$(/usr/bin/id -u)"
    [[ -f "$path" && "$(stat -c %u:%a:%h "$path")" == "$expected_uid:600:1" ]] || die 'Foreign system environment projection refused.'
  fi
done
server_applied="$(read_applied "$server_receipt")"
runner_applied="$(read_applied "$runner_receipt")"
for path in "$state_dir/omnigent.service.reload-pending" "$state_dir/omnigent-host.service.reload-pending"; do
  [[ ! -L "$path" ]] || die 'Linked unit reload intent refused.'
  if [[ -e "$path" ]]; then
    expected_uid=0; [[ "$test_mode" != 1 ]] || expected_uid="$(/usr/bin/id -u)"
    [[ -f "$path" && "$(stat -c %u:%a:%h "$path")" == "$expected_uid:600:1" && "$(< "$path")" == pending ]] || die 'Foreign unit reload intent refused.'
  fi
done
server_input="$server_home/config/.bootstrap-input.json"
runner_input="$runner_home/config/.bootstrap-input.json"
invite_input="$runner_home/config/.runner-invite"
for path in "$server_input" "$runner_input" "$invite_input"; do
  [[ ! -e "$path" && ! -L "$path" ]] || die 'Unexpected private handoff; operator review required.'
done
ensure_account "$server_user" "$server_home" check
ensure_account "$runner_user" "$runner_home" check
for pair in "$server_user:$server_home" "$runner_user:$runner_home"; do
  account="${pair%%:*}"; home="${pair#*:}"
  for path in "$home" "$home/config" "$home/data" "$home/.tmpdir" \
    "$home/tools" "$home/tools/python-$OMNIGENT_PYTHON_VERSION" "$home/tools/python-$OMNIGENT_PYTHON_VERSION/bin" \
    "$home/cli" "$home/cli/node-v$OMNIGENT_NODE_VERSION" "$home/cli/node-v$OMNIGENT_NODE_VERSION/bin" \
    "$home/.cache" "$home/.cache/uv" "$home/.cache/npm"; do ensure_dir "$path" "$account" check; done
done
[[ -e "$state_dir" ]] || install -d -m 0700 "$state_dir"
ensure_account "$server_user" "$server_home"
ensure_account "$runner_user" "$runner_home"
if [[ "$test_mode" != 1 ]]; then
  [[ "$(id -u "$server_user")" != "$(id -u "$runner_user")" && \
     "$(id -g "$server_user")" != "$(id -g "$runner_user")" ]] || die 'Server and runner require distinct private identities.'
fi
for pair in "$server_user:$server_home" "$runner_user:$runner_home"; do
  account="${pair%%:*}"; home="${pair#*:}"
  for path in "$home" "$home/config" "$home/data" "$home/.tmpdir"; do ensure_dir "$path" "$account"; done
done
apt-get install -y -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" bubblewrap

# Root publishes only immutable helper code and data; service execution never traverses
# the operator's home or imports root provisioning libraries.
current=/
IFS=/ read -ra helper_parts <<< "${helper_dir#/}"
for part in "${helper_parts[@]}"; do
  current="${current%/}/$part"
  [[ ! -L "$current" ]] || die "Linked helper directory: $current"
  if [[ -e "$current" ]]; then
    [[ -d "$current" ]] || die "Unsafe helper directory: $current"
    if [[ "$test_mode" != 1 ]]; then
      [[ "$(stat -c %u "$current")" == 0 ]] || die "Foreign helper directory: $current"
      (( (8#$(stat -c %a "$current") & 0022) == 0 )) || die "Writable helper directory: $current"
    fi
  else install -d -m 0755 "$current"; fi
done
for helper in user-run.sh caddy_preflight.py acme_dns.py render_config.py server-config.yaml project_inputs.py \
  provision_codex.py provision_optional.py provision_picker.py enroll_host.py; do
  destination="$helper_dir/$helper"
  [[ ! -L "$destination" && ( ! -e "$destination" || -f "$destination" ) ]] || die "Unsafe installed helper: $destination"
  if [[ "$test_mode" != 1 && -e "$destination" ]]; then
    [[ "$(stat -c %u:%a "$destination")" == 0:644 ]] || die "Foreign installed helper: $destination"
  fi
  if ! cmp -s "$step_dir/$helper" "$destination"; then
    helper_candidate="$(mktemp "$helper_dir/.helper.XXXXXX")"
    install -m 0644 "$step_dir/$helper" "$helper_candidate"
    mv -T "$helper_candidate" "$destination"
  fi
done
user_run="$helper_dir/user-run.sh"
preflight="$helper_dir/caddy_preflight.py"
acme_dns="$helper_dir/acme_dns.py"
server_input="$server_home/config/.bootstrap-input.json"
runner_input="$runner_home/config/.bootstrap-input.json"
server_input_inode=''
runner_input_inode=''
cleanup_inputs() {
  [[ -z "$server_input_inode" ]] || private_handoff delete "$server_input" "$server_user" "$server_input_inode"
  [[ -z "$runner_input_inode" ]] || private_handoff delete "$runner_input" "$runner_user" "$runner_input_inode"
}
trap cleanup_inputs EXIT
[[ ! -e "$server_input" && ! -L "$server_input" && ! -e "$runner_input" && ! -L "$runner_input" ]] || \
  die 'Unexpected private input handoff; operator review required.'
server_input_inode="$(private_handoff create "$server_input" "$server_user" '')" || die 'Server input creation failed.'
runner_input_inode="$(private_handoff create "$runner_input" "$runner_user" '')" || die 'Runner input creation failed.'

caddy_route=/usr/local/bin/caddy-route
firewall_rule=/usr/local/sbin/firewall-rule
ufw=/usr/sbin/ufw
acme_config=/opt/infra/caddy/acmedns.json
if [[ "$test_mode" == 1 ]]; then
  caddy_route="${OMNIGENT_CADDY_ROUTE:-$caddy_route}"
  firewall_rule="${OMNIGENT_FIREWALL_RULE:-$firewall_rule}"
  ufw="${OMNIGENT_UFW:-$ufw}"
  acme_config="${OMNIGENT_ACME_CONFIG:-$acme_config}"
fi
if [[ "$integrated" == true ]]; then
  [[ -x "$caddy_route" && -x "$firewall_rule" && -x "$ufw" ]] || die 'Integrated mode requires installed caddy-route, firewall-rule and ufw CLIs.'
  topology_json="$(timeout 20s "$caddy_route" topology --json)" || die 'Fresh root Caddy topology inspection failed.'
  topology="$(python3 "$preflight" topology --topology "$topology_json")" || die 'Root Caddy topology is inconsistent.'
  gateway="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["gateway"])' "$topology")"
  caddy_address="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["caddy_address"])' "$topology")"
  caddy_interface="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["caddy_interface"])' "$topology")"
  [[ "$gateway" == "$host" ]] || die 'Caddy gateway changed between preflights; retry without activating.'
  dns_report=(--hostname "$hostname" --acme-config "$acme_config")
  [[ "$test_mode" != 1 ]] || dns_report+=(--mock-status "${OMNIGENT_TEST_DNS_STATUS:-present}")
  python3 "$acme_dns" "${dns_report[@]}" || die 'Integrated acme-dns credentials are missing or invalid; no route was registered.'
  admit_state_dir
  route_policy="$state_dir/$route_app.private-route.json"
  firewall_policy="$state_dir/$firewall_app.firewall.json"
  route_candidate="$(python3 "$preflight" policy --hostname "$hostname" --bind "$host" --port "$port")" || die 'Cannot render private route policy.'
  firewall_candidate="$(python3 "$preflight" firewall-policy --app "$firewall_app" --port "$port" --topology "$topology_json")" || die 'Cannot render firewall policy.'
  write_policy() {
    local destination="$1" candidate="$2" scratch
    [[ ! -L "$destination" && ( ! -e "$destination" || -f "$destination" ) ]] || die "Unsafe policy artifact: $destination"
    if [[ -f "$destination" ]] && [[ "$(< "$destination")" == "$candidate" ]]; then chmod 0600 "$destination"; return; fi
    scratch="$(mktemp "$state_dir/.policy.XXXXXX")"; chmod 0600 "$scratch"
    printf '%s\n' "$candidate" > "$scratch"; mv -T "$scratch" "$destination"
  }
  write_policy "$firewall_policy" "$firewall_candidate"
  write_policy "$route_policy" "$route_candidate"
  firewall_report="$state_dir/$firewall_app.firewall-report.json"
  route_report="$state_dir/$route_app.route-report.json"
  write_report() {
    local destination="$1" scratch; shift
    scratch="$(mktemp "$state_dir/.report.XXXXXX")"; chmod 0600 "$scratch"
    "$@" > "$scratch" || die 'Fresh firewall/route registry inspection failed.'
    mv -T "$scratch" "$destination"
  }
  write_report "$firewall_report" timeout 25s "$firewall_rule" list
  write_report "$route_report" timeout 25s "$caddy_route" list --json
  python3 "$preflight" registration --hostname "$hostname" --bind "$host" --port "$port" \
    --route-app "$route_app" --firewall-app "$firewall_app" --topology "$topology_json" \
    --firewall-report-file "$firewall_report" --route-report-file "$route_report" || die 'Existing registration or identity drift requires operator review.'
  "$firewall_rule" validate "$firewall_app" "$firewall_policy" || die 'Firewall policy validation failed.'
  "$firewall_rule" preview "$firewall_app" "$firewall_policy" >/dev/null || die 'Firewall policy preview failed.'
  "$caddy_route" validate-private "$route_app" "$route_policy" || die 'Private route validation failed.'
  "$firewall_rule" add "$firewall_app" "$firewall_policy" >/dev/null || die 'Firewall registration failed; Omnigent was not activated.'
  ufw_state="$(timeout 10s "$ufw" status numbered | python3 "$preflight" ufw --app "$firewall_app" --bind "$host" --port "$port" --topology "$topology_json")" || die 'UFW managed allowance is unavailable or drifted.'
  case "$ufw_state" in
    present) ;;
    absent) "$ufw" allow in on "$caddy_interface" from "$caddy_address" to "$host" port "$port" proto tcp comment "bootstrap Omnigent Caddy backend $firewall_app" >/dev/null || die 'UFW allowance failed; firewall protection retained.' ;;
    *) die 'Unexpected UFW inspection result.' ;;
  esac
  "$caddy_route" register-private "$route_app" "$route_policy" || die 'Private route registration failed; firewall protection retained.'
  python3 "$preflight" gate --hostname "$hostname" --bind "$host" --port "$port" --route-app "$route_app" \
    --firewall-app "$firewall_app" --caddy-route "$caddy_route" --firewall-rule "$firewall_rule" --ufw "$ufw" || die 'Post-registration protection gate failed.'
fi

for path in "$server_env" "$runner_env"; do
  [[ -e "$path" ]] || (umask 077; set -o noclobber; : > "$path")
done
/usr/bin/python3 "$helper_dir/project_inputs.py" --bootstrap-conf "$BOOTSTRAP_CONFIG_FILE" \
  --server-output "$server_input" --runner-output "$runner_input" \
  --server-env-output "$server_env" --runner-env-output "$runner_env" || die 'Private service input projection failed.'
server_install="$(run_as_service "$server_user" "$server_home" OMNIGENT_SERVICE_ROLE=server bash "$user_run" install)" || die 'Server tool/provider provisioning failed.'
printf '%s\n' "$server_install" | grep -Ev '^OMNIGENT_(TOOL_BIN|TOOL_PYTHON|NODE_BIN|CLI_PREFIX|CHANGED)='
invite_input="$runner_home/config/.runner-invite"
invite_input_inode=''
cleanup_handoffs() {
  cleanup_inputs
  [[ -z "$invite_input_inode" ]] || private_handoff delete "$invite_input" "$runner_user" "$invite_input_inode"
}
trap cleanup_handoffs EXIT
[[ ! -e "$invite_input" && ! -L "$invite_input" ]] || \
  die 'Unexpected protected handoff path; operator review required.'
runner_install="$(run_as_service "$runner_user" "$runner_home" OMNIGENT_SERVICE_ROLE=runner \
  bash "$user_run" install)" || die 'Runner tool/provider provisioning failed.'
printf '%s\n' "$runner_install" | grep -Ev '^OMNIGENT_(TOOL_BIN|TOOL_PYTHON|NODE_BIN|CLI_PREFIX|CHANGED)='

parse_install() {
  local text="$1" prefix="$2" line key value
  while IFS= read -r line; do
    case "$line" in OMNIGENT_TOOL_BIN=*|OMNIGENT_TOOL_PYTHON=*|OMNIGENT_NODE_BIN=*|OMNIGENT_CLI_PREFIX=*|OMNIGENT_CHANGED=*)
      key="${line%%=*}"; value="${line#*=}"; [[ "$value" =~ ^[a-zA-Z0-9_./:-]+$ ]] || die 'Unsafe install metadata.'
      printf -v "$prefix$key" '%s' "$value" ;;
    esac
  done <<< "$text"
}
parse_install "$server_install" SERVER_
parse_install "$runner_install" RUNNER_
[[ -n "${SERVER_OMNIGENT_TOOL_BIN:-}" && -n "${RUNNER_OMNIGENT_TOOL_PYTHON:-}" ]] || die 'Incomplete install metadata.'

# Receipts describe the last health-qualified activation, not the last install.
# A later retry therefore cannot lose restart intent after a partial run.
service_digest() {
  /usr/bin/python3 - "$@" "$helper_dir" <<'PY'
import hashlib
import os
import stat
import sys

home, tool_bin, cli_prefix, unit, role, environment, helpers = sys.argv[1:]
digest = hashlib.sha256()
def include(path, label):
    metadata = os.lstat(path)
    digest.update(f"{label}:{stat.S_IMODE(metadata.st_mode)}:".encode())
    if stat.S_ISLNK(metadata.st_mode):
        digest.update(os.fsencode(os.readlink(path)))
    elif stat.S_ISREG(metadata.st_mode):
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    elif not stat.S_ISDIR(metadata.st_mode):
        raise ValueError("unexpected service artifact")
    digest.update(b"\0")
for root, label in ((os.path.dirname(tool_bin), "tools"), (cli_prefix, "cli")):
    include(root, label)
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted(dirs + files):
            path = os.path.join(directory, name)
            # Bytecode is a runtime cache, not desired application state.
            if "__pycache__" not in path.split(os.sep):
                include(path, label + "/" + os.path.relpath(path, root))
        dirs[:] = [name for name in dirs if name != "__pycache__"]
for name in ("config.yaml", "env", ".bootstrap-providers", ".bootstrap-providers.inference"):
    path = os.path.join(home, "config", name)
    if os.path.lexists(path):
        include(path, "config/" + name)
include(unit, "unit")
include(environment, "system-environment")
for name in ("user-run.sh", "render_config.py", "project_inputs.py", "provision_codex.py",
             "provision_optional.py", "provision_picker.py", "enroll_host.py"):
    include(os.path.join(helpers, name), "helper/" + name)
if role == "server":
    include(os.path.join(helpers, "server-config.yaml"), "helper/server-config.yaml")
    include(os.path.join(helpers, "caddy_preflight.py"), "helper/caddy_preflight.py")
print(digest.hexdigest())
PY
}
save_applied() {
  local path="$1" digest="$2" candidate
  [[ "$digest" =~ ^[0-9a-f]{64}$ ]] || die 'Invalid desired activation digest.'
  candidate="$(mktemp "$state_dir/.activation.XXXXXX")"
  printf '%s\n' "$digest" > "$candidate"; chmod 0600 "$candidate"
  mv -T "$candidate" "$path"
}
server_url="http://$host:$port"
[[ "$integrated" != true ]] || server_url="https://$hostname"
render_unit() {
  local template="$1" destination="$2" changed_var="$3" rendered scratch staging node_bin tool_bin cli_prefix service_env candidate pending intent
  if [[ "$template" == *omnigent-host.service ]]; then
    node_bin="$RUNNER_OMNIGENT_NODE_BIN"; tool_bin="$RUNNER_OMNIGENT_TOOL_BIN"; cli_prefix="$RUNNER_OMNIGENT_CLI_PREFIX"
    service_env="$runner_env"
  else
    node_bin="$SERVER_OMNIGENT_NODE_BIN"; tool_bin="$SERVER_OMNIGENT_TOOL_BIN"; cli_prefix="$SERVER_OMNIGENT_CLI_PREFIX"
    service_env="$server_env"
  fi
  rendered="$(< "$template")"
  for assignment in "NODE_BIN=$node_bin" "TOOL_BIN=$tool_bin" "TOOL_ROOT=$(dirname "$tool_bin")" \
    "CLI_PREFIX=$cli_prefix" "UV_BIN=$(dirname "$OMNIGENT_UV")" "PYTHON_INSTALL_DIR=$OMNIGENT_PYTHON_INSTALL_DIR" \
    "SERVICE_ENV=$service_env" \
    "TOOL_PYTHON=$RUNNER_OMNIGENT_TOOL_PYTHON" "HOST=$host" "PORT=$port" "SERVER=$server_url" \
    "CADDY_PREFLIGHT=$preflight" "HOSTNAME=$hostname" "ROUTE_APP=$route_app" "FIREWALL_APP=$firewall_app" \
    "CADDY_ROUTE=$caddy_route" "FIREWALL_RULE=$firewall_rule"; do
    rendered="${rendered//@${assignment%%=*}@/${assignment#*=}}"
  done
  [[ "$integrated" == true || "$template" != *omnigent.service ]] || rendered="$(grep -v '^ExecStartPre=' <<< "$rendered")"
  staging="$(mktemp -d "$state_dir/.unit.XXXXXX")"
  scratch="$staging/$(basename "$destination")"
  printf '%s\n' "$rendered" > "$scratch"; chmod 0644 "$scratch"
  systemd-analyze verify "$scratch" || die "Rendered $(basename "$destination") failed verification."
  pending="$state_dir/$(basename "$destination").reload-pending"
  if [[ -f "$destination" ]] && cmp -s "$scratch" "$destination"; then rm -f "$scratch"; printf -v "$changed_var" false
  else
    [[ ! -L "$unit_dir" ]] || die 'Linked system unit directory refused.'
    [[ -d "$unit_dir" ]] || install -d -m 0755 "$unit_dir"
    candidate="$(mktemp "$unit_dir/.bootstrap-unit.XXXXXX")"
    if [[ "$test_mode" == 1 ]]; then install -m 0644 "$scratch" "$candidate"; else install -m 0644 -o root -g root "$scratch" "$candidate"; fi
    intent="$(mktemp "$state_dir/.reload-intent.XXXXXX")"
    printf 'pending\n' > "$intent"; chmod 0600 "$intent"; mv -T "$intent" "$pending"
    mv -T "$candidate" "$destination"; rm -f "$scratch"
    printf -v "$changed_var" true
  fi
  if [[ -f "$pending" ]]; then
    systemctl daemon-reload
    rm -f -- "$pending"
  fi
  rmdir "$staging"
}
admit_state_dir
server_unit_changed=false
runner_unit_changed=false
render_unit "$step_dir/omnigent.service" "$unit_dir/omnigent.service" server_unit_changed
render_unit "$step_dir/omnigent-host.service" "$unit_dir/omnigent-host.service" runner_unit_changed
: "${server_unit_changed:?}" "${runner_unit_changed:?}"
systemctl enable omnigent.service omnigent-host.service
server_desired="$(service_digest "$server_home" "$SERVER_OMNIGENT_TOOL_BIN" "$SERVER_OMNIGENT_CLI_PREFIX" "$unit_dir/omnigent.service" server "$server_env")" || die 'Cannot fingerprint desired server activation.'
runner_desired="$(service_digest "$runner_home" "$RUNNER_OMNIGENT_TOOL_BIN" "$RUNNER_OMNIGENT_CLI_PREFIX" "$unit_dir/omnigent-host.service" runner "$runner_env")" || die 'Cannot fingerprint desired runner activation.'
server_was_active=false; systemctl is-active --quiet omnigent.service && server_was_active=true
if [[ "$server_was_active" != true ]]; then systemctl start omnigent.service
elif [[ "$server_unit_changed" == true || "$SERVER_OMNIGENT_CHANGED" == true || "$server_applied" != "$server_desired" ]]; then
  [[ "$integrated" != true ]] || python3 "$preflight" gate --hostname "$hostname" --bind "$host" --port "$port" --route-app "$route_app" --firewall-app "$firewall_app" --caddy-route "$caddy_route" --firewall-rule "$firewall_rule" --ufw "$ufw"
  systemctl restart omnigent.service
fi
systemctl is-active --quiet omnigent.service || die 'Omnigent server is not active.'
run_as_service "$server_user" "$server_home" "${SERVER_OMNIGENT_TOOL_PYTHON}" "$helper_dir/enroll_host.py" wait --server "$server_url" || die 'Omnigent server health check failed.'
save_applied "$server_receipt" "$server_desired"

enrollment_username="$(/usr/bin/python3 "$helper_dir/project_inputs.py" --bootstrap-conf "$BOOTSTRAP_CONFIG_FILE" --check --enrollment-username)" || die 'Configured human enrollment credentials required.'
set +e
run_as_service "$runner_user" "$runner_home" "${RUNNER_OMNIGENT_TOOL_PYTHON}" "$helper_dir/enroll_host.py" reuse --server "$server_url" --username "$enrollment_username"
reuse_status=$?
set -e
if [[ "$reuse_status" == 3 ]]; then
  invite_input_inode="$(private_handoff create "$invite_input" "$runner_user" '')" || die 'Runner invite creation failed.'
  /usr/bin/python3 "$helper_dir/project_inputs.py" --bootstrap-conf "$BOOTSTRAP_CONFIG_FILE" \
    --check --enrollment-output "$invite_input" --enrollment-inode "$invite_input_inode" || die 'Protected human enrollment projection failed.'
  run_as_service "$runner_user" "$runner_home" "${RUNNER_OMNIGENT_TOOL_PYTHON}" "$helper_dir/enroll_host.py" enroll \
    --server "$server_url" --username "$enrollment_username" --credentials-file "$invite_input" || die 'Human account enrollment failed; do not reset accounts or host ID.'
  private_handoff delete "$invite_input" "$runner_user" "$invite_input_inode"
elif [[ "$reuse_status" != 0 ]]; then die 'Stored runner authentication is invalid; operator review required.'
fi
runner_was_active=false; systemctl is-active --quiet omnigent-host.service && runner_was_active=true
if [[ "$runner_was_active" != true ]]; then systemctl start omnigent-host.service
elif [[ "$runner_unit_changed" == true || "$RUNNER_OMNIGENT_CHANGED" == true || "$runner_applied" != "$runner_desired" ]]; then systemctl restart omnigent-host.service
fi
systemctl is-active --quiet omnigent-host.service || die 'Omnigent host is not active.'
run_as_service "$runner_user" "$runner_home" "${RUNNER_OMNIGENT_TOOL_PYTHON}" "$helper_dir/enroll_host.py" verify --server "$server_url" --username "$enrollment_username" || die 'Human-owned host did not connect; review ownership migration without resetting host ID.'
save_applied "$runner_receipt" "$runner_desired"
if [[ "$integrated" == true ]]; then python3 "$acme_dns" "${dns_report[@]}" || die 'Cannot recheck public DNS-01 delegation after activation.'; fi
echo '63-omnigent: isolated server and human-authenticated runner system services provisioned; live UI access, HTTPS, model calls and reboot acceptance remain operator milestones.'
