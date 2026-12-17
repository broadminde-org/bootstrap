#!/usr/bin/env bash
# Report RSS memory usage per language server.
set -uo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/../lib/maintain-common.sh"

LSP_NAMES=("gopls" "tsserver" "typescript-language-server" "svelte-language-server" "pyright" "jsonServerMain" "cssServerMain" "htmlServerMain" "markdownServerMain")
processes="$(lsp_processes)" || exit 1

for name in "${LSP_NAMES[@]}"; do
  # Scope ps to the current user — host-wide numbers would count other
  # users' language servers and misreport them as ours.
  mem_mb="$(awk -v pat="$name" '$0 ~ pat {s+=$2} END {printf "%.0f", s/1024}' <<< "$processes")"
  if [[ "$mem_mb" -gt 1024 ]]; then
    log_warn "$name: ${mem_mb} MB (high)"
  else
    log_info "$name: ${mem_mb} MB"
  fi
done
