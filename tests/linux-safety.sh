#!/usr/bin/env bash
# Extracted source invokes these fixture variables and command stubs via eval.
# shellcheck disable=SC2034,SC2329
set -euo pipefail

# Source-only fixtures: never execute a provisioning step or host command.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="${1:-current}"
source_text() {
  if [[ "$MODE" == head ]]; then
    git -C "$ROOT" show "HEAD:$1"
  else
    cat "$ROOT/$1"
  fi
}
failures=0
check() {
  if (set -euo pipefail; "$@"); then
    printf 'PASS %s\n' "$1"
  else
    printf 'FAIL %s\n' "$1"
    failures=$((failures + 1))
  fi
}
env_file_value() { [[ "$1" == BOOTSTRAP_USER ]] && printf '%s' "${FILE_USER:-}"; }
id() { [[ "${1:-}" != missing ]]; }
getent() { printf '%s:x:1000:1000::/synthetic/%s:/bin/bash\n' "$2" "$2"; }
load_user() { eval "$(source_text init.d/lib/user.sh)"; }
account_file() {
  load_user
  unset BOOTSTRAP_USER
  FILE_USER=deploy SUDO_USER=operator
  require_deploy_user
  [[ "$DEPLOY_USER" == deploy ]]
}
account_env() {
  load_user
  BOOTSTRAP_USER=deploy FILE_USER=other SUDO_USER=operator
  require_deploy_user
  [[ "$DEPLOY_USER" == deploy ]]
}
account_sudo() {
  load_user
  unset BOOTSTRAP_USER
  FILE_USER='' SUDO_USER=operator
  require_deploy_user
  [[ "$DEPLOY_USER" == operator ]]
}
account_rejections() {
  load_user
  for candidate in root missing 'bad.name' ''; do
    if (BOOTSTRAP_USER="$candidate" FILE_USER='' SUDO_USER=''; require_deploy_user) >/dev/null 2>&1; then
      return 1
    fi
  done
}
create_explicit() {
  BOOTSTRAP_USER=deploy SUDO_USER=operator
  eval "$(source_text init.d/10-create-deploy-user/run.sh | awk '/^if \[\[ -n "\$\{SUDO_USER/ {on=1} on && /exit 0/ {print "return 1"; next} on {print} on && /^fi$/ {exit}')"
  [[ "$BOOTSTRAP_USER" == deploy ]]
}
log_target() {
  load_user
  BOOTSTRAP_USER=deploy SUDO_USER=operator FILE_USER=
  LEGACY_CADDY_LOG=/synthetic/absent
  unset CADDY_LOG_PATH
  eval "$(source_text init.d/lib/caddy-log.sh | awk '/^resolve_caddy_log\(\)/ {on=1} on {print}')"
  resolve_caddy_log result
  [[ "$result" == /synthetic/deploy/infra/caddy/logs/access.log ]]
}
group_targets() {
  DEPLOY_USER=deploy SUDO_USER=operator
  usermod() { GROUP_USER="$3"; }
  eval "$(source_text init.d/50-docker/run.sh | awk '/^if \[\[ -n "\$\{SUDO_USER/ {on=1} /^usermod -aG docker/ {on=1} on {print} on && (/^fi$/ || /^echo "Added \$DEPLOY_USER/) {exit}')"
  [[ "$GROUP_USER" == deploy ]] || return 1
  eval "$(source_text init.d/54-crowdsec/run.sh | awk '/^if \[\[ -n "\$\{SUDO_USER/ {on=1} /^usermod -aG crowdsec/ {on=1} on {print} on && (/^fi$/ || /^echo "Added \$DEPLOY_USER/) {exit}')"
  [[ "$GROUP_USER" == deploy ]]
}
architecture() {
  LAZYDOCKER_VERSION=v0.25.2
  for machine in x86_64 aarch64 arm64; do
    uname() { printf '%s\n' "$machine"; }
    eval "$(source_text init.d/55-lazydocker/run.sh | awk '/^case "\$\(uname -m\)/ {on=1} /^TARBALL=/ {print; exit} on {print}')"
    [[ "$TARBALL" == *Linux_x86_64.tar.gz && "$machine" == x86_64 ]] || [[ "$TARBALL" == *Linux_arm64.tar.gz && "$machine" != x86_64 ]]
  done
}
probe_failure() {
  TARGET_USER=deploy INSTALL_BIN=/synthetic/lazydocker LAZYDOCKER_VERSION=v0.25.2
  sudo() { return 1; }
  if (eval "$(source_text init.d/55-lazydocker/run.sh | awk '/^current_version=.*sudo/ {on=1} /^echo "lazydocker .* installed/ {on=1} on {print}')"); then
    return 1
  fi
}
probe_success() {
  TARGET_USER=deploy INSTALL_BIN=/synthetic/lazydocker LAZYDOCKER_VERSION=v0.25.2
  sudo() { printf 'Version: version 0.25.2\n'; }
  eval "$(source_text init.d/55-lazydocker/run.sh | awk '/^current_version=.*sudo/ {on=1} /^echo "lazydocker .* installed/ {on=1} on {print}')"
}
architecture_unsupported() {
  LAZYDOCKER_VERSION=v0.25.2
  uname() { printf 'unsupported\n'; }
  if (eval "$(source_text init.d/55-lazydocker/run.sh | awk '/^case "\$\(uname -m\)/ {on=1} /^TARBALL=/ {print; exit} on {print}')"); then
    return 1
  fi
}
mdns_empty() {
  ip() { return 0; }
  eval "$(source_text init.d/58-mdns/run.sh | awk '/^detect_private_interfaces\(\)/ {on=1} on {print} on && /^}/ {exit}')"
  result="$(detect_private_interfaces)" || return 1
  [[ -z "$result" ]]
}
mdns_ip_failure() {
  ip() {
    [[ "$2" == -4 ]] && return 1
    printf '2: eth0 inet6 fd00::1/64 scope global\n'
  }
  eval "$(source_text init.d/58-mdns/run.sh | awk '/^detect_private_interfaces\(\)/ {on=1} on {print} on && /^}/ {exit}')"
  if result="$(detect_private_interfaces)"; then return 1; fi
}
mdns_filtered() {
  ip() { printf '2: docker0 inet 172.17.0.1/16 scope global\n'; }
  eval "$(source_text init.d/58-mdns/run.sh | awk '/^detect_private_interfaces\(\)/ {on=1} on {print} on && /^}/ {exit}')"
  result="$(detect_private_interfaces)" || return 1
  [[ -z "$result" ]]
}
for test in account_file account_env account_sudo account_rejections create_explicit log_target group_targets architecture architecture_unsupported probe_failure probe_success mdns_empty mdns_ip_failure mdns_filtered; do
  check "$test"
done
[[ "$failures" == 0 ]]
