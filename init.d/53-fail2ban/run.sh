#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/conf.sh"
load_conf

fail() { echo "ERROR: $*" >&2; exit 1; }

# Keep the existing ufw ban policy; provisioning must not enable/change ufw.
command -v ufw >/dev/null || fail "banaction=ufw requires installed ufw"
ufw_status="$(LC_ALL=C ufw status)" || fail "cannot inspect ufw status"
grep -qx 'Status: active' <<< "$ufw_status" || fail "banaction=ufw requires active ufw; operator must qualify step 52"

ssh_log=""
for path in /var/log/auth.log /var/log/secure; do
  if [[ -f "$path" && -r "$path" ]]; then ssh_log="$path"; break; fi
done
ssh_backend=polling
if [[ -z "$ssh_log" ]]; then
  ssh_backend=systemd
  command -v journalctl >/dev/null || fail "no readable SSH file log or journalctl"
  # Ubuntu's python3-systemd supplies the selected backend's journal bindings.
  # Check after installation, using distro Python rather than a user toolchain.
  apt-get install -y python3-systemd fail2ban
  [[ -x /usr/bin/python3 ]] || fail "journal backend requires distro /usr/bin/python3"
  /usr/bin/python3 -c 'from systemd import journal; journal.Reader()' || fail "systemd.journal unavailable in distro Python"
  journalctl --no-pager -n 1 >/dev/null || fail "system journal is not readable"
else
  apt-get install -y fail2ban
fi

