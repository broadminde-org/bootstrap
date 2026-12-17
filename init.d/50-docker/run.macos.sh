#!/usr/bin/env bash
set -euo pipefail

if (( BASH_VERSINFO[0] < 4 || (BASH_VERSINFO[0] == 4 && BASH_VERSINFO[1] < 3) )); then
  printf 'ERROR: Docker provisioning requires Bash 4.3 or newer. Invoke the runner with Homebrew Bash.\n' >&2
  exit 1
fi
if command -v brew >/dev/null 2>&1; then
  BREW="$(command -v brew)"
elif [[ -x /opt/homebrew/bin/brew ]]; then
  BREW=/opt/homebrew/bin/brew
elif [[ -x /usr/local/bin/brew ]]; then
  BREW=/usr/local/bin/brew
else
  printf 'ERROR: Install Homebrew and its Bash before Docker provisioning.\n' >&2
  exit 1
fi
if [[ $EUID -eq 0 ]]; then
  if [[ -z "${SUDO_USER:-}" || "$SUDO_USER" == root ]]; then
    printf 'ERROR: Homebrew requires a non-root invoking SUDO_USER.\n' >&2
    exit 1
  fi
  user_home="$(dscl . -read "/Users/$SUDO_USER" NFSHomeDirectory)"
  user_home="${user_home#NFSHomeDirectory: }"
  [[ "$user_home" == /* && -d "$user_home" ]] || exit 1
  exec sudo -u "$SUDO_USER" env "HOME=$user_home" \
    "PATH=$(dirname "$BASH"):$(dirname "$BREW"):$PATH" "$BASH" "$0"
fi
prefix="$("$BREW" --prefix)"
[[ "$prefix" == /* && -d "$prefix" ]] || { printf 'ERROR: Invalid Homebrew prefix.\n' >&2; exit 1; }
"$BREW" install docker docker-compose colima
printf 'Docker tools installed. Run user step 50-docker-plugins; start Colima and select its context explicitly when needed.\n'
