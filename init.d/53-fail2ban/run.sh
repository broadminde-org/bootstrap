#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"

# Empty replacement route inventory: journal SSH only, no generic HTTP bans.
JAIL_LOCAL=/etc/fail2ban/jail.local
FILTER_DIR=/etc/fail2ban/filter.d
MARKER='# Managed by bootstrap/init.d/53-fail2ban. Do not edit by hand.'

if ! command -v ufw >/dev/null 2>&1 || ! ufw status | grep -q '^Status: active'; then
  echo 'ERROR: fail2ban requires active UFW; run 52-ufw first.' >&2
  exit 1
fi
apt-get install -y fail2ban python3-systemd
f2b_was_active=0
systemctl is-active --quiet fail2ban && f2b_was_active=1
changed=0

# BEGIN managed reconciliation
if [[ -L "$JAIL_LOCAL" ]] || { [[ -e "$JAIL_LOCAL" ]] && ! grep -qxF "$MARKER" "$JAIL_LOCAL"; }; then
  echo "ERROR: refusing to replace operator-owned $JAIL_LOCAL" >&2
  exit 1
fi
candidate=$(mktemp "${JAIL_LOCAL}.bootstrap.XXXXXX")
trap 'rm -f "$candidate"' EXIT
cat > "$candidate" <<JAIL_EOF
$MARKER
[DEFAULT]
bantime  = 1h
findtime = 10m
maxretry = 5
banaction = ufw

[sshd]
enabled  = true
port     = 22
backend  = systemd
maxretry = 5
JAIL_EOF
if ! cmp -s "$candidate" "$JAIL_LOCAL"; then
  install -m 0644 "$candidate" "$JAIL_LOCAL"
  changed=1
fi
for name in caddy-auth netbird-installer; do
  filter="$FILTER_DIR/$name.conf"
  if [[ -f "$filter" && ! -L "$filter" ]] && grep -qxF "$MARKER" "$filter"; then
    rm -f "$filter"
    changed=1
  elif [[ -e "$filter" || -L "$filter" ]]; then
    echo "Preserving operator-owned $filter"
  fi
done
# Validate operator drop-ins too, leaving the running daemon untouched on failure.
fail2ban-client -t
# END managed reconciliation

if [[ "$changed" -eq 1 ]]; then
  echo "Managed SSH configuration updated."
fi
systemctl enable --now fail2ban
# Retry activation even when a previous failed validation left disk unchanged.
if [[ "$f2b_was_active" -eq 1 ]]; then
  fail2ban-client reload
fi
systemctl is-active --quiet fail2ban
for ((attempt=0; attempt<10; attempt++)); do
  if fail2ban-client ping >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
fail2ban-client ping >/dev/null
fail2ban-client status sshd
echo "SSH protection only: UFW bans do not prove Docker ingress protection."
echo "53-fail2ban complete."
