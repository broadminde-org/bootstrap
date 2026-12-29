#!/usr/bin/env bash
set -euo pipefail

[[ $EUID -ne 0 ]] || { printf 'Run this test as non-root\n' >&2; exit 1; }
[[ -d "$HOME/.tmpdir" ]] || { printf 'Missing HOME/.tmpdir\n' >&2; exit 1; }
STEP="$(realpath -- "$(dirname "${BASH_SOURCE[0]}")/../scripts/maintain.d/85-playwright-cache.sh")"
scratch="$(mktemp -d "$HOME/.tmpdir/playwright-cache.XXXXXXXX")"
export RM_TRACE="$scratch/rm.trace"
mkdir -p "$scratch/bin" "$scratch/shared/opt/bootstrap/playwright" "$scratch/shared/opt/bootstrap/runtimes"
printf 'shared sentinel\n' > "$scratch/shared/opt/bootstrap/playwright/sentinel"
printf 'runtime sentinel\n' > "$scratch/shared/opt/bootstrap/runtimes/sentinel"
cat > "$scratch/bin/rm" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$RM_TRACE"
exit 0
STUB
chmod +x "$scratch/bin/rm"
export PATH="$scratch/bin:$PATH"

run_step() {
  : > "$RM_TRACE"
  HOME="$1" DRY_RUN="$2" bash "$STEP" > "$scratch/output" 2>&1
}
refuse() {
  if run_step "$1" 0; then
    printf 'Expected refusal: %s\n' "$1" >&2
    exit 1
  fi
  [[ ! -s "$RM_TRACE" ]]
  [[ "$(< "$scratch/output")" == *refusing* ]]
}

mkdir -p "$scratch/home/.cache/ms-playwright"
run_step "$scratch/home" 1
[[ ! -s "$RM_TRACE" ]]
[[ "$(< "$scratch/output")" == *'[dry-run] rm -rf -- '* ]]
[[ "$(< "$scratch/output")" == *'shared bootstrap wrappers need no user-cache restoration'* ]]
[[ "$(< "$scratch/output")" == *'Project-local browser installs may need'* ]]
# The stub leaves the directory intact, so the post-state check must fail.
if run_step "$scratch/home" 0; then exit 1; fi
expected="$(printf '%s\n' -rf -- "$scratch/home/.cache/ms-playwright")"
[[ "$(< "$RM_TRACE")" == "$expected" ]]

mkdir -p "$scratch/absent"
run_step "$scratch/absent" 0
[[ ! -s "$RM_TRACE" ]]
refuse /
refuse /opt/bootstrap
refuse relative/home
refuse "$scratch/home/.."
ln -s "$scratch/shared/opt/bootstrap" "$scratch/linked-home"
refuse "$scratch/linked-home"
mkdir -p "$scratch/cache-link"
ln -s "$scratch/shared/opt/bootstrap" "$scratch/cache-link/.cache"
refuse "$scratch/cache-link"
mkdir -p "$scratch/target-link/.cache"
ln -s "$scratch/shared/opt/bootstrap/playwright" "$scratch/target-link/.cache/ms-playwright"
refuse "$scratch/target-link"
ln -s "$scratch" "$scratch/ancestor-link"
refuse "$scratch/ancestor-link/home"
mkdir -p "$scratch/broken"
ln -s "$scratch/missing" "$scratch/broken/.cache"
refuse "$scratch/broken"
mkdir -p "$scratch/file"
printf 'not a directory\n' > "$scratch/file/.cache"
refuse "$scratch/file"
[[ "$(< "$scratch/shared/opt/bootstrap/playwright/sentinel")" == 'shared sentinel' ]]
[[ "$(< "$scratch/shared/opt/bootstrap/runtimes/sentinel")" == 'runtime sentinel' ]]
printf 'Playwright cache tests passed (non-root; stubbed rm; scratch: %s)\n' "$scratch"
