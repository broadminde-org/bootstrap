#!/usr/bin/env bash
# Offline production-script fixture. No root, real /etc, services or network.
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/fail2ban-test.XXXXXX")"
trap 'rm -rf "$scratch"' EXIT
mkdir -p "$scratch/source/init.d/53-fail2ban" "$scratch/source/init.d/lib" "$scratch/bin"
if [[ "${1:-}" == --baseline ]]; then
  git -C "$repo" show HEAD:init.d/53-fail2ban/run.sh > "$scratch/original"
else
  cp "$repo/init.d/53-fail2ban/run.sh" "$scratch/original"
fi
# Only redirect absolute destinations/log sources in the copied fixture.
sed -e "s|/etc/fail2ban|$scratch/etc/fail2ban|g" \
    -e "s|/var/log/auth.log|$scratch/auth.log|g" \
    -e "s|/var/log/secure|$scratch/secure|g" \
    -e "s|/usr/bin/python3|$scratch/bin/python3|g" \
    "$scratch/original" > "$scratch/source/init.d/53-fail2ban/run.sh"
cat > "$scratch/source/init.d/lib/common.sh" <<'EOF'
set -euo pipefail
EOF
cat > "$scratch/source/init.d/lib/conf.sh" <<'EOF'
load_conf() { return 0; }
cap_enabled() { [[ "$CADDY" == true ]]; }
EOF
cat > "$scratch/source/init.d/lib/caddy-log.sh" <<'EOF'
resolve_caddy_log() { printf -v "$1" '%s' "$ROOT/caddy.log"; }
EOF
cat > "$scratch/bin/stub" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
name="${0##*/}"
printf '%s %s\n' "$name" "$*" >> "$ROOT/commands"
case "$name" in
  apt-get)
    [[ "$APT" == pass ]] || exit 1
    if [[ "$*" == 'install -y python3-systemd fail2ban' ]]; then
      touch "$ROOT/journal-binding-installed"
    fi ;;
  ufw) [[ "$UFW" != missing ]] || exit 127; printf 'Status: %s\n' "$UFW" ;;
  systemctl)
    case "$1" in
      is-active) [[ "$ACTIVE" == true ]] ;;
      enable) [[ "$ACTIVATE" == pass ]] ;;
      *) exit 90 ;;
    esac ;;
  journalctl) [[ "$JOURNAL" == pass ]] ;;
  python3)
    if [[ "$*" == *'from systemd'* ]]; then
      if [[ "$PYJOURNAL" == after-install ]]; then
        [[ -e "$ROOT/journal-binding-installed" ]]
      else
        [[ "$PYJOURNAL" == pass ]]
      fi
    else [[ "$JSON" == pass ]]; fi ;;
  fail2ban-client)
    case "$1" in
      -c)
        [[ "$2" == "$ROOT"/* ]] || exit 91
        [[ "$VALIDATE" == pass ]] || exit 1
        if [[ "$3" == -d && "$EFFECTIVE" == pass ]]; then
          printf "['add', 'sshd', 'polling']\n"
        fi ;;
      reload) [[ "$RELOAD" == pass ]] ;;
      status) [[ "$STATUS" == pass ]] ;;
      *) exit 92 ;;
    esac ;;
  *) exit 93 ;;
esac
EOF
chmod +x "$scratch/bin/stub"
for command in apt-get ufw systemctl journalctl python3 fail2ban-client; do
  ln -s stub "$scratch/bin/$command"
done
export ROOT="$scratch" PATH="$scratch/bin:$PATH"
export CADDY=false UFW=active ACTIVE=true ACTIVATE=pass JOURNAL=pass PYJOURNAL=pass
export JSON=pass VALIDATE=pass EFFECTIVE=pass RELOAD=pass STATUS=pass
export APT=pass
passed=0 failed=0
reset_case() {
  rm -rf "${scratch:?}/etc"
  mkdir -p "$scratch/etc/fail2ban/filter.d" "$scratch/etc/fail2ban/action.d"
  printf '[Definition]\n' > "$scratch/etc/fail2ban/filter.d/sshd.conf"
  printf '[Definition]\n' > "$scratch/etc/fail2ban/action.d/ufw.conf"
  : > "$scratch/auth.log"
  rm -f "$scratch/secure" "$scratch/caddy.log" "$scratch/journal-binding-installed"
  : > "$scratch/commands"
  CADDY=false UFW=active ACTIVE=true ACTIVATE=pass JOURNAL=pass PYJOURNAL=pass
  JSON=pass VALIDATE=pass EFFECTIVE=pass RELOAD=pass STATUS=pass
  APT=pass
}
run() {
  result=0
  bash "$scratch/source/init.d/53-fail2ban/run.sh" > "$scratch/output" 2>&1 || result=$?
}
check() {
  local label="$1"; shift
  if "$@"; then printf 'PASS %s\n' "$label"; passed=$((passed+1));
  else printf 'FAIL %s\n' "$label"; failed=$((failed+1)); fi
}
no_activation() { ! grep -q 'systemctl enable\|fail2ban-client reload' "$scratch/commands"; }
reset_case; UFW=inactive; run
check 'inactive ufw fails before activation' test "$result" -ne 0
check 'inactive ufw no activation' no_activation
check 'inactive ufw no package installation' bash -c '! grep -q "^apt-get " "$ROOT/commands"'
reset_case; UFW=missing; run
check 'unavailable ufw fails' test "$result" -ne 0
check 'unavailable ufw no activation' no_activation
reset_case; run
check 'file backend succeeds' test "$result" -eq 0
check 'file backend polling' grep -q 'backend = polling' "$scratch/etc/fail2ban/jail.local"
check 'file backend installs only fail2ban' grep -qx 'apt-get install -y fail2ban' "$scratch/commands"
check 'disabled Caddy stays disabled' grep -q 'enabled = false' "$scratch/etc/fail2ban/jail.local"
check 'candidate validated' grep -q 'fail2ban-client -c .* -t' "$scratch/commands"
check 'no pending after success' test ! -e "$scratch/etc/fail2ban/.bootstrap-activation-pending"
: > "$scratch/commands"; run
check 'unchanged rerun no reload' bash -c '! grep -q "fail2ban-client reload" "$ROOT/commands"'
printf '# drift\n' >> "$scratch/etc/fail2ban/filter.d/caddy-auth.conf"
: > "$scratch/commands"; run
check 'filter-only change reloads' grep -q 'fail2ban-client reload' "$scratch/commands"
reset_case; rm "$scratch/auth.log"; run
check 'journal-only succeeds' test "$result" -eq 0
check 'journal backend explicit' grep -q 'backend = systemd' "$scratch/etc/fail2ban/jail.local"
check 'journal has no ssh file logpath' bash -c '! grep -q "logpath.*auth.log" "$ROOT/etc/fail2ban/jail.local"'
reset_case; rm "$scratch/auth.log"; PYJOURNAL=after-install
check 'binding absent before package installation' test ! -e "$scratch/journal-binding-installed"
check 'journal import fails before package installation' bash -c '! "$ROOT/bin/python3" -c "from systemd import journal; journal.Reader()"'
run
check 'apt provides previously missing journal binding' test "$result" -eq 0
check 'journal package explicitly installed' grep -qx 'apt-get install -y python3-systemd fail2ban' "$scratch/commands"
check 'binding available after package installation' test -e "$scratch/journal-binding-installed"
reset_case; rm "$scratch/auth.log"; APT=fail; PYJOURNAL=after-install; run
check 'journal prerequisite installation failure propagates' test "$result" -ne 0
check 'failed prerequisite installation no activation' no_activation
check 'failed install does not test unavailable binding' bash -c '! grep -q "^python3 " "$ROOT/commands"'
check 'failed install leaves binding absent' test ! -e "$scratch/journal-binding-installed"
check 'failed install leaves managed jail absent' test ! -e "$scratch/etc/fail2ban/jail.local"
reset_case; rm "$scratch/auth.log"; PYJOURNAL=fail; run
check 'journal dependency failure stops activation' test "$result" -ne 0
check 'journal dependency no activation' no_activation
reset_case; rm "$scratch/auth.log"; JOURNAL=fail; run
check 'unreadable journal fails' test "$result" -ne 0
reset_case; mv "$scratch/auth.log" "$scratch/secure"; run
check 'secure file fallback' grep -q 'logpath = .*secure' "$scratch/etc/fail2ban/jail.local"
reset_case; CADDY=true; run
check 'missing Caddy log disables jails' grep -q 'enabled = false' "$scratch/etc/fail2ban/jail.local"
reset_case; CADDY=true; printf '{}\n' > "$scratch/caddy.log"; JSON=fail; run
check 'invalid JSON disables jails' grep -q 'enabled = false' "$scratch/etc/fail2ban/jail.local"
reset_case; CADDY=true; printf '{"ts":1,"request":{}}\n' > "$scratch/caddy.log"; run
check 'existing JSON enables Caddy' grep -q 'logpath = .*caddy.log' "$scratch/etc/fail2ban/jail.local"
check 'enabled Caddy asserted' grep -q 'fail2ban-client status caddy-auth' "$scratch/commands"
reset_case; printf 'original\n' > "$scratch/etc/fail2ban/jail.local"; VALIDATE=fail; run
check 'invalid candidate fails' test "$result" -ne 0
check 'invalid candidate preserves live file' grep -qx original "$scratch/etc/fail2ban/jail.local"
check 'invalid candidate no activation' no_activation
reset_case; EFFECTIVE=fail; run
check 'effective disabled sshd fails' test "$result" -ne 0
check 'effective disabled sshd no activation' no_activation
reset_case; STATUS=fail; run
check 'missing running sshd fails' test "$result" -ne 0
check 'missing sshd retains pending' test -e "$scratch/etc/fail2ban/.bootstrap-activation-pending"
STATUS=pass; : > "$scratch/commands"; run
check 'postcondition failure rerun reloads' grep -q 'fail2ban-client reload' "$scratch/commands"
reset_case; RELOAD=fail; run
check 'failed reload fails' test "$result" -ne 0
check 'failed reload retains pending' test -e "$scratch/etc/fail2ban/.bootstrap-activation-pending"
RELOAD=pass; : > "$scratch/commands"; run
check 'failed reload rerun reloads' grep -q 'fail2ban-client reload' "$scratch/commands"
check 'recovery clears pending' test ! -e "$scratch/etc/fail2ban/.bootstrap-activation-pending"
reset_case; ACTIVE=false; ACTIVATE=fail; run
check 'failed startup fails' test "$result" -ne 0
check 'failed startup retains pending' test -e "$scratch/etc/fail2ban/.bootstrap-activation-pending"
ACTIVE=true; ACTIVATE=pass; : > "$scratch/commands"; run
check 'startup recovery reloads' grep -q 'fail2ban-client reload' "$scratch/commands"
reset_case; rm "$scratch/etc/fail2ban/action.d/ufw.conf"; run
check 'missing ufw action fails' test "$result" -ne 0
check 'missing ufw action no activation' no_activation
reset_case; rm "$scratch/etc/fail2ban/filter.d/sshd.conf"; run
check 'missing sshd filter fails' test "$result" -ne 0
check 'missing sshd filter no activation' no_activation
reset_case; printf 'sentinel\n' > "$scratch/sentinel"
ln -s "$scratch/sentinel" "$scratch/etc/fail2ban/jail.local"; run
check 'symlink managed file fails' test "$result" -ne 0
check 'symlink target preserved' grep -qx sentinel "$scratch/sentinel"
check 'symlink no activation' no_activation
caddy_jails_enabled() {
  grep -q 'enabled = true' <<< "$(sed -n '/^\[caddy-auth\]/,/^\[/p' "$ROOT/etc/fail2ban/jail.local")" \
    && grep -q 'enabled = true' <<< "$(sed -n '/^\[netbird-installer\]/,$p' "$ROOT/etc/fail2ban/jail.local")"
}
caddy_jails_disabled() { ! caddy_jails_enabled; }
write_enabled_jail_local() {
  local enabled="${1:-true}"
  cat > "$scratch/etc/fail2ban/jail.local" <<EOF
# Managed by bootstrap/init.d/53-fail2ban. Do not edit by hand.
[DEFAULT]
bantime = 1h

[caddy-auth]
enabled = $enabled
logpath = $scratch/caddy.log

[netbird-installer]
enabled = $enabled
logpath = $scratch/caddy.log
EOF
}
reset_case; write_enabled_jail_local; run
check 'capability off succeeds with existing protection' test "$result" -eq 0
check 'capability off preserves enabled caddy jails' caddy_jails_enabled
check 'capability off preserves caddy logpath' grep -q 'logpath = .*caddy.log' "$scratch/etc/fail2ban/jail.local"
check 'capability off preserved jails asserted running' grep -q 'fail2ban-client status caddy-auth' "$scratch/commands"
reset_case; write_enabled_jail_local; CADDY=true; run
check 'missing log preserves enabled caddy jails' caddy_jails_enabled
check 'missing log preserves caddy logpath' grep -q 'logpath = .*caddy.log' "$scratch/etc/fail2ban/jail.local"
reset_case; write_enabled_jail_local; CADDY=true; : > "$scratch/caddy.log"; run
check 'empty log preserves enabled caddy jails' caddy_jails_enabled
reset_case; write_enabled_jail_local; CADDY=true; printf '{}\n' > "$scratch/caddy.log"; JSON=fail; run
check 'unverifiable log preserves enabled caddy jails' caddy_jails_enabled
reset_case; write_enabled_jail_local; CADDY=true; printf '{"ts":1,"request":{}}\n' > "$scratch/caddy.log"; run
check 'valid log still enables jails over preserved state' caddy_jails_enabled
reset_case; write_enabled_jail_local false; CADDY=true; run
check 'previously disabled jails not re-enabled without log' caddy_jails_disabled
printf '%s passed; %s failed\n' "$passed" "$failed"
[[ "$failed" == 0 ]]
