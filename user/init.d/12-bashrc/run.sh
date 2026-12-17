#!/usr/bin/env bash
# 12-bashrc — Ensure user tool directories are on PATH for non-login
# interactive shells.
#
# User tier: runs as the deploy user (non-root).
# The root-tier 40-profile step writes PATH into ~/.profile, but that is only
# sourced by login shells. VS Code integrated terminals, `bash` without `-l`,
# and most tool-launched shells are non-login — they never see ~/.profile.
# This step writes the same idempotent PATH block into ~/.bashrc, which is
# sourced by all interactive non-login bash shells (see bash(1) INVOCATION).
#
# On macOS 40-profile is Linux-only, so nothing else puts ~/.local/bin and
# ~/.kilo/bin on PATH for zsh — this step is the concrete substitute: it also
# writes the same block to ~/.zshrc and ~/.zprofile on Darwin.
#
# Idempotent: the block is bounded by stable BEGIN/END markers so re-running
# is a no-op and an updated snippet replaces only the marker block.
#
# Run as the deploy user (./user/init.sh 12-bashrc).

set -euo pipefail

# shellcheck source=../lib/common.sh
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/../lib/common.sh"
# shellcheck source=managed-rc.sh
# shellcheck disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/managed-rc.sh"

MARKER_BEGIN='# --- BEGIN bootstrap-managed PATH block (do not edit between these lines) ---'
MARKER_END='# --- END bootstrap-managed PATH block ---'

# The snippet is intentionally a literal heredoc — the convenience variables
# and `case` / `unset` patterns match the profile.snippet in
# init.d/40-profile/ exactly so the two blocks stay in sync.
# shellcheck disable=SC2016
SNIPPET_CONTENT='# Idempotent: each directory is added to PATH only if not already
# present, so re-running this block is a no-op. Designed to be wrapped
# in BEGIN/END markers so the bootstrap step can detect and update it.
for _bp_dir in \
    "$HOME/.local/bin" \
    "$HOME/.kilo/bin" \
    "/usr/local/go/bin" \
    "$HOME/.local/go/bin" \
    "$HOME/go/bin"; do
    if [ -d "$_bp_dir" ]; then
        case ":$PATH:" in
            *":$_bp_dir:"*) ;;
            *) PATH="$_bp_dir:$PATH" ;;
        esac
    fi
done
unset _bp_dir
export PATH'

# Target rc files: ~/.bashrc everywhere; on macOS also ~/.zshrc (interactive
# shells) and ~/.zprofile (login shells — the macOS substitute for the
# Linux-only root-tier 40-profile step).
TARGETS=("$HOME/.bashrc")
if [[ "$(uname -s)" == "Darwin" ]]; then
  TARGETS+=("$HOME/.zshrc" "$HOME/.zprofile")
fi

process_rc_file() {
  managed_rc_block "$1" "$MARKER_BEGIN" "$MARKER_END" "$SNIPPET_CONTENT"
}

for rc_file in "${TARGETS[@]}"; do
  process_rc_file "$rc_file"
done
