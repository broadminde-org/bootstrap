#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/user.sh"

SSHD_CONFIG=/etc/ssh/sshd_config
DROP_IN_DIR=/etc/ssh/sshd_config.d
STEP_DIR="$(dirname "$0")"
require_deploy_user

# BEGIN SSH transaction
MARKER='Managed by bootstrap/init.d/51-ssh-hardening'
fail() { echo "ERROR: $*" >&2; exit 1; }
for cmd in sshd ssh-keygen getent stat systemctl; do
  command -v "$cmd" >/dev/null || fail "Required command missing: $cmd"
done
DEPLOY_HOME="$(getent passwd "$DEPLOY_USER" | cut -d: -f6)"
DEPLOY_UID="$(id -u "$DEPLOY_USER")"
[[ "$DEPLOY_HOME" == /* && "$DEPLOY_HOME" != / ]] || fail 'Cannot resolve a safe deploy home.'
KEY_FILE="$DEPLOY_HOME/.ssh/authorized_keys"
[[ -f "$KEY_FILE" && ! -L "$KEY_FILE" ]] || fail "Enroll a public key in $KEY_FILE through step 10 or an authorized operator session."
# StrictModes checks every ancestor, not just .ssh and the key file.
path="$KEY_FILE"
while :; do
  [[ ! -L "$path" ]] || fail "Unsafe symlink: $path"
  read -r owner mode < <(stat -c '%u %a' "$path")
  [[ "$owner" == 0 || "$owner" == "$DEPLOY_UID" ]] || fail "Unsafe ownership: $path"
  (( (8#$mode & 0022) == 0 )) || fail "Remove group/world write permissions from $path."
  [[ "$path" == / ]] && break
  path="$(dirname "$path")"
done
ssh-keygen -l -f "$KEY_FILE" >/dev/null 2>&1 || fail "No recognizable public key in $KEY_FILE; run step 10 with BOOTSTRAP_USER and BOOTSTRAP_SSH_PUBKEY."

CONTEXTS=('host=127.0.0.1,addr=127.0.0.1,laddr=127.0.0.1,lport=22'
          'host=::1,addr=::1,laddr=::1,lport=22')
valid_address() {
  local address="$1" octet remainder count=0
  local -a parts
  if [[ "$address" == *:* ]]; then
    [[ "$address" =~ ^[0-9a-fA-F:]+$ && "$address" != *:::* ]] || return 1
    remainder="${address/::/}"
    [[ "$remainder" != *::* ]] || return 1
    IFS=: read -r -a parts <<< "$address"
    for octet in "${parts[@]}"; do
      [[ -z "$octet" ]] && continue
      [[ "$octet" =~ ^[0-9a-fA-F]{1,4}$ ]] || return 1
      count=$((count + 1))
    done
    if [[ "$address" == *::* ]]; then
      (( count < 8 ))
    else
      [[ "$address" != :* && "$address" != *: ]] && (( count == 8 ))
    fi
  else
    [[ "$address" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || return 1
    for octet in ${address//./ }; do (( 10#$octet <= 255 )) || return 1; done
  fi
}
if [[ -n "${SSH_CONNECTION:-}" ]]; then
  [[ "$SSH_CONNECTION" != *$'\n'* && "$SSH_CONNECTION" != *$'\r'* ]] || fail 'Invalid multiline SSH_CONNECTION.'
  read -r remote remote_port local_address local_port extra <<< "$SSH_CONNECTION"
  if ! { [[ -z "$extra" && "$remote_port" =~ ^[0-9]{1,5}$ && "$local_port" =~ ^[0-9]{1,5}$ ]] \
    && (( 10#$remote_port > 0 && 10#$remote_port <= 65535 && 10#$local_port > 0 && 10#$local_port <= 65535 )) \
    && valid_address "$remote" && valid_address "$local_address"; }; then
    fail 'Invalid SSH_CONNECTION; refusing to guess the management context.'
  fi
  CONTEXTS+=("host=$remote,addr=$remote,laddr=$local_address,lport=$local_port")
fi
effective_value() { awk -v key="$1" '$1 == key { $1=""; sub(/^ /, ""); print; exit }' <<< "$EFFECTIVE"; }
check_key_path() {
  local paths entry usable=0
  paths="$(effective_value authorizedkeysfile)"
  for entry in $paths; do
    case "$entry" in
      .ssh/authorized_keys|%h/.ssh/authorized_keys|"$KEY_FILE") usable=1 ;;
      .ssh/authorized_keys2) ;; # Stock secondary path need not exist.
      *) fail "Unsupported AuthorizedKeysFile '$entry'; use the checked $KEY_FILE or review policy manually." ;;
    esac
  done
  (( usable )) || fail "Effective AuthorizedKeysFile cannot use $KEY_FILE; external-only authentication is unsupported."
}
# Check effective enrollment paths before any managed writes, even on reruns.
for context in "${CONTEXTS[@]}"; do
  EFFECTIVE="$(sshd -T -C "user=$DEPLOY_USER,$context")"
  [[ "$(effective_value usedns)" != yes ]] || fail 'UseDNS yes requires operator qualification of hostname-dependent Match policy; numeric connection contexts are insufficient.'
  check_key_path
done

[[ ! -L "$DROP_IN_DIR" && ( ! -e "$DROP_IN_DIR" || -d "$DROP_IN_DIR" ) ]] || fail "Unsafe drop-in directory: $DROP_IN_DIR"
path="$(dirname "$DROP_IN_DIR")"
while :; do
  [[ -d "$path" && ! -L "$path" ]] || fail "Unsafe managed-path ancestor: $path"
  [[ "$path" == / ]] && break
  path="$(dirname "$path")"
done
DEST="$DROP_IN_DIR/00-bootstrap-sshd.conf"
SSH_FILES=("$DEST")
for name in 60-auth.conf 61-hardening.conf 00-bootstrap-auth.conf 01-bootstrap-hardening.conf; do
  path="$DROP_IN_DIR/$name"
  [[ ! -L "$path" ]] || fail "Unsafe legacy symlink: $path"
  if [[ -e "$path" ]]; then
    [[ -f "$path" ]] || fail "Not a regular drop-in: $path"
    if grep -qF "$MARKER" "$path"; then SSH_FILES+=("$path"); fi
  fi
done
[[ ! -L "$DEST" ]] || fail "Unsafe managed symlink: $DEST"
if [[ -e "$DEST" ]]; then
  if [[ ! -f "$DEST" ]] || ! grep -qF "$MARKER" "$DEST"; then
    fail "Refusing unmarked destination: $DEST"
  fi
fi
changed=0
reload_attempted=0
committed=0
candidate=''
SSH_PRESENT=()
SSH_TOUCHED=()
dir_present=0
dir_touched=0
if [[ -d "$DROP_IN_DIR" ]]; then
  dir_present=1
  read -r dir_uid dir_gid dir_mode < <(stat -c '%u %g %a' "$DROP_IN_DIR")
fi
# Recovery data is outside the included *.conf directory.
SSH_SNAPSHOT="$(mktemp -d "$(dirname "$DROP_IN_DIR")/.bootstrap-ssh.XXXXXX")"
if (( dir_present )); then
  touch -r "$DROP_IN_DIR" "$SSH_SNAPSHOT/directory-times"
fi
for i in "${!SSH_FILES[@]}"; do
  SSH_TOUCHED[i]=0
  if [[ -e "${SSH_FILES[$i]}" ]]; then
    cp -a "${SSH_FILES[$i]}" "$SSH_SNAPSHOT/$i"
    SSH_PRESENT[i]=1
  else
    SSH_PRESENT[i]=0
  fi
done
rollback() {
  local status=$? i recovery_failed=0
  trap - EXIT INT TERM
  if (( ! committed )); then
    (( status != 0 )) || status=1
    echo 'Restoring pre-run SSH configuration.' >&2
    for i in "${!SSH_FILES[@]}"; do
      (( SSH_TOUCHED[i] )) || continue
      if (( SSH_PRESENT[i] )); then
        cp -a "$SSH_SNAPSHOT/$i" "${SSH_FILES[$i]}" || recovery_failed=1
      else
        rm -f "${SSH_FILES[$i]}" || recovery_failed=1
      fi
    done
    if [[ -n "$candidate" ]]; then
      rm -f "$candidate" || recovery_failed=1
      candidate=''
    fi
    if (( dir_touched )); then
      if (( dir_present )); then
        chown "$dir_uid:$dir_gid" "$DROP_IN_DIR" || recovery_failed=1
        chmod "$dir_mode" "$DROP_IN_DIR" || recovery_failed=1
      else
        rmdir "$DROP_IN_DIR" || recovery_failed=1
      fi
    fi
    if (( dir_present )); then
      touch -r "$SSH_SNAPSHOT/directory-times" "$DROP_IN_DIR" || recovery_failed=1
    fi
    if (( reload_attempted )); then
      if (( recovery_failed )) || ! sshd -t; then
        recovery_failed=1
      else
        systemctl reload "$SSH_SERVICE" || recovery_failed=1
        systemctl is-active --quiet "$SSH_SERVICE" || recovery_failed=1
      fi
    fi
  fi
  [[ -z "$candidate" ]] || rm -f "$candidate" || recovery_failed=1
  if (( recovery_failed )); then
    echo "ERROR: Recovery failed. Keep your session open; use console access and originals in $SSH_SNAPSHOT to restore, validate and reload SSH before reboot." >&2
    status=1
  else
    rm -rf "$SSH_SNAPSHOT"
  fi
  exit "$status"
}
trap rollback EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
if (( ! dir_present )) || [[ "$dir_uid:$dir_gid:$dir_mode" != 0:0:755 ]]; then
  dir_touched=1
  install -d -o root -g root -m 0755 "$DROP_IN_DIR"
  changed=1
fi
if [[ ! -f "$DEST" ]] || ! cmp -s "$STEP_DIR/00-bootstrap-sshd.conf" "$DEST" \
  || [[ "$(stat -c '%u:%g:%a' "$DEST")" != 0:0:644 ]]; then
  candidate="$(mktemp "$DROP_IN_DIR/.bootstrap-sshd.XXXXXX")"
  install -o root -g root -m 0644 "$STEP_DIR/00-bootstrap-sshd.conf" "$candidate"
  SSH_TOUCHED[0]=1
  mv -f "$candidate" "$DEST"
  candidate=''
  changed=1
fi
for i in "${!SSH_FILES[@]}"; do
  (( i != 0 )) || continue
  SSH_TOUCHED[i]=1
  rm -f "${SSH_FILES[$i]}"
  changed=1
done
sshd -t || fail 'Merged SSH syntax invalid; refusing activation.'
check_access() {
  local methods key values pattern group matched groups
  methods="$(effective_value authenticationmethods)"
  [[ " $methods " == *' any '* || " $methods " == *' publickey '* ]] || fail 'AuthenticationMethods requires unsupported authentication beyond a public key.'
  [[ "$(effective_value refuseconnection)" != yes ]] || fail 'Effective RefuseConnection excludes the deploy account.'
  [[ "$(effective_value disableforwarding)" != yes ]] || fail 'Effective DisableForwarding conflicts with forwarding policy.'
  groups="$(id -nG "$DEPLOY_USER")"
  for key in allowusers denyusers allowgroups denygroups; do
    values="$(effective_value "$key")"
    [[ -n "$values" ]] || continue
    matched=0
    for pattern in $values; do
      [[ "$pattern" != *'@'* && "$pattern" != '!'* ]] || fail "Review unsupported $key restriction manually."
      if [[ "$key" == *users ]]; then
        # Intentional shell pattern matching for OpenSSH's simple allow/deny globs.
        # shellcheck disable=SC2053
        if [[ "$DEPLOY_USER" == $pattern ]]; then matched=1; fi
      else
        for group in $groups; do
          # shellcheck disable=SC2053
          if [[ "$group" == $pattern ]]; then matched=1; fi
        done
      fi
    done
    if [[ "$key" == allow* ]]; then
      (( matched )) || fail "$key excludes $DEPLOY_USER."
    else
      (( ! matched )) || fail "$key excludes $DEPLOY_USER."
    fi
  done
}
for context in "${CONTEXTS[@]}"; do
  EFFECTIVE="$(sshd -T -C "user=$DEPLOY_USER,$context")"
  check_key_path
  check_access
  while read -r key want; do
    [[ -n "$key" && "$key" != \#* ]] || continue
    got="$(effective_value "${key,,}")"
    [[ "${got,,}" == "${want,,}" ]] || fail "Effective $key is '${got:-unset}', expected '${want,,}' for $context; inspect $SSHD_CONFIG and drop-ins without rewriting operator policy."
  done < "$STEP_DIR/00-bootstrap-sshd.conf"
  EFFECTIVE="$(sshd -T -C "user=root,$context")"
  [[ "$(effective_value permitrootlogin)" == no ]] || fail "Root login not denied for $context."
done
if systemctl cat ssh.service >/dev/null 2>&1; then SSH_SERVICE=ssh.service
elif systemctl cat sshd.service >/dev/null 2>&1; then SSH_SERVICE=sshd.service
else fail 'No installed SSH service found.'; fi
if (( changed )); then
  reload_attempted=1
  systemctl reload "$SSH_SERVICE"
else
  echo 'No config changes; skipping SSH reload.'
fi
systemctl is-active --quiet "$SSH_SERVICE" || fail 'Selected SSH service is not active.'
committed=1
echo '51-ssh-hardening complete: key-only policy validated; SSH service is active.'
# END SSH transaction
