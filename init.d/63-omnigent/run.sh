#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/conf.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/user.sh"

# 63-omnigent — root-only orchestration; all Omnigent files and processes stay
# with the resolved deploy account. Infrastructure changes are deliberately
# ordered firewall -> private route -> fresh gate -> deploy-user activation.

step_dir="$(cd "$(dirname "$0")" && pwd)"
preflight="$step_dir/caddy_preflight.py"
acme_dns="$step_dir/acme_dns.py"
user_run="$step_dir/user-run.sh"
test_mode="${OMNIGENT_TEST_MODE:-0}"
[[ "$test_mode" == 0 || "$test_mode" == 1 ]] || { echo 'ERROR: OMNIGENT_TEST_MODE must be 0 or 1.' >&2; exit 1; }
[[ -n "${BOOTSTRAP_CONFIG_FILE:-}" && -f "$BOOTSTRAP_CONFIG_FILE" ]] || {
  echo 'ERROR: root runner-pinned BOOTSTRAP_CONFIG_FILE is required.' >&2; exit 1;
}
load_conf "$BOOTSTRAP_CONFIG_FILE"
require_deploy_user

deploy_uid="$(id -u "$DEPLOY_USER")"
deploy_group="$(id -gn "$DEPLOY_USER")"
DEPLOY_HOME="$(getent passwd "$DEPLOY_USER" | cut -d: -f6)"
deploy_shell="$(getent passwd "$DEPLOY_USER" | cut -d: -f7)"
if [[ "$test_mode" == 1 && -n "${OMNIGENT_TEST_DEPLOY_HOME:-}" ]]; then
  DEPLOY_HOME="$OMNIGENT_TEST_DEPLOY_HOME"
fi
[[ "$DEPLOY_HOME" =~ ^/[a-zA-Z0-9_./-]+$ && -d "$DEPLOY_HOME" && ! -L "$DEPLOY_HOME" ]] || {
  echo 'ERROR: deploy home is missing, linked, or unsafe.' >&2; exit 1;
}
[[ "$deploy_uid" =~ ^[0-9]+$ && "$deploy_uid" -ne 0 && -n "$deploy_group" ]] || {
  echo 'ERROR: invalid deploy account identity.' >&2; exit 1;
}
getent group "$deploy_group" >/dev/null || { echo 'ERROR: deploy primary group is missing.' >&2; exit 1; }
[[ "$deploy_shell" =~ ^/[a-zA-Z0-9_./-]+$ && "$(stat -c %u "$DEPLOY_HOME")" == "$deploy_uid" ]] || {
  echo 'ERROR: deploy shell or home ownership is invalid.' >&2; exit 1;
}
export DEPLOY_USER DEPLOY_HOME

runtime_dir="/run/user/$deploy_uid"
user_path="$DEPLOY_HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
state_dir=/var/lib/bootstrap-omnigent
if [[ "$test_mode" == 1 ]]; then
  runtime_dir="${OMNIGENT_TEST_RUNTIME_DIR:-$runtime_dir}"
  user_path="${OMNIGENT_TEST_PATH:-$user_path}"
  state_dir="${OMNIGENT_TEST_STATE_DIR:-$state_dir}"
fi
bus_address="unix:path=$runtime_dir/bus"

# Only explicit test controls cross the scrubbed environment in test mode.
# Provider/admin secrets are never forwarded by root; adjacent-.env resolution
# remains available to render_config.py in the deploy-user process.
deploy_extra=()
if [[ "$test_mode" == 1 ]]; then
  for name in TEST_LOG TEST_BIN OMNIGENT_CENTRAL_JSON OMNIGENT_CADDY_ROUTE \
    OMNIGENT_FIREWALL_RULE OMNIGENT_TEST_MODE MISSING_PYTHON OLD_PYTHON BUS_FAIL \
    INSTALL_FAIL VERIFY_FAIL PACKAGE_CHANGE FRAGMENT DROPINS LISTENER POST_LISTENER \
    ACTIVE START_FAIL RENDER_FAIL CONF_PROVIDERS TOPOLOGY_JSON TOPOLOGY_FAIL \
    FIREWALL_JSON FIREWALL_FAIL FIREWALL_NOW FIREWALL_FAIL_CALL ROUTES_JSON \
    ROUTES_FAIL ROUTES_FAIL_CALL ROUTES_DELAY DATE_TICK PREREQUISITE_FAIL \
    FIREWALL_REGISTRY_JSON FIREWALL_REGISTER_FAIL ROUTE_REGISTER_FAIL ROUTE_REGISTRY_JSON OMNIGENT_UFW; do
    [[ -z "${!name+x}" ]] || deploy_extra+=("$name=${!name}")
  done
fi

