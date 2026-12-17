#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/conf.sh"
load_conf

# 52-ufw — Install ufw, disable LLMNR, and stage + enable firewall rules.
#
# What this script does:
#
#   1. Installs ufw from apt.
#
#   2. Disables LLMNR (UDP 5355) via a systemd-resolved drop-in so the
#      resolver stops advertising on the local network — even before ufw
#      blocks port 5355 at the kernel level.
#
#   3. Stages firewall rules:
#        - default deny incoming / default allow outgoing
#        - SSH allowed from ufw.mgmt_ssh_cidr in the selected bootstrap conf
#          (required; 0.0.0.0/0 explicitly delegates restriction upstream)
#        - Port 5355 TCP/UDP blocked (belt-and-suspenders LLMNR block)
#
#   4. Enables ufw non-interactively after staging the SSH allow rule.
#
# IMPORTANT: Do NOT add rules for ports 80, 443, or 3478/udp here.
# Docker CE (with "iptables": true in daemon.json) inserts DNAT rules into
# the kernel's nat PREROUTING chain, which fires BEFORE ufw's INPUT chain.
# Any ufw rules for Docker-published ports are silently bypassed and create
# false confidence. Access control for those ports must be enforced at the
# application layer (Caddy for 80/443, NetBird for 3478).
#
# Run as root (sudo ./init.sh 52-ufw).

# BEGIN management SSH config
MGMT_SSH_CIDR="$(get_ufw_conf mgmt_ssh_cidr "")"
if [[ -z "$MGMT_SSH_CIDR" ]]; then
  echo "ERROR: ufw.mgmt_ssh_cidr is not set in the selected bootstrap config." >&2
  echo "       Set an explicit SSH source CIDR; use 0.0.0.0/0 only with trusted upstream access control." >&2
  exit 1
fi
# Normalize the network so staged-rule verification matches UFW's representation.
if ! MGMT_SSH_CIDR=$(python3 -c 'import ipaddress,sys; n=ipaddress.ip_network(sys.argv[1], strict=False); print(n.network_address if n.num_addresses == 1 else n)' "$MGMT_SSH_CIDR"); then
  echo "ERROR: ufw.mgmt_ssh_cidr must be one valid IPv4 or IPv6 network." >&2
  exit 1
fi
# END management SSH config

echo "=== 52-ufw: installing ufw ==="
apt-get install -y ufw

RESOLVED_DROP_IN_DIR=/etc/systemd/resolved.conf.d
RESOLVED_DROP_IN="${RESOLVED_DROP_IN_DIR}/no-llmnr.conf"

echo "=== 52-ufw: disabling LLMNR via systemd-resolved drop-in ==="

# ---------------------------------------------------------------------------
# Step 2: Disable LLMNR via systemd-resolved drop-in (idempotent write).
# ---------------------------------------------------------------------------

mkdir -p "$RESOLVED_DROP_IN_DIR"

RESOLVED_NEW='# Managed by bootstrap/init.d/52-ufw. Do not edit by hand.
[Resolve]
LLMNR=no
MulticastDNS=no'

if [[ -f "$RESOLVED_DROP_IN" ]] && [[ "$(cat "$RESOLVED_DROP_IN")" == "$RESOLVED_NEW" ]]; then
  echo "ok: ${RESOLVED_DROP_IN} (unchanged)"
else
  printf '%s\n' "$RESOLVED_NEW" > "$RESOLVED_DROP_IN"
  echo "Written ${RESOLVED_DROP_IN}"
fi
if systemctl cat systemd-resolved &>/dev/null; then
  systemctl reload systemd-resolved
  echo "systemd-resolved reloaded"
else
  echo "systemd-resolved not present — drop-in written for future use, skipping reload"
fi

# ---------------------------------------------------------------------------
# Step 3: Stage ufw rules.
# ufw rule commands are idempotent — adding an already-present rule
# prints "Skipping adding existing rule" and exits 0.
# ---------------------------------------------------------------------------

echo ""
echo "=== 52-ufw: staging firewall rules ==="

# UFW only generates IPv6 rules when IPV6=yes; do this before staging SSH.
if ! grep -q '^IPV6=yes$' /etc/default/ufw; then
  sed -i -E 's/^IPV6=.*/IPV6=yes/' /etc/default/ufw
  grep -q '^IPV6=yes$' /etc/default/ufw || { echo 'ERROR: could not enable UFW IPv6 rules' >&2; exit 1; }
fi

ufw default deny incoming
ufw default allow outgoing
ufw allow from "$MGMT_SSH_CIDR" to any port 22 proto tcp comment 'SSH from management network'
ufw deny 5355/tcp comment 'Block LLMNR (systemd-resolved, host-only)'
ufw deny 5355/udp comment 'Block LLMNR (systemd-resolved, host-only)'

# IMPORTANT: Do NOT add rules for ports 80, 443, or 3478/udp here.
# Docker CE (with "iptables": true in daemon.json) inserts DNAT rules into
# the kernel's nat PREROUTING chain, which fires BEFORE ufw's INPUT chain.
# Any ufw rules for Docker-published ports are silently bypassed and create
# false confidence. Access control for those ports must be enforced at the
# application layer (Caddy for 80/443, NetBird for 3478).

# ---------------------------------------------------------------------------
# Step 4: Show staged rules.
# ---------------------------------------------------------------------------

echo ""
echo "=== Staged rules (NOT yet active) ==="
ufw show added

# ---------------------------------------------------------------------------
# Step 5: Enable ufw. The SSH allow command above must succeed first.
# ---------------------------------------------------------------------------

echo ""
if ufw status 2>/dev/null | grep -q 'Status: active'; then
  echo "ufw is already active."
elif ufw show added | grep -qF "from $MGMT_SSH_CIDR to any port 22 proto tcp" ||
    { [[ "$MGMT_SSH_CIDR" == 0.0.0.0/0 || "$MGMT_SSH_CIDR" == ::/0 ]] &&
      ufw show added | grep -Fxq "ufw allow 22/tcp comment 'SSH from management network'"; }; then
  echo "=== 52-ufw: SSH rule verified staged — enabling ufw ==="
  ufw --force enable
  ufw status verbose
else
  echo "ERROR: SSH allow rule for $MGMT_SSH_CIDR not found in 'ufw show added'." >&2
  echo "       Refusing to enable ufw — doing so would lock out SSH." >&2
  echo "       Staged rules were:" >&2
  ufw show added >&2
  exit 1
fi