config_dir=/etc/fail2ban
caddy_enabled=false
CADDY_LOG=""
# Capability and log gating control provisioning only; they must never remove
# runtime protection already configured. Detect an existing managed jail.local
# with the caddy jails enabled so that state can be preserved below.
existing_caddy_enabled=false
existing_caddy_logpath=""
if [[ -r "$config_dir/jail.local" ]]; then
  while IFS=$'\t' read -r key value; do
    case "$key" in
      enabled) existing_caddy_enabled="$value" ;;
      logpath) existing_caddy_logpath="$value" ;;
    esac
  done < <(awk '
    /^\[/ { insection = ($0 ~ /^\[caddy-auth\]/) ; next }
    insection && /^[[:space:]]*enabled[[:space:]]*=[[:space:]]*true[[:space:]]*$/ { print "enabled\ttrue" }
    insection && /^[[:space:]]*logpath[[:space:]]*=/ {
      line = $0
      sub(/^[[:space:]]*logpath[[:space:]]*=[[:space:]]*/, "", line)
      sub(/[[:space:]]+$/, "", line)
      print "logpath\t" line
    }
  ' "$config_dir/jail.local")
fi
if cap_enabled caddy; then
  # Do not resolve deploy-user/log context when Caddy is disabled.
  # shellcheck disable=SC1091
  . "$(dirname "$0")/../lib/caddy-log.sh"
  resolve_caddy_log CADDY_LOG
  if [[ -f "$CADDY_LOG" && -r "$CADDY_LOG" && -s "$CADDY_LOG" ]]; then
    [[ "$CADDY_LOG" == /* && "$CADDY_LOG" != *$'\n'* && "$CADDY_LOG" != *$'\r'* && "$CADDY_LOG" != *'%'* ]] || fail "unsafe Caddy logpath for jail configuration"
    [[ -x /usr/bin/python3 ]] || fail "Caddy JSON verification requires distro /usr/bin/python3"
    if /usr/bin/python3 -c 'import json,sys
with open(sys.argv[1]) as f:
    line = next((line for line in f if line.strip()), "")
obj = json.loads(line)
sys.exit(0 if isinstance(obj, dict) and isinstance(obj.get("request"), dict) and "ts" in obj else 1)' "$CADDY_LOG"; then
      caddy_enabled=true
    else
      echo "Caddy jails disabled: existing log is not Caddy JSON" >&2
    fi
  else
    echo "Caddy jails disabled: no readable nonempty existing log" >&2
  fi
fi
# Preserve previously configured protection when this run could not qualify
# the jails (capability disabled, or log missing/empty/unverifiable after
# rotation). Only a fresh install with no prior protection defaults to
# disabled.
if [[ "$caddy_enabled" != true && "$existing_caddy_enabled" == true && -n "$existing_caddy_logpath" ]]; then
  [[ "$existing_caddy_logpath" == /* && "$existing_caddy_logpath" != *$'\n'* \
    && "$existing_caddy_logpath" != *$'\r'* && "$existing_caddy_logpath" != *'%'* ]] \
    || fail "unsafe preserved Caddy logpath for jail configuration"
  caddy_enabled=true
  CADDY_LOG="$existing_caddy_logpath"
  echo "Caddy jails preserved from existing configuration ($CADDY_LOG)" >&2
fi

pending="$config_dir/.bootstrap-activation-pending"
# A copied symlink would let candidate rendering write through to live files.
for path in "$config_dir" "$config_dir/jail.local" "$config_dir/filter.d" \
  "$config_dir/filter.d/caddy-auth.conf" "$config_dir/filter.d/netbird-installer.conf" "$pending"; do
  [[ ! -L "$path" ]] || fail "refusing symlink managed destination: $path"
done
candidate="$(mktemp -d "$config_dir/.bootstrap-candidate.XXXXXX")"
trap 'rm -rf "$candidate"' EXIT
# Include package defaults and operator overrides in candidate validation.
for path in "$config_dir"/*; do
  [[ -e "$path" ]] || continue
  cp -a "$path" "$candidate/"
done
mkdir -p "$candidate/filter.d"
cat > "$candidate/jail.local" <<EOF
# Managed by bootstrap/init.d/53-fail2ban. Do not edit by hand.
[DEFAULT]
bantime = 1h
findtime = 10m
maxretry = 5
banaction = ufw

[sshd]
enabled = true
port = 22
backend = $ssh_backend
EOF
if [[ -n "$ssh_log" ]]; then printf 'logpath = %s\n' "$ssh_log" >> "$candidate/jail.local"; fi
caddy_log_setting=""
if [[ "$caddy_enabled" == true ]]; then caddy_log_setting="logpath = $CADDY_LOG"; fi
cat >> "$candidate/jail.local" <<EOF

[caddy-auth]
enabled = $caddy_enabled
port = 443
backend = polling
filter = caddy-auth
$caddy_log_setting
maxretry = 10
findtime = 5m

[netbird-installer]
enabled = $caddy_enabled
port = 443
backend = polling
filter = netbird-installer
$caddy_log_setting
maxretry = 20
findtime = 1m
EOF
cat > "$candidate/filter.d/caddy-auth.conf" <<'EOF'
# Managed by bootstrap/init.d/53-fail2ban. Do not edit by hand.
# Preserve the existing client_ip policy; trusted proxy qualification is operator-owned.
[Definition]
failregex = .*"client_ip":"<HOST>".*"uri":"/api/[^"]*".*"status":\s*(401|403)
EOF
cat > "$candidate/filter.d/netbird-installer.conf" <<'EOF'
# Managed by bootstrap/init.d/53-fail2ban. Do not edit by hand.
[Definition]
failregex = .*"client_ip":"<HOST>".*"uri":"/install/[^"]*"
EOF
[[ -r "$candidate/action.d/ufw.conf" ]] || fail "packaged ufw action missing"
[[ -r "$candidate/filter.d/sshd.conf" ]] || fail "packaged sshd filter missing"
fail2ban-client -c "$candidate" -t || fail "candidate configuration invalid; managed files unchanged"
dump="$(fail2ban-client -c "$candidate" -d)" || fail "cannot inspect effective candidate"
grep -Eq "\['add', 'sshd'," <<< "$dump" || fail "required sshd jail disabled in effective configuration"

changed=0
for file in jail.local filter.d/caddy-auth.conf filter.d/netbird-installer.conf; do
  if ! cmp -s "$candidate/$file" "$config_dir/$file"; then changed=1; fi
done
if [[ "$changed" == 1 ]]; then
  # Mark before writing: failed install/start/reload/assertion must retry on rerun.
  touch "$pending"
  for file in jail.local filter.d/caddy-auth.conf filter.d/netbird-installer.conf; do
    if ! cmp -s "$candidate/$file" "$config_dir/$file"; then
      install -m 0644 "$candidate/$file" "$config_dir/$file"
    fi
  done
fi
was_active=0
systemctl is-active --quiet fail2ban && was_active=1
needs_reload=0
if [[ -e "$pending" ]]; then needs_reload=1; fi
touch "$pending"
systemctl enable --now fail2ban
if [[ "$was_active" == 1 ]]; then
  # Reload also covers filter-only changes and a previous failed activation.
  if [[ "$needs_reload" == 1 ]]; then fail2ban-client reload; fi
fi
systemctl is-active --quiet fail2ban || fail "fail2ban not active"
fail2ban-client status sshd || fail "required sshd jail not running"
if [[ "$caddy_enabled" == true ]]; then
  fail2ban-client status caddy-auth || fail "caddy-auth jail not running"
  fail2ban-client status netbird-installer || fail "netbird-installer jail not running"
fi
rm -f "$pending"
echo "53-fail2ban complete (operator must qualify actual log matching and ufw bans)."