run_as_deploy() {
  runuser -u "$DEPLOY_USER" -- env -i \
    "HOME=$DEPLOY_HOME" "USER=$DEPLOY_USER" "LOGNAME=$DEPLOY_USER" \
    "SHELL=$deploy_shell" "PATH=$user_path" "LANG=C.UTF-8" \
    "BOOTSTRAP_CONFIG_FILE=$BOOTSTRAP_CONFIG_FILE" \
    "XDG_RUNTIME_DIR=$runtime_dir" "DBUS_SESSION_BUS_ADDRESS=$bus_address" \
    "${deploy_extra[@]}" "$@"
}

die() { echo "ERROR: $*" >&2; exit 1; }

for cmd in runuser loginctl python3 timeout; do
  command -v "$cmd" >/dev/null 2>&1 || die "$cmd is required."
done

# Bubblewrap is a host prerequisite, not part of the uv/user-service boundary.
apt-get install -y -o Dpkg::Options::="--force-confdef" \
  -o Dpkg::Options::="--force-confold" bubblewrap

# Reuse the existing version-pinned user steps without running their runner or
# inventing a second installation implementation.
run_as_deploy bash "$EE_ROOT/user/init.d/20-python/run.sh"
run_as_deploy bash "$EE_ROOT/user/init.d/35-node/run.sh"

loginctl enable-linger "$DEPLOY_USER"
linger="$(loginctl show-user "$DEPLOY_USER" -p Linger --value)" || die 'Cannot inspect deploy-user linger.'
[[ "$linger" == yes ]] || die 'loginctl did not enable deploy-user linger.'

manager_ready=false
for _ in {1..20}; do
  if run_as_deploy systemctl --user show-environment >/dev/null 2>&1; then
    manager_ready=true
    break
  fi
  sleep 0.25
done
[[ "$manager_ready" == true ]] || die 'The real per-user systemd manager is unavailable; no system service will be created.'
if [[ "$test_mode" != 1 ]]; then
  [[ -S "$runtime_dir/bus" && ! -L "$runtime_dir" ]] || die 'The per-user systemd bus socket is absent or unsafe.'
  [[ "$(stat -c %u "$runtime_dir")" == "$deploy_uid" && "$(stat -c %u "$runtime_dir/bus")" == "$deploy_uid" ]] || \
    die 'The per-user runtime directory or bus has unexpected ownership.'
fi

# The user-side preflight validates config, owned unit state, active endpoint,
# current listeners and fresh topology. Its assignment-only output contains no
# provider or administrator secrets.
selection="$(run_as_deploy bash "$user_run" preflight)" || die 'Deploy-user Omnigent preflight failed.'
host='' port='' integrated='' hostname='' route_app='' firewall_app=''
while IFS= read -r line; do
  case "$line" in
    OMNIGENT_HOST=*) host="${line#*=}" ;;
    OMNIGENT_PORT=*) port="${line#*=}" ;;
    OMNIGENT_INTEGRATED=*) integrated="${line#*=}" ;;
    OMNIGENT_HOSTNAME=*) hostname="${line#*=}" ;;
    OMNIGENT_ROUTE_APP=*) route_app="${line#*=}" ;;
    OMNIGENT_FIREWALL_APP=*) firewall_app="${line#*=}" ;;
    *) die 'Unexpected deploy-user preflight output.' ;;
  esac
done <<< "$selection"
[[ "$host" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ && "$port" =~ ^[0-9]+$ ]] || die 'Invalid selected Omnigent endpoint.'
[[ "$integrated" == true || "$integrated" == false ]] || die 'Invalid selected Caddy mode.'

if [[ "$integrated" == false ]]; then
  [[ "$host" == 127.0.0.1 && -z "$hostname" ]] || die 'Invalid standalone selection.'
  run_as_deploy bash "$user_run" install
  echo '63-omnigent: loopback-only server provisioned; HTTPS, persistence and reboot acceptance remain operator milestones.'
  exit 0
fi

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
[[ -x "$caddy_route" && -x "$firewall_rule" && -x "$ufw" ]] || die 'Integrated mode requires installed caddy-route, firewall-rule and ufw CLIs.'

# Fresh root-side discovery is independent of the user preflight observation.
topology_json="$(timeout 20s "$caddy_route" topology --json)" || die 'Fresh root Caddy topology inspection failed.'
topology="$(python3 "$preflight" topology --topology "$topology_json")" || die 'Root Caddy topology is inconsistent.'
gateway="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["gateway"])' "$topology")"
caddy_address="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["caddy_address"])' "$topology")"
caddy_interface="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["caddy_interface"])' "$topology")"
[[ "$gateway" == "$host" ]] || die 'Caddy gateway changed between user and root preflight; retry without activating.'

dns_report=(--hostname "$hostname" --acme-config "$acme_config")
if [[ "$test_mode" == 1 ]]; then
  dns_report+=(--mock-status "${OMNIGENT_TEST_DNS_STATUS:-present}")
