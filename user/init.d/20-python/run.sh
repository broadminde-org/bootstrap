#!/usr/bin/env bash
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"

# 20-python — Install per-user Python tooling (uv + uv-managed CPython).
#
# Two user-level installs land in $HOME/.local/bin/:
#
#   1. uv          Astral's Python package / project runner. The
#                  standalone installer from https://docs.astral.sh/uv/
#                  is used in preference to the apt package — the apt
#                  build lags badly and cannot be independently
#                  updated without root. uv then provisions the
#                  matching Python interpreter itself
#                  (`uv python install`), so this step does NOT need
#                  a separate apt-get install python3.X step.
#
#   2. Python      Managed by uv. The interpreter lives under
#                  ~/.local/share/uv/python/cpython-<ver>-.../bin/ —
#                  not on PATH directly. Callers should use
#                  `uv run …` (or rely on uv's automatic environment
#                  discovery) rather than bare `python3`. Apps that
#                  need a bare `python3` on PATH should add the
#                  uv-managed interpreter to PATH (or symlink it)
#                  themselves.
#
# All installs land in the running user's $HOME — files outside
# of /etc and /usr/local are not touched, so this step can be re-run
# without root. The non-root check and toolchain version pins are set up
# by lib/common.sh; do NOT add `set -euo pipefail` or an id check here.
#
# Idempotent: each sub-tool is independently detected; the script
# exits 0 with an "already installed" message when everything is
# at its pinned version. Per-tool installs run only when the
# detected version does not match the pin, so a partial run (e.g.
# uv already at pin, Python missing) installs only what is missing.
#
# Run as the deploy user (./user/init.sh 20-python).

# ---------------------------------------------------------------------------
# Resolve "latest" pins
# ---------------------------------------------------------------------------

