#!/usr/bin/env bash
# shellcheck disable=SC2016 # Stub expressions expand when the stub runs.
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd -P)"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/caddy-recovery.XXXXXX")"
scratch="$(cd "$scratch" && pwd -P)"
trap 'rm -rf "$scratch"' EXIT
export HOME="$scratch/home" TEST_ROOT="$scratch"
mkdir -p "$HOME" "$scratch/60-caddy" "$scratch/lib" "$scratch/bin"
cp "${CADDY_RUN_SOURCE:-$repo/user/init.d/60-caddy/run.sh}" "$scratch/60-caddy/run.sh"
cp -R "$repo/user/init.d/60-caddy/stack" "$scratch/60-caddy/stack"
# All runtime operations are stubs; only synthetic HOME is ever deployed.
printf '%s\n' 'set -euo pipefail' 'sync_dir_preserve() { :; }' 'cap_enabled() { return 1; }' 'get_caddy_conf() { printf ""; }' > "$scratch/lib/common.sh"
printf '%s\n' '#!/usr/bin/env bash' 'cat' > "$scratch/bin/envsubst"
printf '%s\n' '#!/usr/bin/env bash' 'printf "%s\n" "$*" >> "$TEST_ROOT/route.log"' '[[ "$1" != reconcile || ! -f "$TEST_ROOT/fail-reconcile" ]]' > "$scratch/60-caddy/stack/bin/caddy-route"
printf '%s\n' '#!/usr/bin/env bash' 'printf "%s\n" "$*" >> "$TEST_ROOT/docker.log"' 'case "$*" in' '"ps "*) [[ -f "$TEST_ROOT/running" ]] && printf "synthetic\n"; exit 0;;' '"inspect "*) printf "healthy\n";;' '"compose build") [[ ! -f "$TEST_ROOT/fail-build" ]];;' '"compose up "*) [[ ! -f "$TEST_ROOT/fail-recreate" ]];;' 'esac' > "$scratch/bin/docker"
chmod +x "$scratch/bin/"* "$scratch/60-caddy/stack/bin/caddy-route"
export PATH="$scratch/bin:$PATH"
run() { bash "$scratch/60-caddy/run.sh" > "$scratch/output" 2>&1; }
pending="$HOME/infra/caddy/.pending-image_changed"
touch "$scratch/running" "$scratch/fail-build"
if run; then exit 1; fi
[[ -f "$pending" ]]
rm "$scratch/fail-build"
touch "$scratch/fail-recreate"
if run; then exit 1; fi
[[ -f "$pending" ]]
rm "$scratch/fail-recreate"
touch "$scratch/fail-reconcile"
if run; then exit 1; fi
[[ -f "$pending" ]]
rm "$scratch/fail-reconcile" "$scratch/running"
: > "$scratch/docker.log"
run
[[ -f "$pending" ]]
if grep -q '^compose up ' "$scratch/docker.log"; then exit 1; fi
touch "$scratch/running"
run
[[ ! -e "$pending" ]]
: > "$scratch/docker.log"
: > "$scratch/route.log"
run
if grep -Eq '^compose (build|up)' "$scratch/docker.log" || grep -q '^reconcile' "$scratch/route.log"; then exit 1; fi
[[ "$(stat -f '%Lp' "$HOME/infra/caddy/acmedns.json" 2>/dev/null || stat -c '%a' "$HOME/infra/caddy/acmedns.json")" == 600 ]]
printf 'PASS: failed build/recreate/reconcile unchanged reruns, stopped preservation, convergence, private seed\n'
# F8: a stopped caddy must not rebuild an unchanged image on every run.
rm "$scratch/running"
printf '\n# synthetic image change\n' >> "$scratch/60-caddy/stack/Dockerfile"
: > "$scratch/docker.log"
run
[[ -f "$pending" ]]
grep -q '^compose build' "$scratch/docker.log" || exit 1
grep -q '^compose run ' "$scratch/docker.log" || exit 1
[[ -f "$HOME/infra/caddy/.built-image.sha256" ]]
grep -q 'NOT started' "$scratch/output" || exit 1
printf 'PASS: stopped run with Dockerfile change builds once and records .built-image.sha256\n'
: > "$scratch/docker.log"
run
[[ -f "$pending" ]]
if grep -Eq '^compose (build|run)' "$scratch/docker.log"; then exit 1; fi
grep -q 'NOT started' "$scratch/output" || exit 1
printf 'PASS: stopped rerun with unchanged Dockerfile skips build and autosave wipe\n'
touch "$scratch/running"
: > "$scratch/route.log"
run
[[ ! -e "$pending" ]]
grep -q '^compose up ' "$scratch/docker.log" || exit 1
grep -q '^reconcile' "$scratch/route.log" || exit 1
printf 'PASS: running run recreates, reconciles, and clears pending markers\n'
printf '\n# second synthetic image change\n' >> "$scratch/60-caddy/stack/Dockerfile"
: > "$scratch/docker.log"
run
grep -q '^compose build' "$scratch/docker.log" || exit 1
printf 'PASS: renewed Dockerfile change rebuilds on hash mismatch\n'
rm "$HOME/infra/caddy/.built-image.sha256"
ln -s "$HOME/infra/caddy/Dockerfile" "$HOME/infra/caddy/.built-image.sha256"
if run; then exit 1; fi
rm "$HOME/infra/caddy/.built-image.sha256"
run
printf 'PASS: symlinked .built-image.sha256 fails loudly\n'
printf '\n# synthetic config update\n' >> "$scratch/60-caddy/stack/Caddyfile.tmpl"
touch "$scratch/fail-reconcile"
if run; then exit 1; fi
[[ -f "$HOME/infra/caddy/.pending-config_changed" ]]
rm "$scratch/fail-reconcile"
: > "$scratch/docker.log"
run
[[ ! -e "$HOME/infra/caddy/.pending-config_changed" ]]
if grep -Eq '^compose (build|up)' "$scratch/docker.log"; then exit 1; fi
printf 'PASS: config-only unchanged recovery without build or recreate\n'
export STACK_DIR="$scratch/credentials"
mkdir -p "$STACK_DIR"
printf '%s\n' '#!/usr/bin/env bash' 'printf "called\n" >> "$TEST_ROOT/curl.log"' 'printf '\''{"username":"fixture","password":"synthetic","fulldomain":"fixture.invalid","subdomain":"fixture"}\n'\''' > "$scratch/bin/curl"
chmod +x "$scratch/bin/curl"
register() { bash "$repo/user/init.d/60-caddy/stack/bin/acmedns-register" > "$scratch/register-output" 2>&1; }
umask 022
register
[[ "$(stat -f '%Lp' "$STACK_DIR/acmedns.json" 2>/dev/null || stat -c '%a' "$STACK_DIR/acmedns.json")" == 600 ]]
cp "$STACK_DIR/acmedns.json" "$scratch/saved.json"
: > "$scratch/curl.log"
register
cmp "$STACK_DIR/acmedns.json" "$scratch/saved.json"
[[ ! -s "$scratch/curl.log" ]]
rm "$STACK_DIR/acmedns.json"
ln -s "$scratch/saved.json" "$STACK_DIR/acmedns.json"
if register; then exit 1; fi
[[ ! -s "$scratch/curl.log" ]]
cmp "$scratch/saved.json" "$STACK_DIR/acmedns.json"
rm "$STACK_DIR/acmedns.json"
printf 'invalid\n' > "$STACK_DIR/acmedns.json"
if register; then exit 1; fi
[[ ! -s "$scratch/curl.log" ]]
printf 'PASS: private registration, existing credential preservation, symlink and invalid-file rejection\n'
