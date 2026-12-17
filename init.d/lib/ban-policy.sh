#!/usr/bin/env bash
set -euo pipefail
# Sourced by the existing fail2ban/CrowdSec owners; sourcing has no side effects.

require_docker_ban_chains() {
  local binary chain
  for binary in iptables ip6tables; do
    for chain in FORWARD DOCKER-USER; do
      "$binary" -w -S "$chain" >/dev/null || {
        printf 'ERROR: missing %s %s; inspect Docker policy before application.\n' "$binary" "$chain" >&2
        return 1
      }
    done
  done
}

install_ban_policy() {
  local template="$1" target="$2" parent="${2%/*}" permissions previous_hash="${3:-}"
  BAN_POLICY_CHANGED=false
  [[ -d "$parent" && ! -L "$parent" && -O "$parent" ]] || {
    printf 'ERROR: unsafe ban-policy parent directory.\n' >&2; return 1;
  }
  permissions=$(stat -c '%a' -- "$parent") || return 1
  (( (8#$permissions & 0022) == 0 )) || {
    printf 'ERROR: writable ban-policy parent directory.\n' >&2; return 1;
  }
  if [[ -e "$target" || -L "$target" ]]; then
    if [[ ! -f "$target" || -L "$target" || ! -O "$target" ]]; then
      printf 'ERROR: unsafe ban-policy file; preserve it for operator review: %s\n' "$target" >&2
      return 1
    fi
    permissions=$(stat -c '%a' -- "$target") || return 1
    (( (8#$permissions & 0022) == 0 )) || {
      printf 'ERROR: writable ban-policy file.\n' >&2; return 1;
    }
    if cmp -s "$template" "$target"; then return 0; fi
    # Only a caller-nominated exact previously deployed template may be upgraded.
    if [[ ! "$previous_hash" =~ ^[0-9a-f]{64}$ ]] \
      || [[ "$(sha256sum -- "$target" | cut -d' ' -f1)" != "$previous_hash" ]]; then
      printf 'ERROR: existing ban-policy file differs; preserve it for operator review: %s\n' "$target" >&2
      return 1
    fi
  fi
  install -m 0600 -- "$template" "$target" || return 1
  # Consumed by the sourcing fail2ban/CrowdSec owners.
  # shellcheck disable=SC2034
  BAN_POLICY_CHANGED=true
}
