#!/usr/bin/env bash
# Restart language servers ONLY. Does NOT touch windsurf-server / vscode-server / codeium —
# that would invalidate the file index and force a slow reindex on reconnect.
# @tier 2
# @sudo false
# @summary Restart LSP processes
set -uo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/../lib/maintain-common.sh"

# Shared discovery scopes by user and executable/script position, not argv mentions.
processes="$(lsp_processes)" || exit 1
declare -A signaled=()
killed=0
while read -r pid rss command; do
  [[ "$pid" =~ ^[0-9]+$ && "$rss" =~ ^[0-9]+$ ]] || continue
  log_info "signaling LSP pid=$pid"
  run_cmd kill -TERM "$pid" || exit 1
  signaled["$pid"]="$command"
  killed=$((killed + 1))
done <<< "$processes"

# Grace period then SIGKILL stragglers
if [[ $killed -gt 0 && "${DRY_RUN:-0}" != "1" ]]; then
  sleep 1
  processes="$(lsp_processes)" || exit 1
  while read -r pid rss command; do
    [[ "$pid" =~ ^[0-9]+$ && "$rss" =~ ^[0-9]+$ ]] || continue
    # Never widen escalation to newly started processes or changed commands.
    if [[ -n "${signaled[$pid]:-}" && "${signaled[$pid]}" == "$command" ]]; then
      run_cmd kill -KILL "$pid" || exit 1
    fi
  done <<< "$processes"
fi

if [[ $killed -eq 0 ]]; then
  log_info "no LSP processes found"
else
  log_ok "signaled $killed LSP process(es); Windsurf will respawn on demand"
fi