fi
python3 "$acme_dns" "${dns_report[@]}" || die 'Integrated acme-dns credentials are missing or invalid; no route was registered.'

if [[ "$test_mode" == 1 ]]; then
  install -d -m 0700 "$state_dir"
else
  install -d -m 0700 -o root -g root "$state_dir"
fi
[[ ! -L "$state_dir" ]] || die 'Unsafe Omnigent policy state directory.'
route_policy="$state_dir/$route_app.private-route.json"
firewall_policy="$state_dir/$firewall_app.firewall.json"
route_candidate="$(python3 "$preflight" policy --hostname "$hostname" --bind "$host" --port "$port")" || die 'Cannot render private route policy.'
firewall_candidate="$(python3 "$preflight" firewall-policy --app "$firewall_app" --port "$port" --topology "$topology_json")" || die 'Cannot render firewall policy.'
write_policy() {
  local destination="$1" candidate="$2" scratch
  [[ ! -L "$destination" && ( ! -e "$destination" || -f "$destination" ) ]] || die "Unsafe policy artifact: $destination"
  if [[ -f "$destination" ]] && [[ "$(< "$destination")" == "$candidate" ]]; then
    chmod 0600 "$destination"
    return
  fi
  scratch="$(mktemp "$state_dir/.policy.XXXXXX")"
  chmod 0600 "$scratch"
  printf '%s\n' "$candidate" > "$scratch"
  mv -T "$scratch" "$destination"
}
write_policy "$firewall_policy" "$firewall_candidate"
write_policy "$route_policy" "$route_candidate"

# Inspect the complete registries before validation/mutation. In particular,
# tombstoned/denied identities are never resurrected by an idempotent rerun.
firewall_report="$state_dir/$firewall_app.firewall-report.json"
route_report="$state_dir/$route_app.route-report.json"
write_report() {
  local destination="$1" scratch
  shift
  scratch="$(mktemp "$state_dir/.report.XXXXXX")"
  chmod 0600 "$scratch"
  "$@" > "$scratch" || die 'Fresh firewall/route registry inspection failed.'
  mv -T "$scratch" "$destination"
}
write_report "$firewall_report" timeout 25s "$firewall_rule" list
write_report "$route_report" timeout 25s "$caddy_route" list --json
python3 "$preflight" registration --hostname "$hostname" --bind "$host" --port "$port" \
  --route-app "$route_app" --firewall-app "$firewall_app" --topology "$topology_json" \
  --firewall-report-file "$firewall_report" --route-report-file "$route_report" || \
  die 'Existing firewall/route registration, tombstone, recovery or identity drift requires operator review.'

"$firewall_rule" validate "$firewall_app" "$firewall_policy" || die 'Firewall policy validation failed.'
"$firewall_rule" preview "$firewall_app" "$firewall_policy" >/dev/null || die 'Firewall policy preview failed.'
"$caddy_route" validate-private "$route_app" "$route_policy" || die 'Private route validation failed.'

# Failure after either mutation intentionally leaves protection registered for
# diagnosis and retry. Never deny/deregister automatically during partial work.
"$firewall_rule" add "$firewall_app" "$firewall_policy" >/dev/null || die 'Firewall registration failed; Omnigent was not installed or activated.'
ufw_state="$(timeout 10s "$ufw" status numbered | python3 "$preflight" ufw \
  --app "$firewall_app" --bind "$host" --port "$port" --topology "$topology_json")" || \
  die 'UFW is inactive, unavailable, or its managed Omnigent allowance is drifted.'
case "$ufw_state" in
  present) ;;
  absent)
    "$ufw" allow in on "$caddy_interface" from "$caddy_address" to "$host" \
      port "$port" proto tcp comment "bootstrap Omnigent Caddy backend $firewall_app" >/dev/null || \
      die 'UFW Caddy-to-Omnigent allowance failed; firewall protection was retained.'
    ;;
  *) die 'Unexpected UFW allowance inspection result.' ;;
esac
"$caddy_route" register-private "$route_app" "$route_policy" || die 'Private route registration failed; firewall protection was retained and Omnigent was not activated.'
python3 "$preflight" gate --hostname "$hostname" --bind "$host" --port "$port" \
  --route-app "$route_app" --firewall-app "$firewall_app" --caddy-route "$caddy_route" \
  --firewall-rule "$firewall_rule" --ufw "$ufw" || die 'Post-registration protection gate failed; Omnigent was not activated.'

run_as_deploy bash "$user_run" install
python3 "$acme_dns" "${dns_report[@]}" || die 'Cannot recheck the Omnigent DNS-01 public delegation after activation.'
echo '63-omnigent: integrated server provisioned; live HTTPS, packet-path, persistence and reboot acceptance remain operator milestones.'
