#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/ban-policy.sh"
STEP_DIR="$(dirname "$0")"
FORWARD_POLICY=/etc/fail2ban/jail.d/bootstrap-forward-bans.local
PREVIOUS_POLICY_SHA256=4731e22fe5be63f03e00cd4b7881cb3d346f39630ad91da1f7c64655b7258bf3

restart_http_ban_jails() {
  # Ordinary reload discards newly added actions; restart only these jails.
  fail2ban-client reload --restart --if-exists caddy-auth
  fail2ban-client reload --restart --if-exists netbird-installer
}

verify_http_docker_actions() {
  local jail actions
  for jail in caddy-auth netbird-installer; do
    actions=$(fail2ban-client get "$jail" actions) || return 1
    actions=$(tr ',[:space:]' '\n' <<<"$actions")
    if ! grep -Fxq ufw <<<"$actions" || ! grep -Fxq docker <<<"$actions" \
      || grep -Fxq forward <<<"$actions"; then
      printf 'ERROR: %s must expose ufw and docker, without the obsolete forward action.\n' "$jail" >&2
      return 1
    fi
  done
}

# Operator-only targeted application; normal provisioning remains SSH-only.
if [[ "${1:-}" == --ban-policy-only && $# == 1 ]]; then
  systemctl is-active --quiet fail2ban || { echo 'ERROR: fail2ban must already be active.' >&2; exit 1; }
  ufw status | grep 'Status: active' >/dev/null || { echo 'ERROR: active UFW is required.' >&2; exit 1; }
  require_docker_ban_chains
  fail2ban-client status caddy-auth >/dev/null
  fail2ban-client status netbird-installer >/dev/null
  install_ban_policy "$STEP_DIR/forward-bans.local" "$FORWARD_POLICY" "$PREVIOUS_POLICY_SHA256"
  fail2ban-client -t >/dev/null
  if [[ "$BAN_POLICY_CHANGED" == true ]] || ! verify_http_docker_actions >/dev/null 2>&1; then
    restart_http_ban_jails
  fi
  verify_http_docker_actions
  echo 'HTTP jails expose ufw and the scoped docker action; verify IPv4/IPv6 HTTPS bans externally.'
  exit 0
fi
[[ $# == 0 ]] || { echo 'Usage: run.sh [--ban-policy-only]' >&2; exit 1; }

# Retired generic NetBird HTTP policies are not recreated on the central stack.
JAIL_LOCAL=/etc/fail2ban/jail.local
FILTER_DIR=/etc/fail2ban/filter.d
MARKER='# Managed by bootstrap/init.d/53-fail2ban. Do not edit by hand.'
if ! command -v ufw >/dev/null 2>&1 || ! ufw status | grep '^Status: active' >/dev/null; then
  echo 'ERROR: fail2ban requires active UFW; run 52-ufw first.' >&2
  exit 1
fi
apt-get install -y fail2ban python3-systemd
f2b_was_active=0
systemctl is-active --quiet fail2ban && f2b_was_active=1
changed=0

# BEGIN managed reconciliation
if [[ -L "$(dirname "$JAIL_LOCAL")" || -L "$JAIL_LOCAL" || -L "$FILTER_DIR" ]] || { [[ -e "$JAIL_LOCAL" ]] && ! grep -qxF "$MARKER" "$JAIL_LOCAL"; }; then
  echo "ERROR: refusing to replace operator-owned or redirected $JAIL_LOCAL" >&2
  exit 1
fi
candidate=$(mktemp "${JAIL_LOCAL}.bootstrap.XXXXXX")
validation_dir=$(mktemp -d "${JAIL_LOCAL}.candidate.XXXXXX")
trap 'rm -f "$candidate"; rm -rf "$validation_dir"' EXIT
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
# Validate the proposed complete configuration before touching managed files.
for entry in "$(dirname "$JAIL_LOCAL")"/*; do
  [[ -e "$entry" && "$entry" != "$candidate" && "$entry" != "$validation_dir" ]] || continue
  cp -a "$entry" "$validation_dir/"
done
cp "$candidate" "$validation_dir/jail.local"
for name in caddy-auth netbird-installer; do
  filter="$validation_dir/filter.d/$name.conf"
  if [[ -f "$filter" && ! -L "$filter" ]] && grep -qxF "$MARKER" "$filter"; then rm -f "$filter"; fi
done
fail2ban-client -c "$validation_dir" -t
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
fail2ban-client -t
# END managed reconciliation

if [[ "$changed" -eq 1 ]]; then echo "Managed SSH configuration updated."; fi
systemctl enable --now fail2ban
# Retry even when a previous failed activation left disk content unchanged.
if [[ "$f2b_was_active" -eq 1 ]]; then fail2ban-client reload; fi
systemctl is-active --quiet fail2ban
for ((attempt=0; attempt<10; attempt++)); do
  if fail2ban-client ping >/dev/null 2>&1; then break; fi
  sleep 1
done
fail2ban-client ping >/dev/null
fail2ban-client status sshd
echo "SSH protection only: UFW bans do not prove Docker ingress protection."
echo "53-fail2ban complete."
