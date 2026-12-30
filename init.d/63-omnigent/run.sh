#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/conf.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/user.sh"

step_dir="$(cd "$(dirname "$0")" && pwd)"
test_mode="${OMNIGENT_TEST_MODE:-0}"
die() { echo "ERROR: $*" >&2; exit 1; }
[[ "$test_mode" == 0 || "$test_mode" == 1 ]] || die 'Invalid test mode.'
[[ -n "${BOOTSTRAP_CONFIG_FILE:-}" && -f "$BOOTSTRAP_CONFIG_FILE" ]] || die 'Root runner-pinned BOOTSTRAP_CONFIG_FILE is required.'
load_conf "$BOOTSTRAP_CONFIG_FILE"
require_deploy_user
for cmd in runuser python3 timeout getent useradd usermod passwd systemctl systemd-analyze apt-get; do
  command -v "$cmd" >/dev/null 2>&1 || die "$cmd is required."
done
deploy_home="$(getent passwd "$DEPLOY_USER" | cut -d: -f6)"
[[ "$test_mode" != 1 ]] || deploy_home="${OMNIGENT_TEST_DEPLOY_HOME:-$deploy_home}"
[[ "$deploy_home" =~ ^/[a-zA-Z0-9_./-]+$ ]] || die 'Unsafe deploy home.'
for legacy in "$deploy_home/.omnigent" "$deploy_home/.config/systemd/user/omnigent.service" "$deploy_home/.config/systemd/user/omnigent-host.service"; do
  [[ ! -e "$legacy" && ! -L "$legacy" ]] || die "Legacy Omnigent deployment requires separately reviewed retirement: $legacy"
done
runner_user=omnigent-runner
runner_home=/var/lib/omnigent-runner
unit_dir=/etc/systemd/system
state_dir=/var/lib/bootstrap-omnigent
runtime_root=/opt/bootstrap/runtimes
helper_dir=/usr/local/lib/bootstrap/omnigent
if [[ "$test_mode" == 1 ]]; then
  runner_home="${OMNIGENT_TEST_RUNNER_HOME:-$runner_home}"
  unit_dir="${OMNIGENT_SYSTEM_UNIT_DIR:-${OMNIGENT_TEST_UNIT_DIR:-$unit_dir}}"
  state_dir="${OMNIGENT_TEST_STATE_DIR:-$state_dir}"
  runtime_root="${OMNIGENT_TEST_RUNTIME_ROOT:-$runtime_root}"
  helper_dir="${OMNIGENT_TEST_HELPER_DIR:-$helper_dir}"
fi

