#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/ban-policy.sh"
STEP_DIR="$(dirname "$0")"
BOUNCER_CONFIG=/etc/crowdsec/bouncers/crowdsec-firewall-bouncer.yaml

configure_bouncer_ban_policy() {
  local template="$STEP_DIR/firewall-bouncer.yaml.local"
  BOUNCER_BAN_CHAINS=(INPUT FORWARD)
  if iptables -w -S DOCKER-USER >/dev/null 2>&1 || ip6tables -w -S DOCKER-USER >/dev/null 2>&1; then
    require_docker_ban_chains
    BOUNCER_BAN_CHAINS+=(DOCKER-USER)
  else
    template="$STEP_DIR/firewall-bouncer-host.yaml.local"
  fi
  # Parse YAML without invoking the bouncer: its -t flag initializes/cleans up
  # real firewall state. Never print parser errors containing config/credentials.
  python3 - "$BOUNCER_CONFIG" "$template" <<'PY'
import sys

import yaml

try:
    for path in sys.argv[1:]:
        with open(path, encoding="utf-8") as source:
            if not isinstance(yaml.safe_load(source), dict):
                raise ValueError("expected mapping")
except (OSError, ValueError, yaml.YAMLError):
    sys.exit("ERROR: invalid bouncer YAML; inspect locally without publishing secrets.")
PY
  install_ban_policy "$template" "$BOUNCER_CONFIG.local"
}

verify_bouncer_ban_jumps() {
  local binary chain attempt present
  # A simple-type unit can report active before the bouncer creates its jumps.
  for ((attempt=0; attempt<10; attempt++)); do
    present=true
    for binary in iptables ip6tables; do
      for chain in "${BOUNCER_BAN_CHAINS[@]}"; do
        "$binary" -w -C "$chain" -j CROWDSEC_CHAIN >/dev/null 2>&1 || present=false
      done
    done
    [[ "$present" == true ]] && return 0
    sleep 1
  done
  echo 'ERROR: missing CrowdSec ban jump; inspect bouncer locally and retain the migration gate.' >&2
  return 1
}

