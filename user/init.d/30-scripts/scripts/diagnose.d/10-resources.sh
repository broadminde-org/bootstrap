#!/usr/bin/env bash
set -uo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/../lib/maintain-common.sh"

load_avg="$(uptime 2>/dev/null | sed -E 's/.*load averages?: *//' || true)"
if [[ "$(uname -s)" == Darwin ]]; then
  memory="$(vm_stat 2>/dev/null | awk '
    /page size of/ {for (i=1;i<=NF;i++) if ($i=="of") page=$(i+1)}
    /Pages active:|Pages wired down:|Pages occupied by compressor:/ {gsub(/\./,"",$NF); used+=$NF}
    END {if (page) printf "%.0fMB active/wired/compressed", used*page/1048576}')"
  total="$(sysctl -n hw.memsize 2>/dev/null | awk '{printf "%.0fMB", $1/1048576}')"
  memory="${memory:-unavailable} / ${total:-unavailable}"
  inotify="not applicable on Darwin"
else
  memory="$(free -m 2>/dev/null | awk '/^Mem:/ {printf "%dMB / %dMB (%.0f%%)", $3, $2, $3*100/$2}' || true)"
  inotify="$(cat /proc/sys/fs/inotify/max_user_watches 2>/dev/null || true)"
fi
editor_procs="$(pgrep -f 'windsurf|codium-server|server-main\.js' 2>/dev/null | awk 'END {print NR}')"

log_info "Load avg:        ${load_avg:-unavailable}"
log_info "Memory:          ${memory:-unavailable}"
log_info "Inotify watches: ${inotify:-unavailable}"
log_info "Editor procs:    ${editor_procs:-0}"
