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
for cmd in runuser python3 timeout getent useradd usermod passwd systemctl systemd-analyze; do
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
    "BOOTSTRAP_CONFIG_FILE=$BOOTSTRAP_CONFIG_FILE" \
    "OMNIGENT_CONFIG_HOME=$home/config" "OMNIGENT_DATA_DIR=$home/data" \
    "TMPDIR=$home/.tmpdir" "${server_extra[@]}" "$@"
}

ensure_account() {
  local account="$1" home="$2" entry uid gid group groups status
  entry="$(getent passwd "$account" || true)"
  if [[ "$test_mode" == 1 && -n "${OMNIGENT_TEST_SERVER_HOME:-}" ]]; then
    [[ "$account" != "$server_user" ]] || entry="${entry%%:*}:x:900:900::$server_home:/usr/sbin/nologin"
    [[ "$account" != "$runner_user" ]] || entry="${entry%%:*}:x:900:900::$runner_home:/usr/sbin/nologin"
  fi
  if [[ -z "$entry" ]]; then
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
  [[ "$group" == "$account:x:$gid:"* ]] || die "$account private primary group is missing."
  [[ "$(id -gn "$account")" == "$account" && "$(id -u "$account")" == "$uid" ]] || die "$account primary identity is invalid."
  groups="$(id -nG "$account")"
  [[ "$groups" == "$account" ]] || die "$account has forbidden supplementary groups: $groups"
  status="$(passwd -S "$account" | awk '{print $2}')"
  [[ "$status" == L || "$status" == LK ]] || { [[ -z "$entry" ]] || usermod --lock "$account"; }
}
ensure_dir() {
  local path="$1" account="$2"
  if [[ "$test_mode" == 1 ]]; then
    if [[ -e "$path" || -L "$path" ]]; then
      [[ -d "$path" && ! -L "$path" ]] || die "Unsafe service directory: $path"
    else install -d -m 0700 "$path"; fi
    chmod 0700 "$path"
    return
  fi
  if [[ -e "$path" || -L "$path" ]]; then
    [[ -d "$path" && ! -L "$path" ]] || die "Unsafe service directory: $path"
    [[ "$(stat -c %U:%G:%a "$path")" == "$account:$account:700" ]] || die "Unexpected owner/mode on $path; refusing recursive repair."
  else
    install -d -m 0700 -o "$account" -g "$account" "$path"
  fi
}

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
ensure_account "$server_user" "$server_home"
ensure_account "$runner_user" "$runner_home"
for pair in "$server_user:$server_home" "$runner_user:$runner_home"; do
  account="${pair%%:*}"; home="${pair#*:}"
  for path in "$home" "$home/config" "$home/data" "$home/.tmpdir"; do ensure_dir "$path" "$account"; done
  run_as_service "$account" "$home" bash "$EE_ROOT/user/init.d/20-python/run.sh"
  run_as_service "$account" "$home" bash "$EE_ROOT/user/init.d/35-node/run.sh"
done
apt-get install -y -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" bubblewrap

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
    if [[ "$test_mode" == 1 ]]; then install -d -m 0700 "$state_dir"; else install -d -m 0700 -o root -g root "$state_dir"; fi
  [[ ! -L "$state_dir" ]] || die 'Unsafe Omnigent policy state directory.'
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

server_install="$(run_as_service "$server_user" "$server_home" OMNIGENT_SERVICE_ROLE=server bash "$user_run" install)" || die 'Server tool/provider provisioning failed.'
printf '%s\n' "$server_install" | grep -Ev '^OMNIGENT_(TOOL_BIN|TOOL_PYTHON|NODE_BIN|CHANGED)='
provider_input="$runner_home/config/.provider-input"
invite_input="$runner_home/config/.runner-invite"
cleanup_handoffs() {
  [[ ! -e "$provider_input" && ! -L "$provider_input" ]] || rm -f -- "$provider_input"
  [[ ! -e "$invite_input" && ! -L "$invite_input" ]] || rm -f -- "$invite_input"
}
trap cleanup_handoffs EXIT
[[ ! -e "$provider_input" && ! -L "$provider_input" && ! -e "$invite_input" && ! -L "$invite_input" ]] || \
  die 'Unexpected protected handoff path; operator review required.'
if [[ "$test_mode" == 1 ]]; then install -d -m 0700 "$state_dir"; else install -d -m 0700 -o root -g root "$state_dir"; fi
  if [[ "$test_mode" == 1 ]]; then install -m 0600 /dev/null "$provider_input"
else install -m 0600 -o "$runner_user" -g "$runner_user" /dev/null "$provider_input"; fi
run_as_service "$server_user" "$server_home" OMNIGENT_SERVICE_ROLE=server bash "$user_run" export-providers > "$provider_input" || die 'Protected provider export failed.'
runner_install="$(run_as_service "$runner_user" "$runner_home" OMNIGENT_SERVICE_ROLE=runner \
  OMNIGENT_PROVIDER_INPUT="$provider_input" bash "$user_run" install)" || die 'Runner tool/provider provisioning failed.'
printf '%s\n' "$runner_install" | grep -Ev '^OMNIGENT_(TOOL_BIN|TOOL_PYTHON|NODE_BIN|CHANGED)='
rm -f "$provider_input"