# Operator-only targeted application leaves apt, LAPI, UFW and acquisition alone.
if [[ "${1:-}" == --ban-policy-only && $# == 1 ]]; then
  systemctl is-active --quiet crowdsec-firewall-bouncer || { echo 'ERROR: bouncer must already be active.' >&2; exit 1; }
  ufw status | grep 'Status: active' >/dev/null || { echo 'ERROR: active UFW is required.' >&2; exit 1; }
  configure_bouncer_ban_policy
  if [[ "$BAN_POLICY_CHANGED" == true ]]; then systemctl restart crowdsec-firewall-bouncer; fi
  systemctl is-active --quiet crowdsec-firewall-bouncer
  verify_bouncer_ban_jumps
  echo 'Bouncer ban jumps present; ordering, decision hydration and controlled bans remain operator checks.'
  exit 0
fi
[[ $# == 0 ]] || { echo 'Usage: run.sh [--ban-policy-only]' >&2; exit 1; }
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/user.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/caddy-log.sh"
BOOTSTRAP_USER="${BOOTSTRAP_USER:-$(env_file_value BOOTSTRAP_USER || true)}"
require_deploy_user
resolve_caddy_log RESOLVED_CADDY_LOG

if ! command -v ufw >/dev/null 2>&1 || ! ufw status | grep 'Status: active' >/dev/null; then
  echo 'ERROR: CrowdSec requires active UFW; run 52-ufw first.' >&2
  exit 1
fi
if ! ufw status verbose | grep 'Default: deny (incoming)' >/dev/null; then
  echo 'ERROR: LAPI requires UFW default deny incoming; run 52-ufw first.' >&2
  exit 1
fi

# Docker and edge are provisioned at 50, UFW at 52.
# All edge members are trusted LAPI callers, not just Caddy's reserved address.
apt-get install -y nftables
for cmd in docker jq nft ufw python3; do
  command -v "$cmd" >/dev/null || { echo "ERROR: missing $cmd" >&2; exit 1; }
done
ufw status | grep '^Status: active$' >/dev/null || { echo 'ERROR: active UFW required' >&2; exit 1; }
docker network inspect edge >/dev/null 2>&1 || {
  echo 'ERROR: edge network missing; run root-tier 50-docker first' >&2; exit 1;
}
bridge_json=$(docker network inspect bridge)
edge_json=$(docker network inspect edge)
gateway=$(jq -er '[.[0].IPAM.Config[] | .Gateway | select(type == "string" and (contains(":") | not))] | if length == 1 then .[0] else error("expected one default bridge IPv4 gateway") end' <<< "$bridge_json")
# Explicit daemon host-gateway overrides must agree; do not guess effective CLI overrides.
if [[ -f /etc/docker/daemon.json ]]; then
  jq -e --arg ip "$gateway" '(."host-gateway-ip" // $ip) == $ip and
    (."host-gateway-ips" // [$ip]) == [$ip]' /etc/docker/daemon.json >/dev/null || {
    echo 'ERROR: unsupported host-gateway override; restore default bridge mapping' >&2; exit 1;
  }
fi
edge_subnet=$(jq -er '[.[0].IPAM.Config[] | .Subnet | select(contains(":") | not)] | if length == 1 then .[0] else error("expected one edge IPv4 subnet") end' <<< "$edge_json")
edge_bridge=$(jq -er '.[0] | if .Driver != "bridge" or .Internal then error("unsupported edge") else
  .Options["com.docker.network.bridge.name"] // ("br-" + (.Id[0:12])) end' <<< "$edge_json")
[[ "$edge_bridge" =~ ^[a-zA-Z0-9_.-]{1,15}$ ]] || { echo 'ERROR: invalid edge bridge' >&2; exit 1; }
python3 -c 'import ipaddress,sys; a=ipaddress.IPv4Address(sys.argv[1]); n=ipaddress.IPv4Network(sys.argv[2]); assert a.is_private and not a.is_loopback and not a.is_unspecified; assert a not in n' "$gateway" "$edge_subnet"
ip -4 address show | grep -F "inet $gateway/" >/dev/null || { echo 'ERROR: gateway not assigned on host' >&2; exit 1; }

# This native-host endpoint traverses INPUT, not Docker published-port forwarding.
# A dedicated early drop survives broad accepts in later firewall-manager chains.
install -d -m 0755 /etc/nftables.d
guard=/etc/nftables.d/bootstrap-crowdsec.nft
[[ ! -L "$guard" ]] || { echo 'ERROR: unsafe LAPI guard' >&2; exit 1; }
if [[ -e "$guard" ]] && ! grep -qF '# Managed by bootstrap/init.d/54-crowdsec' "$guard"; then
  echo 'ERROR: operator-owned LAPI guard' >&2; exit 1
fi
if [[ ! -e "$guard" ]] && nft list table inet bootstrap_crowdsec >/dev/null 2>&1; then
  echo 'ERROR: unowned live LAPI table' >&2; exit 1
fi
guard_text="# Managed by bootstrap/init.d/54-crowdsec
add table inet bootstrap_crowdsec
flush table inet bootstrap_crowdsec
table inet bootstrap_crowdsec {
 chain input {
  type filter hook input priority -10; policy accept;
  ip daddr $gateway tcp dport 8080 iifname \"lo\" accept
  ip daddr $gateway tcp dport 8080 iifname \"$edge_bridge\" ip saddr $edge_subnet accept
  ip daddr $gateway tcp dport 8080 drop
 }
}"
guard_candidate=$(mktemp /etc/nftables.d/.crowdsec.XXXXXX)
printf '%s\n' "$guard_text" > "$guard_candidate"
nft --check --file "$guard_candidate"
cmp -s "$guard_candidate" "$guard" || install -m 0644 "$guard_candidate" "$guard"
rm -f "$guard_candidate"
nft --file "$guard"
ufw allow in on "$edge_bridge" from "$edge_subnet" to "$gateway" port 8080 proto tcp comment 'bootstrap CrowdSec edge LAPI'
unit=/etc/systemd/system/bootstrap-crowdsec-guard.service
unit_text='# Managed by bootstrap/init.d/54-crowdsec
[Unit]
Description=Bootstrap CrowdSec LAPI INPUT guard
Requires=docker.service
After=docker.service ufw.service
Before=crowdsec.service crowdsec-firewall-bouncer.service
[Service]
Type=oneshot
ExecStart=/usr/sbin/nft --file /etc/nftables.d/bootstrap-crowdsec.nft
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target'
[[ ! -L "$unit" ]] || exit 1
if [[ -e "$unit" ]] && ! grep -qF '# Managed by bootstrap/init.d/54-crowdsec' "$unit"; then
  echo 'ERROR: operator-owned guard unit' >&2; exit 1
fi
if [[ ! -f "$unit" || "$(cat "$unit")" != "$unit_text" ]]; then
  printf '%s\n' "$unit_text" > "$unit"
fi
install -d -m 0755 /etc/systemd/system/crowdsec.service.d
dependency=/etc/systemd/system/crowdsec.service.d/bootstrap-guard.conf
dependency_text='# Managed by bootstrap/init.d/54-crowdsec
[Unit]
Requires=bootstrap-crowdsec-guard.service
After=bootstrap-crowdsec-guard.service'
if [[ -L "$dependency" ]] || { [[ -e "$dependency" ]] && ! grep -qF '# Managed by bootstrap/init.d/54-crowdsec' "$dependency"; }; then
  echo 'ERROR: operator-owned guard dependency' >&2; exit 1
fi
if [[ ! -f "$dependency" || "$(cat "$dependency")" != "$dependency_text" ]]; then
  printf '%s\n' "$dependency_text" > "$dependency"
fi
systemctl daemon-reload
systemctl enable --now bootstrap-crowdsec-guard.service

CONFIG_YAML=/etc/crowdsec/config.yaml
ACQUIS_D=/etc/crowdsec/acquis.d
CADDY_ACQUIS_DROPIN="$ACQUIS_D/caddy-central.yaml"
MARKER='# Managed by bootstrap/init.d/54-crowdsec. Do not edit by hand'

# Vendored packagecloud registration; never pipe a remote script to a shell.
# shellcheck disable=SC1091
DISTRO="$({ . /etc/os-release; printf '%s' "${ID:-}"; })"
case "$DISTRO" in
  debian|ubuntu) ;;
  *) echo "ERROR: CrowdSec requires Debian or Ubuntu" >&2; exit 1 ;;
esac
KEYRING_DIR=/etc/apt/keyrings
KEYRING="$KEYRING_DIR/crowdsec_crowdsec-archive-keyring.gpg"
SOURCE_LIST=/etc/apt/sources.list.d/crowdsec_crowdsec.list
KEY_URL="https://packagecloud.io/crowdsec/crowdsec/gpgkey"
apt-get install -y ca-certificates curl gpg
install -d -m 0755 "$KEYRING_DIR" /etc/apt/sources.list.d
tmp_key="$(mktemp "$KEYRING_DIR/.crowdsec.XXXXXX")"
trap 'rm -f "$tmp_key" "$tmp_key.raw"' EXIT
curl -fsSL --retry 3 --proto '=https' "$KEY_URL" -o "$tmp_key.raw"
gpg --batch --dearmor < "$tmp_key.raw" > "$tmp_key"
if ! cmp -s "$tmp_key" "$KEYRING"; then
  install -m 0644 "$tmp_key" "$KEYRING"
fi
source_line="deb [signed-by=$KEYRING] https://packagecloud.io/crowdsec/crowdsec/any/ any main"
if [[ ! -f "$SOURCE_LIST" ]] || [[ "$(cat "$SOURCE_LIST")" != "$source_line" ]]; then
  printf '%s\n' "$source_line" > "$SOURCE_LIST"
  chmod 0644 "$SOURCE_LIST"
fi
apt-get update
apt-get install -y -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" \
  crowdsec crowdsec-firewall-bouncer-iptables python3-yaml

cs_was_active=0
systemctl is-active --quiet crowdsec && cs_was_active=1
cscli collections install crowdsecurity/sshd
cscli collections install crowdsecurity/caddy

# BEGIN managed acquisition
acquis_changed=0
# No shape-based deletion from acquis.yaml: unmarked documents do not prove
# bootstrap ownership. An operator must review any legacy duplicate sources.
if [[ -L "$CADDY_ACQUIS_DROPIN" ]] || { [[ -e "$CADDY_ACQUIS_DROPIN" ]] && ! grep -qF "$MARKER" "$CADDY_ACQUIS_DROPIN"; }; then
  echo "ERROR: refusing to replace operator-owned $CADDY_ACQUIS_DROPIN" >&2
  exit 1
fi
install -d -m 0755 "$ACQUIS_D"
candidate=$(mktemp "$ACQUIS_D/.caddy-central.XXXXXX")
trap 'rm -f "$tmp_key" "$tmp_key.raw" "$candidate"' EXIT
printf '%s\n' "$MARKER - rewritten each run." > "$candidate"
if [[ -f "$RESOLVED_CADDY_LOG" && -r "$RESOLVED_CADDY_LOG" ]]; then
  # Quote YAML scalars without introducing a YAML interpreter dependency.
  log_scalar=${RESOLVED_CADDY_LOG//\'/\'\'}
  printf "filenames:\n  - '%s'\nlabels:\n  type: caddy\n" "$log_scalar" >> "$candidate"
else
  echo "Request log absent; rerun step 54 after Caddy creates it."
fi
if [[ ! -f "$RESOLVED_CADDY_LOG" || ! -r "$RESOLVED_CADDY_LOG" ]]; then
  if [[ -f "$CADDY_ACQUIS_DROPIN" ]]; then
    rm -f "$CADDY_ACQUIS_DROPIN"
    acquis_changed=1
  fi
elif ! cmp -s "$candidate" "$CADDY_ACQUIS_DROPIN"; then
  install -m 0644 "$candidate" "$CADDY_ACQUIS_DROPIN"
  acquis_changed=1
fi
echo "Caddy acquisition changed: $acquis_changed"
# END managed acquisition

if ! getent group crowdsec >/dev/null 2>&1; then
  groupadd --system crowdsec
fi
usermod -aG crowdsec "$DEPLOY_USER"
# Preserve main's diagnostic group access; management still requires root.
for f in "$CONFIG_YAML" /etc/crowdsec/local_api_credentials.yaml \
         /etc/crowdsec/online_api_credentials.yaml; do
  if [[ -f "$f" ]]; then
    chown root:crowdsec "$f"
    chmod 0640 "$f"
  fi
done

# BEGIN LAPI safety gate
# One explicit IPv4 listener only; host clients also use this address.
if [[ -e "$CONFIG_YAML.local" || -L "$CONFIG_YAML.local" || -L "$CONFIG_YAML" ]]; then
  echo "ERROR: LAPI activation refused: local override or symlink requires operator review." >&2
  exit 1
fi
listeners=$(grep -E '^[[:space:]]*listen_uri:' "$CONFIG_YAML" || true)
if [[ "$(printf '%s\n' "$listeners" | wc -l)" -ne 1 ]] || \
    [[ ! "$listeners" =~ ^[[:space:]]*listen_uri:[[:space:]]*(127\.0\.0\.1|${gateway//./\\.}):8080[[:space:]]*(#.*)?$ ]]; then
  echo "ERROR: LAPI activation refused: expected one listener at 127.0.0.1:8080 or $gateway:8080." >&2
  echo "       Review legacy listeners manually; see docs/central-caddy.md#manual-lapi-redeployment-and-acceptance." >&2
  exit 1
fi
# END LAPI safety gate
if [[ "$listeners" == *127.0.0.1:8080* ]]; then
  sed -i -E "s|^([[:space:]]*listen_uri:).*|\1 $gateway:8080|" "$CONFIG_YAML"
fi
for client in /etc/crowdsec/local_api_credentials.yaml /etc/crowdsec/bouncers/crowdsec-firewall-bouncer.yaml; do
  if ! { [[ -f "$client" && ! -L "$client" && ! -L "$client.local" ]] \
    && { [[ ! -e "$client.local" ]] || { [[ "$client" == "$BOUNCER_CONFIG" ]] \
      && cmp -s "$STEP_DIR/firewall-bouncer.yaml.local" "$client.local"; }; }; }; then
    echo "ERROR: missing/overridden host client $client" >&2
    exit 1
  fi
  if grep -qE '^[[:space:]]*(url|api_url):[[:space:]]*http://127\.0\.0\.1:8080/?[[:space:]]*$' "$client"; then
    sed -i -E "s#^([[:space:]]*(url|api_url):)[[:space:]]*http://127\.0\.0\.1:8080/?[[:space:]]*\$#\1 http://$gateway:8080/#" "$client"
  fi
  grep -qE "^[[:space:]]*(url|api_url):[[:space:]]*http://${gateway//./\\.}:8080/?[[:space:]]*$" "$client" || {
    echo "ERROR: unsupported host client URL in $client" >&2; exit 1;
  }
done
crowdsec -t -c "$CONFIG_YAML"

# Preserve the gateway-only client URLs; the overlay contains no credentials.
configure_bouncer_ban_policy

systemctl enable --now crowdsec
# Collection installation may update parsers/scenarios even with unchanged
# acquisition. Restart after validation on every already-running installation.
if [[ "$cs_was_active" -eq 1 ]]; then
  systemctl restart crowdsec
fi
systemctl enable --now crowdsec-firewall-bouncer
systemctl restart crowdsec-firewall-bouncer
systemctl is-active --quiet crowdsec
systemctl is-active --quiet crowdsec-firewall-bouncer
verify_bouncer_ban_jumps
cscli version
echo "54-crowdsec complete. Acquisition/service health does not prove enforcement."