admit_state_dir() {
  local destination="$1" required_mode="${2-700}" current=/ part expected_uid=0
  local -a parts=()
  [[ "$test_mode" != 1 ]] || expected_uid="$(/usr/bin/id -u)"
  [[ "$destination" =~ ^/[a-zA-Z0-9_./-]+$ ]] || die 'Unsafe managed root path.'
  IFS=/ read -ra parts <<< "${destination#/}"
  for part in "${parts[@]}"; do
    [[ "$part" != . && "$part" != .. ]] || die 'Unsafe managed path.'
    current="${current%/}/$part"
    [[ ! -L "$current" && ( ! -e "$current" || -d "$current" ) ]] || die 'Unsafe managed directory.'
    if [[ -e "$current" ]]; then
      [[ "$(stat -c %u "$current")" == 0 || "$(stat -c %u "$current")" == "$expected_uid" ]] || die 'Foreign managed ancestor.'
      (( (8#$(stat -c %a "$current") & 0022) == 0 )) || die 'Writable managed ancestor.'
    fi
  done
  [[ ! -e "$destination" || "$(stat -c %u "$destination")" == "$expected_uid" ]] || die 'Foreign managed root directory.'
  [[ -z "$required_mode" || ! -e "$destination" || "$(stat -c %a "$destination")" == "$required_mode" ]] || die 'Foreign managed directory mode.'
}
ensure_account() {
  local mode="${1:-create}" entry uid gid home_actual shell_actual group status
  entry="$(getent passwd "$runner_user" || true)"
  if [[ "$test_mode" == 1 && -n "$entry" ]]; then
    entry="$runner_user:x:900:900::$runner_home:/usr/sbin/nologin"
  fi
  if [[ -z "$entry" ]]; then
    [[ -z "$(getent group "$runner_user" || true)" ]] || die 'Foreign preexisting runner group.'
    [[ "$mode" != check ]] || return 0
    useradd --system --user-group --no-create-home --home-dir "$runner_home" --shell /usr/sbin/nologin "$runner_user"
    usermod --lock "$runner_user"
    entry="$(getent passwd "$runner_user")"
  fi
  IFS=: read -r _ _ uid gid _ home_actual shell_actual <<< "$entry"
  [[ "$uid" =~ ^[0-9]+$ && "$uid" -gt 0 && "$uid" -lt 1000 ]] || die 'Runner is not a nonzero system UID.'
  [[ "$home_actual" == "$runner_home" && "$shell_actual" == /usr/sbin/nologin ]] || die 'Runner home or shell differs from private identity.'
  group="$(getent group "$runner_user" || true)"
  [[ "$group" == "$runner_user:x:$gid:" ]] || die 'Runner requires a private primary group with no supplementary members.'
  [[ "$(id -gn "$runner_user")" == "$runner_user" && "$(id -u "$runner_user")" == "$uid" && "$(id -nG "$runner_user")" == "$runner_user" ]] || die 'Runner identity or supplementary groups are invalid.'
  status="$(passwd -S "$runner_user" | awk '{print $2}')"
  [[ "$status" == L || "$status" == LK ]] || die 'Runner must already be locked; refusing adoption.'
}
ensure_dir() {
  local path="$1" mode="${2:-create}"
  [[ ! -L "$path" ]] || die 'Linked runner directory.'
  if [[ -e "$path" ]]; then
    [[ -d "$path" && "$(stat -c %a "$path")" == 700 ]] || die 'Unsafe runner directory.'
    [[ "$test_mode" == 1 || "$(stat -c %U:%G "$path")" == "$runner_user:$runner_user" ]] || die 'Foreign runner directory; refusing repair.'
  elif [[ "$mode" != check ]]; then
    if [[ "$test_mode" == 1 ]]; then install -d -m 0700 "$path";
    else install -d -m 0700 -o "$runner_user" -g "$runner_user" "$path"; fi
  fi
}
read_applied() {
  local path="$1" expected_uid=0
  [[ "$test_mode" != 1 ]] || expected_uid="$(/usr/bin/id -u)"
  [[ ! -L "$path" ]] || die 'Linked activation receipt refused.'
  if [[ -e "$path" ]]; then
    [[ -f "$path" && "$(stat -c %u:%a:%h "$path")" == "$expected_uid:600:1" && "$(< "$path")" =~ ^[0-9a-f]{64}$ ]] || die 'Foreign or invalid activation receipt.'
    printf '%s' "$(< "$path")"
  fi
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
    elif mode == "delete":
        metadata = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
        if (stat.S_ISREG(metadata.st_mode) and metadata.st_uid == uid and
                f"{metadata.st_dev}:{metadata.st_ino}" == inode):
            os.unlink(parts[-1], dir_fd=directory)
    else:
        raise ValueError("mode")
except (OSError, ValueError):
    if mode == "create":
        sys.exit("ERROR: Protected handoff operation refused.")
finally:
    os.close(directory)
PY
}

runtime_selection="$(/usr/bin/python3 "$step_dir/../lib/runtime.py" validate --root "$runtime_root" \
  --python-request "${EE_PYTHON_VERSION:-${_TOOL_VERSION[python]:-latest}}" \
  --uv-request "${EE_UV_VERSION:-${_TOOL_VERSION[uv]:-latest}}" \
  --node-request "${EE_NODE_VERSION:-${_TOOL_VERSION[node]:-latest}}")" || die 'Shared runtimes missing or invalid; run independent root steps 15-python-runtime and 25-node-runtime before step 63.'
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
/usr/bin/python3 -c 'import sys; sys.exit(tuple(map(int, sys.argv[1].split("."))) < (3, 12))' "$OMNIGENT_PYTHON_VERSION" || die 'Omnigent requires managed CPython 3.12+.'
/usr/bin/python3 -c 'import yaml' 2>/dev/null || die 'System python3-yaml is required; run root step 05-packages.'
/usr/bin/python3 "$step_dir/project_inputs.py" --check --bootstrap-conf "$BOOTSTRAP_CONFIG_FILE" || die 'Private runner input preflight failed.'
# The container helper owns mode/URL admission, route immutability, protected
# coordinator inputs, and health-qualified container activation receipts.
selection="$(/usr/bin/python3 "$step_dir/coordinator_inputs.py" preflight --bootstrap-conf "$BOOTSTRAP_CONFIG_FILE")" || die 'Coordinator admission failed.'
server_url="$(/usr/bin/python3 -c 'import json,sys; print(json.loads(sys.argv[1])["server_url"])' "$selection")"
OMNIGENT_VERSION="$(/usr/bin/python3 -c 'import json,sys; print(json.loads(sys.argv[1])["version"])' "$selection")"
coordinator_image="$(/usr/bin/python3 -c 'import json,sys; print(json.loads(sys.argv[1])["image"])' "$selection")"
[[ "$coordinator_image" =~ ^ghcr.io/omnigent-ai/omnigent-server@sha256:[0-9a-f]{64}$ ]] || die 'Unsafe coordinator image selection.'
[[ "$OMNIGENT_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$server_url" =~ ^https?://[a-zA-Z0-9.:-]+$ ]] || die 'Unsafe coordinator selection.'

admit_state_dir "$state_dir"
admit_state_dir "$unit_dir" ''
admit_state_dir "$helper_dir" ''
runner_receipt="$state_dir/runner.applied.sha256"
runner_env="$state_dir/runner.environment"
runner_applied="$(read_applied "$runner_receipt")"
pending="$state_dir/omnigent-host.service.reload-pending"
for path in "$runner_env" "$pending"; do
  [[ ! -L "$path" ]] || die 'Linked runner activation state.'
  if [[ -e "$path" ]]; then
    expected_uid=0; [[ "$test_mode" != 1 ]] || expected_uid="$(/usr/bin/id -u)"
    [[ -f "$path" && "$(stat -c %u:%a:%h "$path")" == "$expected_uid:600:1" ]] || die 'Foreign runner activation state.'
  fi
done
[[ ! -e "$pending" || "$(< "$pending")" == pending ]] || die 'Invalid reload intent.'
runner_input="$runner_home/config/.bootstrap-input.json"
invite_input="$runner_home/config/.runner-invite"
for path in "$runner_input" "$invite_input"; do
  [[ ! -e "$path" && ! -L "$path" ]] || die 'Unexpected private handoff; operator review required.'
done
ensure_account check
for path in "$runner_home" "$runner_home/config" "$runner_home/data" "$runner_home/.tmpdir" \
  "$runner_home/tools" "$runner_home/tools/python-$OMNIGENT_PYTHON_VERSION" "$runner_home/tools/python-$OMNIGENT_PYTHON_VERSION/bin" \
  "$runner_home/cli" "$runner_home/cli/node-v$OMNIGENT_NODE_VERSION" "$runner_home/cli/node-v$OMNIGENT_NODE_VERSION/bin" \
  "$runner_home/.cache" "$runner_home/.cache/uv" "$runner_home/.cache/npm"; do ensure_dir "$path" check; done
unit="$unit_dir/omnigent-host.service"
[[ ! -L "$unit" ]] || die 'Linked runner unit.'
if [[ -e "$unit" ]]; then
  [[ -f "$unit" ]] || die 'Foreign runner unit.'
  grep -Fq '# bootstrap-managed: init.d/63-omnigent' "$unit" || die 'Foreign runner unit.'
  [[ "$test_mode" == 1 || "$(stat -c %u:%a:%h "$unit")" == 0:644:1 ]] || die 'Foreign runner unit metadata.'
fi
fragment="$(systemctl show omnigent-host.service -p FragmentPath --value)"
[[ -z "$fragment" || "$fragment" == "$unit" ]] || die 'Foreign/vendor runner unit.'
[[ -z "$(systemctl show omnigent-host.service -p DropInPaths --value)" ]] || die 'Runner drop-ins require review.'

[[ -e "$state_dir" ]] || install -d -m 0700 "$state_dir"
ensure_account
for path in "$runner_home" "$runner_home/config" "$runner_home/data" "$runner_home/.tmpdir"; do ensure_dir "$path"; done
apt-get install -y -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" bubblewrap
current=/
IFS=/ read -ra helper_parts <<< "${helper_dir#/}"
for part in "${helper_parts[@]}"; do
  current="${current%/}/$part"
  [[ -e "$current" ]] || install -d -m 0755 "$current"
  [[ "$test_mode" == 1 ]] || (( (8#$(stat -c %a "$current") & 0001) != 0 )) || die 'Helper ancestor is not service-accessible.'
done
for helper in user-run.sh runner_environment.py render_config.py project_inputs.py server-config.yaml provision_codex.py provision_optional.py provision_picker.py provision_native_web.py enroll_host.py; do
  destination="$helper_dir/$helper"
  [[ ! -L "$destination" && ( ! -e "$destination" || -f "$destination" ) ]] || die 'Unsafe installed helper.'
  [[ "$test_mode" == 1 || ! -e "$destination" || "$(stat -c %u:%a:%h "$destination")" == 0:644:1 ]] || die 'Foreign installed helper.'
  if ! cmp -s "$step_dir/$helper" "$destination"; then
    candidate="$(mktemp "$helper_dir/.helper.XXXXXX")"
    install -m 0644 "$step_dir/$helper" "$candidate"
    mv -T "$candidate" "$destination"
  fi
done
runner_input_inode=''; invite_input_inode=''
cleanup_handoffs() {
  [[ -z "$runner_input_inode" ]] || private_handoff delete "$runner_input" "$runner_user" "$runner_input_inode"
  [[ -z "$invite_input_inode" ]] || private_handoff delete "$invite_input" "$runner_user" "$invite_input_inode"
}
trap cleanup_handoffs EXIT
runner_input_inode="$(private_handoff create "$runner_input" "$runner_user" '')" || die 'Runner input creation failed.'
[[ -e "$runner_env" ]] || (umask 077; set -o noclobber; : > "$runner_env")
/usr/bin/python3 "$helper_dir/project_inputs.py" --bootstrap-conf "$BOOTSTRAP_CONFIG_FILE" --runner-output "$runner_input" --runner-env-output "$runner_env" || die 'Private runner input projection failed.'
service_extra=()
if [[ "$test_mode" == 1 ]]; then
  for name in TEST_LOG TEST_BIN OMNIGENT_TEST_MODE MISSING_PYTHON OLD_PYTHON INSTALL_FAIL VERIFY_FAIL PACKAGE_CHANGE RENDER_FAIL CONF_PROVIDERS ENROLL_FAIL CODEX_FAIL CODEX_RESULT OPTIONAL_FAIL OPTIONAL_RESULT READY_HARNESSES PICKER_FAIL PICKER_RESULT; do
    [[ -z "${!name+x}" ]] || service_extra+=("$name=${!name}")
  done
fi
run_as_runner() {
  runuser -u "$runner_user" -- env -i "HOME=$runner_home" "USER=$runner_user" "LOGNAME=$runner_user" SHELL=/usr/sbin/nologin \
    "PATH=$runner_home/.local/bin:/usr/local/bin:/usr/bin:/bin" LANG=C.UTF-8 \
    "OMNIGENT_UV=$OMNIGENT_UV" "OMNIGENT_PYTHON=$OMNIGENT_PYTHON" "OMNIGENT_PYTHON_VERSION=$OMNIGENT_PYTHON_VERSION" \
    "OMNIGENT_NODE_BIN=$OMNIGENT_NODE_BIN" "OMNIGENT_NODE_VERSION=$OMNIGENT_NODE_VERSION" "OMNIGENT_VERSION=$OMNIGENT_VERSION" \
    "OMNIGENT_PYTHON_INSTALL_DIR=$OMNIGENT_PYTHON_INSTALL_DIR" "OMNIGENT_CONFIG_HOME=$runner_home/config" \
    "OMNIGENT_DATA_DIR=$runner_home/data" "TMPDIR=$runner_home/.tmpdir" "${service_extra[@]}" "$@"
}
runner_install="$(run_as_runner OMNIGENT_SERVICE_ROLE=runner bash "$helper_dir/user-run.sh" install 2>&1)" || {
  runner_status=$?
  while IFS= read -r line; do
    if [[ "$line" =~ ^ERROR:\ SAFE_HELPER:\ operation=(package-install|codex|provider-render|optional-harness|picker|native-web)\ exit=[0-9]+\ reason=(HELPER_FAILED|OWNERSHIP_REVIEW|INPUT_REVIEW|API_COMPATIBILITY|NETWORK_OR_REGISTRY)\;\ check\ admitted\ inputs,\ private\ ownership\ and\ pinned\ API\ compatibility\.$ ]]; then
      printf '%s\n' "$line" >&2
    fi
  done <<< "$runner_install"
  die "Runner tool/provider provisioning failed (SAFE_RUNNER: exit=$runner_status); inspect helper operation code, prerequisites and private ownership."
}
while IFS= read -r line; do
  case "$line" in
    OMNIGENT_TOOL_BIN=*|OMNIGENT_TOOL_PYTHON=*|OMNIGENT_NODE_BIN=*|OMNIGENT_CLI_PREFIX=*|OMNIGENT_CHANGED=*)
      key="${line%%=*}"; value="${line#*=}"
      [[ "$value" =~ ^[a-zA-Z0-9_./:-]+$ ]] || die 'Unsafe install metadata.'
      printf -v "RUNNER_$key" '%s' "$value" ;;
    'RESULT: changed'|'RESULT: unchanged') printf '%s\n' "$line" ;;
    *) : ;; # Unknown helper records may contain private stdout/stderr.
  esac
done <<< "$runner_install"
for name in TOOL_BIN TOOL_PYTHON NODE_BIN CLI_PREFIX CHANGED; do
  key="RUNNER_OMNIGENT_$name"; [[ -n "${!key:-}" ]] || die 'Incomplete runner install metadata.'
done

run_as_runner "$RUNNER_OMNIGENT_TOOL_PYTHON" -I -c '
import sys, yaml
from omnigent.spec import parse_default_policies
from omnigent.policies.builtins.safety import enforce_sandbox
with open(sys.argv[1]) as source:
    policies = yaml.safe_load(source)["policies"]
assert len(parse_default_policies(policies)) == 1
arguments = policies["admin__bootstrap_sandbox"]["function"]["arguments"]
event = {"type": "tool_call", "data": {"name": "sys_agent_start", "arguments": {}}}
forced = enforce_sandbox(**arguments)(event)["data"]["arguments"]["sandbox"]
assert forced == {"type": "linux_bwrap", "allow_network": True, "write_paths": ["."], "read_paths": [], "env_passthrough": []}
' "$helper_dir/server-config.yaml" || die 'Pinned runner package cannot transform the mandatory coordinator sandbox baseline.'

rendered="$(< "$step_dir/omnigent-host.service")"
for assignment in "NODE_BIN=$RUNNER_OMNIGENT_NODE_BIN" "TOOL_BIN=$RUNNER_OMNIGENT_TOOL_BIN" \
  "TOOL_ROOT=$(dirname "$RUNNER_OMNIGENT_TOOL_BIN")" "CLI_PREFIX=$RUNNER_OMNIGENT_CLI_PREFIX" \
  "UV_BIN=$(dirname "$OMNIGENT_UV")" "PYTHON_INSTALL_DIR=$OMNIGENT_PYTHON_INSTALL_DIR" \
  "SERVICE_ENV=$runner_env" "TOOL_PYTHON=$RUNNER_OMNIGENT_TOOL_PYTHON" "SERVER=$server_url"; do
  rendered="${rendered//@${assignment%%=*}@/${assignment#*=}}"
done
staging="$(mktemp -d "$state_dir/.unit.XXXXXX")"
scratch="$staging/omnigent-host.service"
printf '%s\n' "$rendered" > "$scratch"; chmod 0644 "$scratch"
systemd-analyze verify "$scratch" || die 'Rendered runner unit failed verification.'
runner_unit_changed=false
if ! cmp -s "$scratch" "$unit"; then
  [[ -d "$unit_dir" ]] || install -d -m 0755 "$unit_dir"
  candidate="$(mktemp "$unit_dir/.bootstrap-unit.XXXXXX")"
  install -m 0644 "$scratch" "$candidate"
  intent="$(mktemp "$state_dir/.reload-intent.XXXXXX")"
  printf 'pending\n' > "$intent"; chmod 0600 "$intent"; mv -T "$intent" "$pending"
  mv -T "$candidate" "$unit"
  runner_unit_changed=true
fi
if [[ -f "$pending" ]]; then systemctl daemon-reload; rm -f -- "$pending"; fi
rm -f "$scratch"; rmdir "$staging"
systemctl enable omnigent-host.service
# Enrollment mutates host config, so qualify and fingerprint only after it.
/usr/bin/python3 "$step_dir/coordinator_inputs.py" apply --bootstrap-conf "$BOOTSTRAP_CONFIG_FILE" --admitted-image "$coordinator_image" --admitted-release "$OMNIGENT_VERSION" || die 'Coordinator activation or readiness failed.'
run_as_runner "$RUNNER_OMNIGENT_TOOL_PYTHON" "$helper_dir/enroll_host.py" wait --server "$server_url" || die 'Coordinator health check failed.'
enrollment_username="$(/usr/bin/python3 "$helper_dir/project_inputs.py" --bootstrap-conf "$BOOTSTRAP_CONFIG_FILE" --check --enrollment-username)" || die 'Configured human enrollment credentials required.'
set +e
run_as_runner "$RUNNER_OMNIGENT_TOOL_PYTHON" "$helper_dir/enroll_host.py" reuse --server "$server_url" --username "$enrollment_username"
reuse_status=$?
set -e
if [[ "$reuse_status" == 3 ]]; then
  invite_input_inode="$(private_handoff create "$invite_input" "$runner_user" '')" || die 'Enrollment handoff creation failed.'
  /usr/bin/python3 "$helper_dir/project_inputs.py" --bootstrap-conf "$BOOTSTRAP_CONFIG_FILE" --check --enrollment-output "$invite_input" --enrollment-inode "$invite_input_inode" || die 'Protected human enrollment projection failed.'
  run_as_runner "$RUNNER_OMNIGENT_TOOL_PYTHON" "$helper_dir/enroll_host.py" enroll --server "$server_url" --username "$enrollment_username" --credentials-file "$invite_input" || die 'Human enrollment failed; do not reset accounts or host ID.'
  private_handoff delete "$invite_input" "$runner_user" "$invite_input_inode"
  invite_input_inode=''
elif [[ "$reuse_status" != 0 ]]; then die 'Stored runner authentication invalid; operator review required.'
fi
runner_digest() {
  /usr/bin/python3 - "$runner_home" "$RUNNER_OMNIGENT_TOOL_BIN" "$RUNNER_OMNIGENT_CLI_PREFIX" "$unit" "$runner_env" "$helper_dir" <<'PY'
import hashlib
import os
import stat
import sys

home, tool_bin, cli_prefix, unit, environment, helpers = sys.argv[1:]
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
            if "__pycache__" not in path.split(os.sep):
                include(path, label + "/" + os.path.relpath(path, root))
        dirs[:] = [name for name in dirs if name != "__pycache__"]
for name in ("config.yaml", "env", ".bootstrap-providers", ".bootstrap-providers.inference"):
    path = os.path.join(home, "config", name)
    if os.path.lexists(path):
        include(path, "config/" + name)
include(unit, "unit")
include(environment, "system-environment")
for name in ("user-run.sh", "runner_environment.py", "render_config.py", "project_inputs.py", "provision_codex.py",
             "provision_optional.py", "provision_picker.py", "provision_native_web.py", "enroll_host.py"):
    include(os.path.join(helpers, name), "helper/" + name)
print(digest.hexdigest())
PY
}
runner_desired="$(runner_digest)" || die 'Cannot fingerprint desired runner activation.'
runner_was_active=false; systemctl is-active --quiet omnigent-host.service && runner_was_active=true
if [[ "$runner_was_active" != true ]]; then systemctl start omnigent-host.service
elif [[ "$runner_unit_changed" == true || "$RUNNER_OMNIGENT_CHANGED" == true || "$runner_applied" != "$runner_desired" ]]; then systemctl restart omnigent-host.service; fi
systemctl is-active --quiet omnigent-host.service || die 'Omnigent host is not active.'
run_as_runner "$RUNNER_OMNIGENT_TOOL_PYTHON" "$helper_dir/enroll_host.py" verify --server "$server_url" --username "$enrollment_username" || die 'Human-owned host did not connect; review migration without resetting host ID.'
# Initial service startup creates the host identity in config.yaml. Retain that
# health-qualified state so the first unchanged rerun does not restart it.
runner_desired="$(runner_digest)" || die 'Cannot fingerprint verified runner activation.'
[[ "$runner_desired" =~ ^[0-9a-f]{64}$ ]] || die 'Invalid desired runner activation digest.'
candidate="$(mktemp "$state_dir/.activation.XXXXXX")"
printf '%s\n' "$runner_desired" > "$candidate"; chmod 0600 "$candidate"
mv -T "$candidate" "$runner_receipt"
echo '63-omnigent: container coordinator and private native runner provisioned; live UI, model calls, sandbox and reboot acceptance remain operator milestones.'
