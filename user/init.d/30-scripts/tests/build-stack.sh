#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../../../.." && pwd)"
stack="$root/user/init.d/30-scripts/scripts/stack"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/stack-portability.XXXXXX")
scratch=$(cd "$scratch" && pwd -P)
trap 'rm -rf "$scratch"' EXIT
mkdir -p "$scratch/bin" "$scratch/project with spaces"
project="$scratch/project with spaces"
if [[ "${1:-}" == --baseline ]]; then
  git -C "$root" show HEAD:user/init.d/30-scripts/scripts/stack > "$scratch/stack"
  stack="$scratch/stack"
fi
touch "$project/compose.yml" "$project/docker-compose.dev.yml"
printf 'STACK_PROFILES=web, worker\n' > "$project/.env"
cat > "$scratch/bin/docker" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '<%s>' "$@" >> "$CALLS"; printf '\n' >> "$CALLS"
if [[ "$1" != compose ]]; then exit 0; fi
shift
while [[ "${1:-}" == -f || "${1:-}" == --profile ]]; do
  if [[ "$1" == -f ]]; then [[ -f "$2" ]] || exit 17; fi
  shift 2
done
case "${1:-} ${2:-}" in
  'config --profiles') [[ "${FAIL_CONFIG:-0}" == 0 ]] || exit 19; printf 'web\nworker\n' ;;
  'config --services') printf 'app\nworker\n' ;;
  'config --images') printf 'example.invalid/fixture:latest\n' ;;
  'config --format') printf '{"services":{}}\n' ;;
  'ps '*) printf 'Up (healthy)\n' ;;
esac
EOF
chmod +x "$scratch/bin/docker"
export PATH="$scratch/bin:$PATH" CALLS="$scratch/calls"
for command in status ps up start stop down logs log build pull update; do
  : > "$CALLS"
  (cd "$project" && bash "$stack" --dev "$command") > "$scratch/output" 2>&1
  grep -F "<-f><$project/compose.yml><-f><$project/docker-compose.dev.yml>" "$CALLS" >/dev/null
done
(cd "$project" && bash "$stack" update --force) > "$scratch/output" 2>&1
grep -F '<up><-d><--force-recreate><--remove-orphans><app><worker>' "$CALLS" >/dev/null
if (cd "$project" && FAIL_CONFIG=1 bash "$stack" down) > "$scratch/output" 2>&1; then
  printf 'FAIL: profile discovery failure was masked\n' >&2; exit 1
fi
printf 'PASS: every stack command, spaced paths, service arrays, profile failure\n'
