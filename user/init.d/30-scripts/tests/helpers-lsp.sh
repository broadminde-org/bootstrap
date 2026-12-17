#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../../../.." && pwd)"
scripts="$root/user/init.d/30-scripts/scripts"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/lsp-portability.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
mkdir -p "$scratch/bin" "$scratch/home"
if [[ "${1:-}" == --baseline ]]; then
  mkdir -p "$scratch/scripts/maintain.d" "$scratch/scripts/diagnose.d" "$scratch/scripts/lib"
  for file in maintain.d/20-lsp-restart.sh diagnose.d/20-lsp-memory.sh lib/maintain-common.sh lib/env.sh; do
    git -C "$root" show "HEAD:user/init.d/30-scripts/scripts/$file" > "$scratch/scripts/$file"
  done
  scripts="$scratch/scripts"
fi
cat > "$scratch/bin/pgrep" <<'EOF'
#!/usr/bin/env bash
# BSD pgrep does not support Linux's -a output format.
exit 2
EOF
chmod +x "$scratch/bin/pgrep"
cat > "$scratch/bin/ps" <<'EOF'
#!/usr/bin/env bash
[[ "$*" == *'-u '* ]] || exit 31
[[ "$*" != *'-e'* ]] || exit 32
[[ "${FAIL_PS:-0}" == 0 ]] || exit 33
if [[ "${ESCALATE:-0}" == 1 ]]; then
  if [[ -e "$COUNTER" ]]; then
    printf '102 4096 /opt/homebrew/bin/node /extensions/typescript/lib/tsserver.js --changed\n103 1024 /opt/homebrew/bin/node /extensions/json/server/jsonServerMain.js --node-ipc\n108 2048 /opt/homebrew/bin/gopls serve\n'
    exit 0
  fi
  : > "$COUNTER"
fi
cat <<'ROWS'
101 2048 /opt/homebrew/bin/gopls serve
102 4096 /opt/homebrew/bin/node /extensions/typescript/lib/tsserver.js --stdio
103 1024 /opt/homebrew/bin/node /extensions/json/server/jsonServerMain.js --node-ipc
104 8192 /opt/homebrew/bin/node /tmp/unrelated.js --mention /opt/homebrew/bin/gopls
105 8192 /bin/bash -c echo /opt/homebrew/bin/gopls
106 8192 /bin/echo /extensions/typescript/lib/tsserver.js
107 8192 /opt/homebrew/bin/not-gopls serve
109 8192 /opt/homebrew/bin/node /tmp/unrelatedServerMain.js
110 2048 /opt/homebrew/bin/node --max-old-space-size=3072 /extensions/css/server/cssServerMain.js --node-ipc
111 1024 /opt/homebrew/bin/node --require /tmp/preload.js /extensions/html/server/htmlServerMain.js
112 8192 /opt/homebrew/bin/node --eval tsserver.js
ROWS
EOF
chmod +x "$scratch/bin/ps"
export HOME="$scratch/home" PATH="$scratch/bin:$PATH" DRY_RUN=1
bash "$scripts/maintain.d/20-lsp-restart.sh" > "$scratch/restart" 2>&1
for pid in 101 102 103 110 111; do grep -F "kill -TERM $pid" "$scratch/restart" >/dev/null; done
for pid in 104 105 106 107 109 112; do
  if grep -F "pid=$pid" "$scratch/restart" >/dev/null; then exit 1; fi
done
bash "$scripts/diagnose.d/20-lsp-memory.sh" > "$scratch/memory" 2>&1
grep -F 'gopls: 2 MB' "$scratch/memory" >/dev/null
grep -F 'tsserver: 4 MB' "$scratch/memory" >/dev/null
grep -F 'jsonServerMain: 1 MB' "$scratch/memory" >/dev/null
if FAIL_PS=1 bash "$scripts/maintain.d/20-lsp-restart.sh" > "$scratch/failure" 2>&1; then exit 1; fi
if FAIL_PS=1 bash "$scripts/diagnose.d/20-lsp-memory.sh" > "$scratch/failure" 2>&1; then exit 1; fi
# Exported functions intercept every signal and delay; no host PID is touched.
kill() { printf '%s\n' "$*" >> "$SIGNALS"; }
sleep() { :; }
export -f kill sleep
export SIGNALS="$scratch/signals" COUNTER="$scratch/counter"
DRY_RUN=0 ESCALATE=1 bash "$scripts/maintain.d/20-lsp-restart.sh" > "$scratch/escalation" 2>&1
grep -Fx -- '-KILL 103' "$SIGNALS" >/dev/null
[[ "$(grep -c -- '-KILL' "$SIGNALS")" == 1 ]]
printf 'PASS: shared LSP discovery, unrelated argv excluded, RSS, discovery failure\n'
