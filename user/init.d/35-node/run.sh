#!/usr/bin/env bash
# 35-node — Node.js via nvm + global npm packages
#
# User tier: runs as the deploy user (non-root).
# Installs nvm, then Node.js (pinned via EE_NODE_VERSION), adds nvm sourcing
# to ~/.bashrc, and installs global npm packages from packages.txt.
#
# Idempotent: skips nvm install if nvm.sh exists; skips node install if
# version matches; skips npm packages if already installed.

set -euo pipefail

# shellcheck source=../lib/common.sh
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/../lib/common.sh"
# shellcheck source=../12-bashrc/managed-rc.sh
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/../12-bashrc/managed-rc.sh"

# Resolve the node version pin to a full major.minor.patch version.
#
#   "latest"  → newest stable even-major (LTS) from nodejs.org
#   "24"      → newest 24.x.y
#   "24.18"   → newest 24.18.y
#   "24.18.0" → returned unchanged (no API call)
#
# The nodejs.org dist index is sorted newest-first, so the first match
# for any prefix is always the latest release in that series.
resolve_node_version() {
  local pin="$1"

  # Fully-specified pin — no API call needed.
  if [[ "$pin" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "$pin"
    return
  fi

  local index
  index="$(curl -fsSL --retry 3 "https://nodejs.org/dist/index.json" 2>/dev/null)"
  if [[ -z "$index" ]]; then
    echo "$pin"
    return
  fi

  # All version numbers, newest first (strip leading "v").
  local all_versions
  all_versions="$(printf '%s' "$index" | jq -r '.[].version' | sed 's/^v//')"

  if [[ "$pin" == "latest" ]]; then
    # First even-major entry is the latest LTS.
    local ver major
    while IFS= read -r ver; do
      major="${ver%%.*}"
      if (( major % 2 == 0 )); then
        echo "$ver"
        return
      fi
    done <<< "$all_versions"
    echo "24.0.0"
    return
  fi

  # Partial pin: anchor with a trailing dot so "24" does not match "240".
  local escaped="${pin//./\\.}"
  local ver
  ver="$(printf '%s' "$all_versions" | grep "^${escaped}\." | head -1)"
  # If there is no match let nvm handle the error with the original value.
  echo "${ver:-$pin}"
}

_original_node_version="$EE_NODE_VERSION"
if [[ ! "$EE_NODE_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  EE_NODE_VERSION="$(resolve_node_version "$EE_NODE_VERSION")"
  echo "Resolved node ${_original_node_version} -> ${EE_NODE_VERSION}"
fi

NVM_DIR="$HOME/.nvm"

# ---------------------------------------------------------------------------
# nvm + Node.js
# ---------------------------------------------------------------------------

install_node() {
  # EE_NODE_VERSION (from bootstrap.conf.yml versions:, exported by common.sh) is the sole source of truth
  # for the Node.js pin. No .nvmrc lookup — that file belongs to individual
  # app repos, not to the bootstrap step.
  echo "--- Installing Node.js v${EE_NODE_VERSION} via nvm"

  # Install nvm — download nvm.sh, nvm-exec, and bash_completion directly
  # (avoids install.sh's git auto-detection and SSH config issues).
  # Pinned to the v0.40.4 COMMIT, not the tag — a git tag is mutable and
  # could be re-pointed at hostile content.
  if [[ ! -s "$NVM_DIR/nvm.sh" || ! -s "$NVM_DIR/nvm-exec" || ! -x "$NVM_DIR/nvm-exec" || ! -s "$NVM_DIR/bash_completion" ]]; then
    echo "Installing nvm..."
    mkdir -p "$NVM_DIR"
    NVM_COMMIT="62387b8f92aa012d48202747fd75c40850e5e261"  # v0.40.4
    local staging file
    staging="$(mktemp -d "$NVM_DIR/.install.XXXXXX")"
    for file in nvm.sh nvm-exec bash_completion; do
      if ! curl -fLo "$staging/$file" --retry 3 "https://raw.githubusercontent.com/nvm-sh/nvm/${NVM_COMMIT}/$file" || [[ ! -s "$staging/$file" ]]; then
        rm -rf "$staging"
        echo "ERROR: incomplete nvm download: $file" >&2
        return 1
      fi
    done
    chmod a+x "$staging/nvm-exec"
    mv "$staging/nvm-exec" "$staging/bash_completion" "$NVM_DIR/"
    mv "$staging/nvm.sh" "$NVM_DIR/"
    rmdir "$staging"
  fi

  # shellcheck disable=SC1091
  source "$NVM_DIR/nvm.sh" --no-use

  # Add nvm sourcing to .bashrc for interactive shells (and .zshrc on
  # macOS, whose default shell is zsh).
  # Single quotes intentional — these lines must reach the rc file literally
  # and expand only when the user's shell sources it.
  # shellcheck disable=SC2016
  local rc_files=("$HOME/.bashrc")
  if [[ "$(uname -s)" == "Darwin" ]]; then
    rc_files+=("$HOME/.zshrc")
  fi
  local rc_file
  for rc_file in "${rc_files[@]}"; do
    if [[ -L "$rc_file" && ! -f "$rc_file" ]]; then
      echo "ERROR: dangling nvm rc symlink: $rc_file" >&2
      return 1
    fi
    if ! grep -qF 'NVM_DIR' "$rc_file" 2>/dev/null; then
      # shellcheck disable=SC2016
      printf '\n%s\n%s\n%s\n' \
        'export NVM_DIR="$HOME/.nvm"' \
        '[ -s "$NVM_DIR/nvm.sh" ] && \. "$NVM_DIR/nvm.sh"  # This loads nvm' \
        '[ -s "$NVM_DIR/bash_completion" ] && \. "$NVM_DIR/bash_completion"  # This loads nvm bash_completion' \
        >> "$rc_file"
      echo "Added nvm sourcing to $rc_file"
    fi
  done

  # Resolve the exact pinned version
  RESOLVED_VERSION="$(nvm version "v${EE_NODE_VERSION}" 2>/dev/null)" || RESOLVED_VERSION="N/A"
  if [[ "$RESOLVED_VERSION" == "v${EE_NODE_VERSION}" ]]; then
    echo "Node.js ${EE_NODE_VERSION} already installed via nvm."
  else
    if [[ "$RESOLVED_VERSION" != "N/A" ]]; then
      echo "Node.js ${RESOLVED_VERSION} installed via nvm, but pin requires ${EE_NODE_VERSION}; reinstalling."
    else
      echo "Installing Node.js ${EE_NODE_VERSION} via nvm..."
    fi
    nvm install "${EE_NODE_VERSION}"
  fi

  # Final guard: verify the active version matches the pin exactly.
  # --delete-prefix permanently removes any `prefix`/`globalconfig` lines from
  # the user/global/builtin npmrc files (nvm's own remedy — they are
  # incompatible with nvm and make plain `nvm use` fail with exit 11).
  nvm use --delete-prefix "$EE_NODE_VERSION"
  INSTALLED_VERSION="$(node --version | sed 's/^v//')"
  if [[ "$INSTALLED_VERSION" != "$EE_NODE_VERSION" ]]; then
    echo "ERROR: requested Node.js ${EE_NODE_VERSION} but installed ${INSTALLED_VERSION}" >&2
    exit 1
  fi

  nvm alias default "$EE_NODE_VERSION"

  # Non-interactive shells (including tool-launched shells) read .zshenv but
  # do not read .zshrc or .zprofile. Publish the active nvm bin directory
  # there so npm-installed CLIs such as pm2 are available everywhere.
  if [[ "$(uname -s)" == "Darwin" ]]; then
    local node_bin_dir
    node_bin_dir="$(dirname "$(command -v node)")"
    local zshenv="$HOME/.zshenv"
    local node_path_line="# bootstrap-managed Node.js PATH"
    # Migrate only the exact two-line block owned by previous versions.
    if [[ -f "$zshenv" ]] && grep -qxF "$node_path_line" "$zshenv"; then
      if grep -qF 'bootstrap-managed Node.js PATH ---' "$zshenv"; then
        echo "ERROR: mixed legacy and current Node PATH markers" >&2
        return 1
      fi
      local resolved="$zshenv" migrated
      [[ ! -L "$resolved" ]] || resolved="$(realpath "$resolved")"
      migrated="$(mktemp "${resolved}.bootstrap.XXXXXX")"
      cp -p "$resolved" "$migrated"
      if ! awk -v marker="$node_path_line" '
        $0 == marker { if (seen++) exit 1; pending=1; next }
        pending { if ($0 !~ /^export PATH="[^"\n]*\.nvm\/versions\/node\/[^"\n]*:\$PATH"$/) exit 1; pending=0; next }
        { print } END { if (pending) exit 1 }
      ' "$resolved" > "$migrated"; then
        rm -f "$migrated"
        echo "ERROR: malformed legacy Node PATH block" >&2
        return 1
      fi
      mv "$migrated" "$resolved"
    fi
    local quoted_bin
    printf -v quoted_bin '%q' "$node_bin_dir"
    managed_rc_block "$zshenv" '# --- BEGIN bootstrap-managed Node.js PATH ---' \
      '# --- END bootstrap-managed Node.js PATH ---' "export PATH=$quoted_bin:\$PATH"
    echo "Published Node.js PATH to $zshenv"
  fi

  echo "Node.js $(node --version) installed."
  echo "npm $(npm --version) / npx $(npx --version)"
}

# ---------------------------------------------------------------------------
# Global npm packages (required by scripts)
# ---------------------------------------------------------------------------

install_packages() {
  local packages_file
  packages_file="$(cd "$(dirname "$0")" && pwd)/packages.txt"

  echo "--- Installing global npm packages"

  # shellcheck disable=SC1091
  source "$NVM_DIR/nvm.sh" >/dev/null 2>&1
  # --delete-prefix: see install_node — keeps this step working even if a
  # stray npmrc prefix reappears.
  nvm use --delete-prefix "$EE_NODE_VERSION" >/dev/null 2>&1

  local has_playwright=false
  npm_list=$(npm list -g --depth=0 2>/dev/null || true)

  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue

    pkg_spec="$line"
    # Split spec into name + optional pinned version. The pin separator is
    # the LAST @: `@playwright/test` is a bare scoped name (no pin),
    # `@playwright/test@1.50.0` is name @playwright/test pinned to 1.50.0.
    if [[ "$pkg_spec" =~ ^(@[^@/]+/[^@]+|[^@]+)@(.+)$ ]]; then
      pkg_name="${BASH_REMATCH[1]}"
      pkg_version="${BASH_REMATCH[2]}"
    else
      pkg_name="$pkg_spec"
      pkg_version=""
    fi

    if [ "$pkg_name" = "@playwright/test" ]; then
      has_playwright=true
    fi

    # Resolve the installed version (if any) from the npm list snapshot.
    # `npm list -g --depth=0` prints `├── name@ver` — strip the tree
    # prefix, split at the LAST @, compare names exactly.
    installed_ver="$(printf '%s\n' "$npm_list" | awk -v want="$pkg_name" '
      {
        line=$0
        sub(/^[├└]── /, "", line)
        pos=0
        for (i=1; i<=length(line); i++) if (substr(line,i,1)=="@") pos=i
        if (pos==0) next
        if (substr(line,1,pos-1)==want) { print substr(line,pos+1); exit }
      }')"

    # Unpinned spec: any installed version suffices. Pinned spec: reinstall
    # when the installed version differs — a version bump in packages.txt
    # must actually take effect.
    if [[ -n "$installed_ver" && ( -z "$pkg_version" || "$installed_ver" == "$pkg_version" ) ]]; then
      echo "${pkg_name} already installed globally${pkg_version:+ at pinned ${pkg_version}}"
      continue
    fi

    if [[ -n "$installed_ver" ]]; then
      echo "Reinstalling ${pkg_name}: installed ${installed_ver}, pinned ${pkg_version}..."
    else
      echo "Installing ${pkg_spec}..."
    fi
    npm install -g "$pkg_spec"
  done < "$packages_file"

  if [ "$has_playwright" = true ]; then
    echo "--- Installing Playwright browsers"
    # No --with-deps: installing OS libraries needs root (passworded sudo
    # fails unattended). System deps are installed by the root tier
    # (bootstrap/init.d/06-playwright-deps); verify with
    # `npx playwright install-deps --dry-run chromium`.
    npx playwright install chromium firefox webkit
    echo "Playwright browsers installed."
  fi
}

# ---------------------------------------------------------------------------
# Install
# ---------------------------------------------------------------------------

install_node
install_packages

echo "--- Node.js summary"
# shellcheck disable=SC1091
source "$NVM_DIR/nvm.sh" >/dev/null 2>&1
echo "Node.js: $(node --version)  (npx $(npx --version))"
echo ""
