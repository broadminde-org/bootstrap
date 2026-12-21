#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[[ -x /usr/bin/python3 && -x /usr/sbin/nft ]] || {
  printf '%s\n' 'ERROR: operator must provision /usr/bin/python3 and /usr/sbin/nft.' >&2
  exit 1
}

for directory in /etc/bootstrap-firewall-rule /etc/bootstrap-firewall-rule/docker-empty /var/lib/bootstrap-firewall-rule /var/cache/bootstrap-firewall-rule; do
  [[ ! -L "$directory" ]] || { printf '%s\n' 'ERROR: symlink installation directory.' >&2; exit 1; }
done
install -d -m 0700 -o root -g root /etc/bootstrap-firewall-rule /etc/bootstrap-firewall-rule/docker-empty /var/lib/bootstrap-firewall-rule
install -d -m 0755 -o root -g root /var/cache/bootstrap-firewall-rule

# A source-reviewed operator invocation installs only; never starts nft/backend
# services, writes operator caller identity, or grants sudo permissions.
install_managed() {
  local source="$1" destination="$2" mode="$3" stage
  [[ ! -L "$destination" ]] || { printf '%s\n' 'ERROR: symlink installation target.' >&2; exit 1; }
  if [[ -f "$destination" ]] && cmp -s "$source" "$destination"; then
    chown root:root "$destination"
    chmod "$mode" "$destination"
    return
  fi
  stage="$(mktemp "${destination}.stage.XXXXXXXX")"
  install -m "$mode" -o root -g root "$source" "$stage"
  mv -T "$stage" "$destination"
}
install_managed "$SCRIPT_DIR/firewall-rule" /usr/local/sbin/firewall-rule 0755
for unit in bootstrap-firewall-rule.service bootstrap-firewall-rule.timer bootstrap-firewall-check@.service bootstrap-firewall-status.socket bootstrap-firewall-status.service; do
  install_managed "$SCRIPT_DIR/$unit" "/etc/systemd/system/$unit" 0644
done
printf '%s\n' 'Installed source only. Initialize registry using documented operator procedure.'
printf '%s\n' 'No units enabled, no daemon reload, no firewall mutation, no backend startup.'