parse_install() {
  local text="$1" prefix="$2" line key value
  while IFS= read -r line; do
    case "$line" in OMNIGENT_TOOL_BIN=*|OMNIGENT_TOOL_PYTHON=*|OMNIGENT_NODE_BIN=*|OMNIGENT_CHANGED=*)
      key="${line%%=*}"; value="${line#*=}"; [[ "$value" =~ ^[a-zA-Z0-9_./:-]+$ ]] || die 'Unsafe install metadata.'
      printf -v "$prefix$key" '%s' "$value" ;;
    esac
  done <<< "$text"
}
parse_install "$server_install" SERVER_
parse_install "$runner_install" RUNNER_
[[ -n "${SERVER_OMNIGENT_TOOL_BIN:-}" && -n "${RUNNER_OMNIGENT_TOOL_PYTHON:-}" ]] || die 'Incomplete install metadata.'
server_url="http://$host:$port"
[[ "$integrated" != true ]] || server_url="https://$hostname"
render_unit() {
  local template="$1" destination="$2" changed_var="$3" rendered scratch staging node_bin tool_bin
  if [[ "$template" == *omnigent-host.service ]]; then
    node_bin="$RUNNER_OMNIGENT_NODE_BIN"; tool_bin="$RUNNER_OMNIGENT_TOOL_BIN"
  else
    node_bin="$SERVER_OMNIGENT_NODE_BIN"; tool_bin="$SERVER_OMNIGENT_TOOL_BIN"
  fi
  rendered="$(< "$template")"
  for assignment in "NODE_BIN=$node_bin" "TOOL_BIN=$tool_bin" \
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
  if [[ -f "$destination" ]] && cmp -s "$scratch" "$destination"; then rm -f "$scratch"; printf -v "$changed_var" false
  else
    install -d -m 0755 "$unit_dir"; if [[ "$test_mode" == 1 ]]; then install -m 0644 "$scratch" "$destination"; else install -m 0644 -o root -g root "$scratch" "$destination"; fi; rm -f "$scratch"
    printf -v "$changed_var" true; systemctl daemon-reload
  fi
  rmdir "$staging"
}
  if [[ "$test_mode" == 1 ]]; then install -d -m 0700 "$state_dir"; else install -d -m 0700 -o root -g root "$state_dir"; fi
server_unit_changed=false
runner_unit_changed=false
render_unit "$step_dir/omnigent.service" "$unit_dir/omnigent.service" server_unit_changed
render_unit "$step_dir/omnigent-host.service" "$unit_dir/omnigent-host.service" runner_unit_changed
: "${server_unit_changed:?}" "${runner_unit_changed:?}"
systemctl enable omnigent.service omnigent-host.service
server_was_active=false; systemctl is-active --quiet omnigent.service && server_was_active=true
if [[ "$server_was_active" != true ]]; then systemctl start omnigent.service
elif [[ "$server_unit_changed" == true || "$SERVER_OMNIGENT_CHANGED" == true ]]; then
  [[ "$integrated" != true ]] || python3 "$preflight" gate --hostname "$hostname" --bind "$host" --port "$port" --route-app "$route_app" --firewall-app "$firewall_app" --caddy-route "$caddy_route" --firewall-rule "$firewall_rule" --ufw "$ufw"
  systemctl restart omnigent.service
fi
systemctl is-active --quiet omnigent.service || die 'Omnigent server is not active.'
run_as_service "$server_user" "$server_home" "${SERVER_OMNIGENT_TOOL_PYTHON}" "$step_dir/enroll_host.py" wait --server "$server_url" || die 'Omnigent server health check failed.'

set +e
run_as_service "$runner_user" "$runner_home" "${RUNNER_OMNIGENT_TOOL_PYTHON}" "$step_dir/enroll_host.py" reuse --server "$server_url"
reuse_status=$?
set -e
if [[ "$reuse_status" == 3 ]]; then
  if [[ "$test_mode" == 1 ]]; then install -m 0600 /dev/null "$invite_input"
  else install -m 0600 -o "$runner_user" -g "$runner_user" /dev/null "$invite_input"; fi
  run_as_service "$server_user" "$server_home" "${SERVER_OMNIGENT_TOOL_PYTHON}" "$step_dir/enroll_host.py" invite \
    --server "$server_url" --dotenv "$(dirname "$BOOTSTRAP_CONFIG_FILE")/.env" > "$invite_input" || die 'Non-admin runner invite creation failed.'
  run_as_service "$runner_user" "$runner_home" "${RUNNER_OMNIGENT_TOOL_PYTHON}" "$step_dir/enroll_host.py" enroll \
    --server "$server_url" --invite-file "$invite_input" || die 'Non-admin runner enrollment failed; do not reset the account.'
  rm -f "$invite_input"
elif [[ "$reuse_status" != 0 ]]; then die 'Stored runner authentication is invalid; operator review required.'
fi
runner_was_active=false; systemctl is-active --quiet omnigent-host.service && runner_was_active=true
if [[ "$runner_was_active" != true ]]; then systemctl start omnigent-host.service
elif [[ "$runner_unit_changed" == true || "$RUNNER_OMNIGENT_CHANGED" == true ]]; then systemctl restart omnigent-host.service
fi
systemctl is-active --quiet omnigent-host.service || die 'Omnigent host is not active.'
run_as_service "$runner_user" "$runner_home" "${RUNNER_OMNIGENT_TOOL_PYTHON}" "$step_dir/enroll_host.py" verify --server "$server_url" || die 'Runner-owned host did not connect.'
if [[ "$integrated" == true ]]; then python3 "$acme_dns" "${dns_report[@]}" || die 'Cannot recheck public DNS-01 delegation after activation.'; fi
echo '63-omnigent: isolated server and non-admin runner system services provisioned; live HTTPS, model calls and reboot acceptance remain operator milestones.'