# Environment-variable overrides take precedence over bootstrap.conf.yml,
# then common.sh re-exports them. If a version is still "latest",
# resolve it to the actual latest stable release.
resolve_latest_uv() {
  local release_url
  # The web redirect avoids GitHub's unauthenticated API rate limit.
  if ! release_url="$(curl -fsSL --head --retry 3 --connect-timeout 10 --max-time 30 \
    --output /dev/null --write-out '%{url_effective}' \
    "https://github.com/astral-sh/uv/releases/latest")"; then
    echo "ERROR: could not resolve the latest uv release from GitHub." >&2
    echo "       Pin an explicit version (versions: uv: in bootstrap.conf.yml)" >&2
    echo "       or check connectivity to github.com." >&2
    return 1
  fi
  if [[ ! "$release_url" =~ ^https://github\.com/astral-sh/uv/releases/tag/([0-9]+\.[0-9]+\.[0-9]+)$ ]]; then
    echo "ERROR: GitHub did not redirect to a stable uv release tag." >&2
    return 1
  fi
  echo "${BASH_REMATCH[1]}"
}

resolve_latest_python() {
  local uv_cmd
  uv_cmd="${UV_CMD:-${HOME}/.local/bin/uv}"
  if [[ ! -x "$uv_cmd" ]]; then
    uv_cmd="$(command -v uv 2>/dev/null || true)"
  fi
  if [[ -x "$uv_cmd" ]]; then
    "$uv_cmd" python list --all-versions 2>/dev/null \
      | awk '{print $1}' \
      | grep '^cpython-' \
      | grep -v '[abrc][0-9]' \
      | sed 's/^cpython-//' \
      | sed 's/\.[0-9]*-.*$//' \
      | sort -t. -k1,1n -k2,2n \
      | tail -1
  else
    echo "ERROR: uv is required to resolve latest Python." >&2
    return 1
  fi
}

if [[ "$EE_UV_VERSION" == "latest" ]]; then
  EE_UV_VERSION="$(resolve_latest_uv)"
  echo "Resolved uv latest -> ${EE_UV_VERSION}"
fi

LOCAL_BIN="$HOME/.local/bin"
CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"

# Track which sub-installs actually ran so we can exit with a
# truthful summary even on a no-op idempotent re-run. Initialised
# to 0 so the final `(( … ))` test is safe under `set -u`.
uv_installed=0
python_installed=0

# Ensure $LOCAL_BIN exists before uv runs (the installer drops
# files there but does not create the directory itself on every
# platform / version).
mkdir -p "$LOCAL_BIN"

# ---------------------------------------------------------------------------
# 1. uv
# ---------------------------------------------------------------------------

UV_BIN="$LOCAL_BIN/uv"

# Idempotency: skip if uv is on PATH (or at the pinned path) and
# reports the pinned version. `uv --version` prints "uv <ver>".
if command -v uv >/dev/null 2>&1; then
  current_uv="$(uv --version 2>/dev/null | awk '{print $2}')"
elif [[ -x "$UV_BIN" ]]; then
  current_uv="$("$UV_BIN" --version 2>/dev/null | awk '{print $2}')"
else
  current_uv=""
fi

if [[ -n "$current_uv" && "$current_uv" == "$EE_UV_VERSION" ]]; then
  echo "uv ${EE_UV_VERSION} already installed; skipping."
else
  echo "Installing uv ${EE_UV_VERSION} (current: ${current_uv:-none})..."

  mkdir -p "$CACHE_HOME"
  uv_tmp="$(mktemp -d "$CACHE_HOME/uv-install.XXXXXX")"
  trap 'rm -rf "$uv_tmp"' EXIT
  curl -fsSL --retry 3 \
    "https://github.com/astral-sh/uv/releases/download/${EE_UV_VERSION}/uv-installer.sh" \
    -o "$uv_tmp/uv-installer.sh"
  sh "$uv_tmp/uv-installer.sh" --no-modify-path

  uv_installed=1
  echo "uv ${EE_UV_VERSION} installed."
fi

# Re-resolve uv for the Python substep — after a fresh install it
# may not be in the current shell's PATH yet (the installer shims
# into a child shell). Prefer the known $LOCAL_BIN/uv path.
if [[ -x "$LOCAL_BIN/uv" ]]; then
  UV_CMD="$LOCAL_BIN/uv"
else
  UV_CMD="$(command -v uv || true)"
fi

# ---------------------------------------------------------------------------
# 2. Python (uv-managed)
# ---------------------------------------------------------------------------

if [[ "$EE_PYTHON_VERSION" == "latest" ]]; then
  EE_PYTHON_VERSION="$(resolve_latest_python)"
  [[ "$EE_PYTHON_VERSION" =~ ^[0-9]+\.[0-9]+$ ]] || {
    echo "ERROR: uv returned no stable Python versions." >&2
    exit 1
  }
  echo "Resolved python latest -> ${EE_PYTHON_VERSION}"
fi

# `uv python list --only-installed` prints installed interpreters
# e.g. "cpython-3.14.0-<platform>-<libc>-x86_64-gnu" — note the HYPHEN
# after the version. Accept any installed CPython whose version is
# EE_PYTHON_VERSION followed by '.', '-', or end (exact pins and
# major.minor prefixes both match).
python_already=0
if [[ -n "$UV_CMD" ]]; then
  if "$UV_CMD" python list --only-installed 2>/dev/null \
        | awk '{print $1}' \
        | grep -E "^cpython-${EE_PYTHON_VERSION}(\.|-|$)" >/dev/null; then
    python_already=1
  fi
fi

if (( python_already )); then
  echo "Python ${EE_PYTHON_VERSION} (uv-managed) already installed; skipping."
else
  if [[ -z "$UV_CMD" ]]; then
    echo "ERROR: uv is required to install Python ${EE_PYTHON_VERSION} but was not found on PATH." >&2
    echo "       Re-run after the uv install above succeeds, or install uv manually." >&2
    exit 1
  fi
  echo "Installing Python ${EE_PYTHON_VERSION} via uv..."
  "$UV_CMD" python install "$EE_PYTHON_VERSION" || {
    echo "uv python install failed for ${EE_PYTHON_VERSION}." >&2
    echo "If this is a brand-new uv version, check https://docs.astral.sh/uv/concepts/python-versions/" >&2
    echo "for the latest CPython build available." >&2
    exit 1
  }
  python_installed=1
  echo "Python ${EE_PYTHON_VERSION} installed via uv."
fi

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

if (( uv_installed == 0 && python_installed == 0 )); then
  echo ""
  echo "20-python: nothing to do — uv ${EE_UV_VERSION}, Python ${EE_PYTHON_VERSION} both present."
  exit 0
fi

echo ""
echo "20-python: installed"
(( uv_installed ))    && echo "  - uv ${EE_UV_VERSION}"
(( python_installed )) && echo "  - Python ${EE_PYTHON_VERSION} (uv-managed)"
echo ""
echo "PATH note: $LOCAL_BIN must be on PATH for login shells (see /etc/skel/.profile)."
echo "Use 'uv run <script>' to run Python scripts against the uv-managed interpreter."
