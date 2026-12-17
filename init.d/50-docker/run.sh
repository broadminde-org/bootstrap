#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/user.sh"
require_deploy_user

# 50-docker — Install Docker CE (engine + CLI + Compose plugin) and
# configure the daemon for dual-stack (IPv4 + IPv6) operation.
#
# Cleans up any containerd/run/docker.io remnants, adds Docker's
# upstream apt repo for the current distro (Debian or Ubuntu),
# writes /etc/docker/daemon.json with iptables/ip6tables enabled,
# userland-proxy enabled, and IPv6 enabled with a fixed-cidr-v6
# for container addressing. Writes /etc/sysctl.d/99-docker-ipv6.conf
# with the kernel settings Docker needs for IPv6 forwarding and
# dual-stack `[::]` listeners, and applies them via `sysctl --system`.
# Starts the daemon.
#
# Optionally honours DOCKER_REGISTRY (read from the bootstrap repo's
# own .env if present). HTTP registries are added to
# insecure-registries; HTTPS registries are TLS-verified and not added
# (otherwise Docker would silently disable verification).
#
# Customisation:
#   DOCKER_IPV6_FIXED_CIDR — IPv6 subnet for Docker's default
#     bridge. Must be a /64 or smaller. Default fd00:db8::/64
#     (RFC 4193 ULA, never globally-routable). Set in the bootstrap
#     repo's .env if your network requires a different UL prefix.
#
# Restart requirement:
#   Changes to daemon.json or the systemd override require a restart.
#   Restart automatically only when no containers are running; otherwise
#   fail with an explicit restart requirement rather than disrupting them.
#
# Run as root (sudo ./init.sh 50-docker).

# Optional registry / IPv6-subnet overrides. Read from the repo-root
# .env (parsed, never sourced — same convention as 10-create-deploy-user
# and 52-ufw); environment variables take precedence over the file.
REGISTRY="${DOCKER_REGISTRY:-$(env_file_value DOCKER_REGISTRY || true)}"
DOCKER_IPV6_FIXED_CIDR="${DOCKER_IPV6_FIXED_CIDR:-$(env_file_value DOCKER_IPV6_FIXED_CIDR || true)}"

