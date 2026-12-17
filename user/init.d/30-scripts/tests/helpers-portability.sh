#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../../../.." && pwd)"
source_scripts="$root/user/init.d/30-scripts/scripts"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/helpers-portability.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
mkdir -p "$scratch/scripts/maintain.d" "$scratch/scripts/diagnose.d" "$scratch/scripts/lib" "$scratch/bin" "$scratch/home" "$scratch/project with spaces/.dev/pm2/logs"
for file in maintain.d/72-pm2-logs.sh maintain.d/75-apt-cleanup.sh maintain.d/80-page-cache.sh maintain.d/85-playwright-cache.sh diagnose.d/10-resources.sh; do
  if [[ "${1:-}" == --baseline ]]; then
    git -C "$root" show "HEAD:user/init.d/30-scripts/scripts/$file" > "$scratch/scripts/$file"
  else
    cp "$source_scripts/$file" "$scratch/scripts/$file"
  fi
done
# Isolate wrappers from host authority; production child scripts remain unchanged.
cat > "$scratch/scripts/lib/maintain-common.sh" <<'EOF'
REAL_HOME="$HOME"
log_info() { printf '%s\n' "$*"; }
log_ok() { printf '%s\n' "$*"; }
log_skip() { printf 'skip: %s\n' "$*"; }
log_warn() { printf '%s\n' "$*"; }
log_err() { printf '%s\n' "$*" >&2; }
human_size() { printf 'fixture\n'; }
project_paths() { printf '%s\n' "$PROJECT"; }
require_cmd() { [[ "$1" == pm2 && "${HAS_PM2:-0}" == 1 ]]; }
run_cmd() { [[ "${DRY_RUN:-0}" != 1 ]] || return 0; "$@"; }
user_run() { run_cmd "$@"; }
sudo_run() { printf 'forbidden wrapper\n' >> "$WRAPPERS"; return 23; }
EOF
cat > "$scratch/bin/uname" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "${TEST_OS:-Darwin}"
EOF
cat > "$scratch/bin/pm2" <<'EOF'
#!/usr/bin/env bash
exit 27
EOF
cat > "$scratch/bin/truncate" <<'EOF'
#!/usr/bin/env bash
exit 127
EOF
cat > "$scratch/bin/vm_stat" <<'EOF'
#!/usr/bin/env bash
printf 'Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages active: 64.\nPages wired down: 64.\nPages occupied by compressor: 64.\n'
EOF
cat > "$scratch/bin/sysctl" <<'EOF'
#!/usr/bin/env bash
printf '1073741824\n'
EOF
cat > "$scratch/bin/uptime" <<'EOF'
#!/usr/bin/env bash
printf '23:00 up 1 day, load averages: 1.00 2.00 3.00\n'
EOF
cat > "$scratch/bin/pgrep" <<'EOF'
#!/usr/bin/env bash
[[ "$1" == -f ]] || exit 2
printf '101\n102\n'
EOF
chmod +x "$scratch/bin/"*
export PATH="$scratch/bin:$PATH" HOME="$scratch/home" PROJECT="$scratch/project with spaces" WRAPPERS="$scratch/wrappers"
if [[ "${HELPERS_CASE:-all}" == all || "${HELPERS_CASE:-}" == gates ]]; then
for step in 75-apt-cleanup 80-page-cache; do
  bash "$scratch/scripts/maintain.d/$step.sh" > "$scratch/output" 2>&1
  grep -F 'Linux-only' "$scratch/output" >/dev/null
  [[ ! -e "$WRAPPERS" ]]
  if TEST_OS=Linux bash "$scratch/scripts/maintain.d/$step.sh" > "$scratch/output" 2>&1; then
    printf 'FAIL: wrapper failure masked\n' >&2; exit 1
  fi
  rm -f "$WRAPPERS"
done
fi
if [[ "${HELPERS_CASE:-all}" == all || "${HELPERS_CASE:-}" == pm2 ]]; then
logs="$PROJECT/.dev/pm2/logs"
printf 'log\n' > "$logs/app output.log"
printf 'preserve\n' > "$logs/unrelated.txt"
mkdir -p "$logs/nested"
printf 'preserve\n' > "$logs/nested/app.log"
bash "$scratch/scripts/maintain.d/72-pm2-logs.sh" > "$scratch/output" 2>&1
[[ ! -s "$logs/app output.log" && -s "$logs/unrelated.txt" && -s "$logs/nested/app.log" ]]
printf 'log\n' > "$logs/app output.log"
DRY_RUN=1 bash "$scratch/scripts/maintain.d/72-pm2-logs.sh" > "$scratch/output" 2>&1
[[ -s "$logs/app output.log" ]]
if HAS_PM2=1 bash "$scratch/scripts/maintain.d/72-pm2-logs.sh" > "$scratch/output" 2>&1; then
  printf 'FAIL: PM2 failure masked\n' >&2; exit 1
fi
fi
if [[ "${HELPERS_CASE:-all}" == all || "${HELPERS_CASE:-}" == cache ]]; then
mkdir -p "$HOME/Library/Caches/ms-playwright" "$HOME/.cache/ms-playwright"
DRY_RUN=1 bash "$scratch/scripts/maintain.d/85-playwright-cache.sh" > "$scratch/output" 2>&1
grep -F "$HOME/Library/Caches/ms-playwright" "$scratch/output" >/dev/null
bash "$scratch/scripts/maintain.d/85-playwright-cache.sh" > "$scratch/output" 2>&1
[[ ! -d "$HOME/Library/Caches/ms-playwright" && -d "$HOME/.cache/ms-playwright" ]]
fi
if [[ "${HELPERS_CASE:-all}" == all || "${HELPERS_CASE:-}" == resources ]]; then
bash "$scratch/scripts/diagnose.d/10-resources.sh" > "$scratch/output" 2>&1
grep -F '1.00 2.00 3.00' "$scratch/output" >/dev/null
grep -F '3MB active/wired/compressed / 1024MB' "$scratch/output" >/dev/null
grep -F 'not applicable on Darwin' "$scratch/output" >/dev/null
grep -F 'Editor procs:    2' "$scratch/output" >/dev/null
fi
printf 'PASS: Darwin gates, PM2 fallback/failure/dry-run, cache location, resource output\n'