# Only mark a registry as insecure when its scheme is plain HTTP. An
# HTTPS registry must NOT appear under "insecure-registries" — doing
# so would silently disable TLS verification, defeating the security
# guarantee.
INSECURE_REGISTRIES=()
if [[ -n "$REGISTRY" && "${REGISTRY}" == http://* ]]; then
  INSECURE_REGISTRIES+=("${REGISTRY}")
fi

if [[ -n "$REGISTRY" ]]; then
  echo "Configuring Docker with registry: ${REGISTRY}"
  if (( ${#INSECURE_REGISTRIES[@]} > 0 )); then
    echo "  (HTTP — will be marked insecure)"
  else
    echo "  (HTTPS — TLS-verified)"
  fi
else
  echo "Configuring Docker (no private registry — DOCKER_REGISTRY unset)"
fi

# ---------------------------------------------------------------------------
# DOCKER_IPV6_FIXED_CIDR — IPv6 subnet Docker's default bridge uses to
# assign v6 addresses to containers. Does NOT affect which IPv6
# addresses the host publishes on — those come from the host's own
# interfaces. Must be a valid IPv6 CIDR with prefix length 0..128.
# Soft regex check only; Docker itself rejects malformed CIDRs on
# daemon startup (visible in `journalctl -u docker`).
# ---------------------------------------------------------------------------

DOCKER_IPV6_FIXED_CIDR="${DOCKER_IPV6_FIXED_CIDR:-fd00:db8::/64}"
if [[ ! "$DOCKER_IPV6_FIXED_CIDR" =~ ^[0-9a-fA-F:]+/([0-9]|[1-9][0-9]|1[0-1][0-9]|12[0-8])$ ]]; then
  echo "ERROR: DOCKER_IPV6_FIXED_CIDR='$DOCKER_IPV6_FIXED_CIDR' is not a valid IPv6 CIDR (prefix must be 0..128)" >&2
  exit 1
fi
echo "Docker IPv6 subnet: ${DOCKER_IPV6_FIXED_CIDR} (override via DOCKER_IPV6_FIXED_CIDR)"

# Clean up any docker remnants / podman from older installs.
for pkg in docker.io docker-doc docker-compose podman-docker containerd runc; do apt-get remove -y "$pkg"; done

# Configure Docker apt repository.
# shellcheck disable=SC1091
DISTRO=$(. /etc/os-release && echo "${ID}")
case "$DISTRO" in
  ubuntu|debian) ;;
  *) DISTRO="ubuntu" ;;
esac
# shellcheck disable=SC1091
CODENAME=$(. /etc/os-release && echo "${VERSION_CODENAME}")

rm -f /etc/apt/sources.list.d/docker.list
install -m 0755 -d /etc/apt/keyrings
curl -fsSL "https://download.docker.com/linux/${DISTRO}/gpg" -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc

# Pin the Docker Release (CE deb) signing key fingerprint — the URL is
# effectively TOFU, so verify the fetched key before trusting the repo.
DOCKER_KEY_FP="9DC858229FC7DD38854AE2D88D81803C0EBFCD88"
actual_fp="$(gpg --show-keys --with-fingerprint /etc/apt/keyrings/docker.asc 2>/dev/null \
  | awk '/^ / { gsub(/ /, ""); print; exit }')"
if [[ "$actual_fp" != "$DOCKER_KEY_FP" ]]; then
  echo "ERROR: Docker GPG key fingerprint mismatch (got ${actual_fp:-none}, want $DOCKER_KEY_FP)" >&2
  exit 1
fi
echo "Docker GPG key fingerprint verified."

printf 'Types: deb\nURIs: https://download.docker.com/linux/%s\nSuites: %s\nComponents: stable\nSigned-By: /etc/apt/keyrings/docker.asc\n' \
  "$DISTRO" "$CODENAME" > /etc/apt/sources.list.d/docker.sources
apt-get update
apt-get install -y -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" \
  docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# Add the deploy user to the docker group so they can use Docker
# without sudo. The docker group is created by the docker-ce package
# above. We own group membership here rather than in 20-groups so that
# the docker group is only granted when Docker is actually installed.
usermod -aG docker "$DEPLOY_USER"
echo "Added $DEPLOY_USER to docker group"

# Write daemon.json by MERGING into the existing file: this step owns
# only the keys it sets, so app-added keys (e.g. extra "hosts" entries
# like isogen's TCP listener on :2375) survive re-runs. The list is
# built with jq to avoid hand-rolled JSON escaping bugs.
#
# Idempotent: builds the expected content in memory, compares against
# the on-disk file (key-order-normalized), and skips the write when
# they match. This avoids needlessly restarting Docker or tripping
# filesystem watches. Backs up the previous file on first change.
if (( ${#INSECURE_REGISTRIES[@]} > 0 )); then
  INSECURE_JSON=$(printf '%s\n' "${INSECURE_REGISTRIES[@]}" | jq -R . | jq -s .)
else
  INSECURE_JSON="[]"
fi

DAEMON_JSON="/etc/docker/daemon.json"

existing_json="{}"
if [[ -f "$DAEMON_JSON" ]]; then
  if jq -e . "$DAEMON_JSON" >/dev/null 2>&1; then
    existing_json="$(cat "$DAEMON_JSON")"
  else
    echo "WARNING: existing $DAEMON_JSON is not valid JSON — replacing it (backup: ${DAEMON_JSON}.bootstrap.bak)" >&2
  fi
fi

NEW_DAEMON_JSON="$(jq -n \
  --argjson base "$existing_json" \
  --arg cidr "$DOCKER_IPV6_FIXED_CIDR" \
  --argjson reg "$INSECURE_JSON" '
  $base
  | .iptables = true
  | .ip6tables = true
  | .["userland-proxy"] = true
  | .ipv6 = true
  | .["fixed-cidr-v6"] = $cidr
  | .hosts = (((.hosts // []) | map(select(. != "unix:///var/run/docker.sock"))) + ["unix:///var/run/docker.sock"])
  | .["insecure-registries"] = $reg
')"

# Validate the proposed config before replacing the version that Docker will
# load on reboot. A validation failure must leave the live file untouched.
tmp_daemon="$(mktemp /etc/docker/.daemon.json.XXXXXX)"
trap 'rm -f "$tmp_daemon"' EXIT
printf '%s\n' "$NEW_DAEMON_JSON" > "$tmp_daemon"
dockerd --validate --config-file "$tmp_daemon"

if [[ -f "$DAEMON_JSON" ]] && [[ "$(jq -S . "$DAEMON_JSON" 2>/dev/null)" == "$(jq -S . <<<"$NEW_DAEMON_JSON")" ]]; then
  echo "daemon.json already up to date — skipping."
else
  [[ -f "$DAEMON_JSON" && ! -f "${DAEMON_JSON}.bootstrap.bak" ]] \
    && cp -a "$DAEMON_JSON" "${DAEMON_JSON}.bootstrap.bak"
  chmod 0644 "$tmp_daemon"
  mv -f "$tmp_daemon" "$DAEMON_JSON"
  echo "Wrote daemon.json"
fi
rm -f "$tmp_daemon"
trap - EXIT

# ---------------------------------------------------------------------------
# Systemd override: remove -H fd:// from ExecStart.
#
# systemd's docker.service ships with `ExecStart=/usr/bin/dockerd -H fd://`
# for socket activation. When `hosts` is present in daemon.json, this
# fd:// flag conflicts — Docker refuses to start. The override replaces
# the ExecStart line with a bare `/usr/bin/dockerd` so Docker reads its
# hosts exclusively from daemon.json. This is a prerequisite for any
# app step that adds TCP listeners to the hosts list (e.g. isogen's
# docker TCP listener on :2375).
# ---------------------------------------------------------------------------
OVERRIDE_DIR="/etc/systemd/system/docker.service.d"
OVERRIDE_FILE="${OVERRIDE_DIR}/override.conf"
if [[ -f "$OVERRIDE_FILE" ]] && grep -q 'ExecStart=/usr/bin/dockerd$' "$OVERRIDE_FILE" 2>/dev/null; then
  echo "systemd docker override already in place — skipping."
else
  mkdir -p "$OVERRIDE_DIR"
  cat > "$OVERRIDE_FILE" <<'DOCKER_OVERRIDE_EOF'
[Service]
ExecStart=
ExecStart=/usr/bin/dockerd
DOCKER_OVERRIDE_EOF
  systemctl daemon-reload
  echo "Created systemd docker override (removed -H fd:// conflict)"
fi

# ---------------------------------------------------------------------------
# IPv6 sysctl: required for Docker IPv6 port publishing end-to-end.
#
# `daemon.json` `ipv6: true` is the application-level switch, but
# without these two kernel settings it is silently no-op:
#
#   net.ipv6.bindv6only = 0
#     Lets a process binding to `[::]:PORT` accept both stacks.
#     Some hardened kernels ship this as 1, which would block the
#     `[::]:80` / `[::]:443` Docker publishes.
#
#   net.ipv6.conf.all.forwarding = 1
#     Required so the Docker bridge can route IPv6 traffic between
#     container <-> host <-> WAN. Without it, v6-published ports
#     accept the SYN but the SYN-ACK cannot return.
#
# Both are written to a sysctl.d drop-in (survives reboots) and
# applied now via `sysctl --system`. Re-running this step is safe —
# `sysctl --system` is a no-op when runtime values already match.
# ---------------------------------------------------------------------------

SYSCTL_FILE=/etc/sysctl.d/99-docker-ipv6.conf
install -m 0755 -d /etc/sysctl.d

SYSCTL_NEW='# Managed by bootstrap/init.d/50-docker.
# Required for Docker IPv6 port publishing; do not edit by hand.
net.ipv6.bindv6only = 0
net.ipv6.conf.all.forwarding = 1'

sysctl_changed=0
if [[ -f "$SYSCTL_FILE" ]] && [[ "$(cat "$SYSCTL_FILE")" == "$SYSCTL_NEW" ]]; then
  echo "ok: $SYSCTL_FILE (unchanged)"
else
  printf '%s\n' "$SYSCTL_NEW" > "$SYSCTL_FILE"
  sysctl_changed=1
fi

if [[ -e /proc/sys/net/ipv6 ]]; then
  if (( sysctl_changed )); then
    sysctl --system >/dev/null
  fi
  echo "IPv6 sysctls: bindv6only=$(sysctl -n net.ipv6.bindv6only), all.forwarding=$(sysctl -n net.ipv6.conf.all.forwarding)"
else
  echo "WARNING: /proc/sys/net/ipv6 not present — kernel has no IPv6 support; IPv6 publishes will not work." >&2
fi

systemctl enable --now docker

# A previous run may have written the files while Docker was already active.
# Compare their mtimes with the active daemon's start time, even when this run
# made no changes, so a rerun can detect and apply that pending configuration.
started="$(systemctl show -P ExecMainStartTimestamp docker)"
if [[ -z "$started" ]]; then
  echo 'ERROR: Docker has no active daemon start time; configuration is unverified.' >&2
  exit 1
fi
started_ns="$(date -d "$started" +%s%N)"
if (( $(date -d "$(stat -c %y "$DAEMON_JSON")" +%s%N) > started_ns \
   || $(date -d "$(stat -c %y "$OVERRIDE_FILE")" +%s%N) > started_ns )); then
  if [[ -n "$(docker ps -q)" ]]; then
    echo 'ERROR: Docker config is newer than the running daemon; live containers prevent an automatic restart.' >&2
    echo '       Arrange a maintenance window, restart Docker, then rerun step 50.' >&2
    exit 1
  fi
  echo 'Docker config changed since daemon startup; restarting (no containers running).'
  systemctl restart docker
fi
docker info --format '{{.ServerVersion}}' >/dev/null
echo "Docker configured and running with current daemon settings"

# BEGIN edge network ownership
# Preserve existing networks; Docker rejects overlapping pools during allocation.
EDGE_IPV6_SUBNET=fd42:1724:0:1::/64
EDGE_IPV6_GATEWAY=fd42:1724:0:1::1
if ! docker network inspect edge >/dev/null 2>&1; then
  candidates=({16..31})
  edge_created=0
  while ((${#candidates[@]})); do
    index=$((RANDOM % ${#candidates[@]}))
    octet=${candidates[$index]}
    unset 'candidates[index]'
    candidates=("${candidates[@]}")
    if network_result=$(docker network create edge --driver bridge --ipv6 --subnet "172.${octet}.0.0/16" --gateway "172.${octet}.0.1" --subnet "$EDGE_IPV6_SUBNET" --gateway "$EDGE_IPV6_GATEWAY" 2>&1); then
      echo "Created docker network: edge (172.${octet}.0.0/16, gateway 172.${octet}.0.1)"
      edge_created=1
      break
    elif [[ "$network_result" == *"Pool overlaps"* ]]; then
      echo "Subnet 172.${octet}.0.0/16 overlaps; trying another"
    else
      echo "$network_result" >&2
      exit 1
    fi
  done
  if (( ! edge_created )); then
    echo "ERROR: no available /16 subnet within 172.16.0.0/12" >&2
    exit 1
  fi
fi
edge_json=$(docker network inspect edge)
jq -e --arg v6 "$EDGE_IPV6_SUBNET" --arg gw "$EDGE_IPV6_GATEWAY" '
  .[0].EnableIPv6 == true and
  ([.[0].IPAM.Config[] | select(.Subnet == $v6 and .Gateway == $gw)] | length == 1)
' <<< "$edge_json" >/dev/null || {
  echo 'ERROR: existing edge does not match the main dual-stack IPv6 configuration.' >&2
  echo '       Schedule downtime for all attached applications and migrate manually; never replace an attached network.' >&2
  exit 1
}
jq -e '.[0] | .Driver == "bridge" and .Scope == "local" and .Internal == false' <<< "$edge_json" >/dev/null || {
  echo 'ERROR: edge must be a local, non-internal bridge network' >&2; exit 1;
}
edge_subnet=$(jq -er '[.[0].IPAM.Config[] | .Subnet | select(contains(":") | not)] | if length == 1 then .[0] else error("expected one edge IPv4 subnet") end' <<< "$edge_json")
edge_gateway=$(jq -er '[.[0].IPAM.Config[] | .Gateway | select(type == "string" and (contains(":") | not))] | if length == 1 then .[0] else error("expected one edge IPv4 gateway") end' <<< "$edge_json")
python3 -c 'import ipaddress,sys; n=ipaddress.IPv4Network(sys.argv[1]); g=ipaddress.IPv4Address(sys.argv[2]); assert n.is_private and not n.is_loopback and not n.is_link_local; assert n.num_addresses >= 4 and g in n and g not in (n.network_address,n.broadcast_address,n[2])' "$edge_subnet" "$edge_gateway"
edge_bridge=$(jq -er '.[0] | .Options["com.docker.network.bridge.name"] // ("br-" + (.Id[0:12]))' <<< "$edge_json")
[[ "$edge_bridge" =~ ^[a-zA-Z0-9_.-]{1,15}$ ]] || { echo 'ERROR: invalid edge bridge' >&2; exit 1; }
echo "Validated edge network: $edge_subnet (gateway $edge_gateway)"
# END edge network ownership

# ---------------------------------------------------------------------------
# Post-condition: verify daemon.json parses and contains the expected
# IPv6 fields. jq exits non-zero on malformed JSON — surface that
# loudly so a broken config does not silently disable v6 publishes.
# ---------------------------------------------------------------------------

if ! jq -e '.ipv6 == true and (.["fixed-cidr-v6"] | type == "string")' /etc/docker/daemon.json >/dev/null; then
  echo "ERROR: /etc/docker/daemon.json missing ipv6/fixed-cidr-v6 after write" >&2
  exit 1
fi
