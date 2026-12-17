#!/usr/bin/env bash
# Offline deployment only; all production inputs are copied without patching.
# Stub expressions intentionally expand only in the child shell.
# shellcheck disable=SC2016
set -euo pipefail
if (( BASH_VERSINFO[0] < 4 || (BASH_VERSINFO[0] == 4 && BASH_VERSINFO[1] < 3) )); then
  printf 'Run with Bash 4.3 or newer.\n' >&2
  exit 2
fi
[[ $EUID -ne 0 ]] || { printf 'Must run as a non-root user.\n' >&2; exit 2; }
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
scratch=/var/folders/mz/w57708bj7d3d8z51ygq1dxx80000gn/T/kilo
[[ -d "$scratch" && ! -L "$scratch" ]] || exit 2
scratch="$(cd "$scratch" && pwd -P)"
tmp="$(mktemp -d "$scratch/helper-deployment.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
real_bash="$BASH"
mkdir -p "$tmp/repo/init.d/lib" "$tmp/repo/user/init.d" "$tmp/home" "$tmp/bin" "$tmp/project with spaces"
home="$(cd "$tmp/home" && pwd -P)"
[[ "$home" == "$scratch"/helper-deployment.*/home ]] || exit 2

# A closed tool PATH cannot fall through to host installers or service clients.
for tool in awk basename cat chmod cmp cp cut date dirname env find grep head hostname id ln mkdir mktemp mv readlink realpath rm sed sh sort stat tail touch tr uname xargs shasum; do
  tool_path="$(command -v "$tool" || true)"
  [[ -n "$tool_path" ]] || { printf 'Missing test tool: %s\n' "$tool" >&2; exit 2; }
  ln -s "$tool_path" "$tmp/bin/$tool"
done
printf '#!/bin/sh\nprintf "bash %%s\\n" "$*" >> "$TEST_TRACE"\nexec "%s" "$@"\n' "$real_bash" > "$tmp/bin/bash"
printf '#!/bin/sh\nprintf "unexpected uv invocation\\n" >&2\nexit 97\n' > "$tmp/bin/uv"
printf '#!/bin/sh\nprintf "docker %%s\\n" "$*" >> "$TEST_TRACE"\ncase "$*" in\n  "compose -f $TEST_PROJECT/docker-compose.yml ps --format "*) printf "fixture stopped\\n" ;;\n  *) printf "unexpected docker invocation\\n" >&2; exit 98 ;;\nesac\n' > "$tmp/bin/docker"
for tool in curl sudo systemctl launchctl brew npm npx go air pm2 docker-compose; do
  printf '#!/bin/sh\nprintf "forbidden tool invocation: %%s\\n" "$0" >> "$TEST_TRACE"\nexit 99\n' > "$tmp/bin/$tool"
done
chmod +x "$tmp/bin/"*

manifest() {
  local root="$1" file mode
  while IFS= read -r file; do
    if [[ $(uname) == Darwin ]]; then mode="$(stat -f '%Lp' "$file")"; else mode="$(stat -c '%a' "$file")"; fi
    printf '%s %s ' "${file#"$root"/}" "$mode"
    if [[ -L "$file" ]]; then readlink "$file"; elif [[ -f "$file" ]]; then shasum -a 256 < "$file"; else printf 'directory\n'; fi
  done < <(find "$root" -mindepth 1 -print | sort)
}
inputs() {
  shasum -a 256 "$repo/user/init.sh" "$repo/init.d/lib/conf.sh"
  manifest "$repo/user/init.d/lib"
  manifest "$repo/user/init.d/30-scripts"
}
inputs > "$tmp/source.before"
cp "$repo/user/init.sh" "$tmp/repo/user/init.sh"
cp "$repo/init.d/lib/conf.sh" "$tmp/repo/init.d/lib/conf.sh"
cp -R "$repo/user/init.d/lib" "$tmp/repo/user/init.d/lib"
cp -R "$repo/user/init.d/30-scripts" "$tmp/repo/user/init.d/30-scripts"
# No host .env or host configuration enters the minimal repository.
step="$tmp/repo/user/init.d/30-scripts"
mkdir -p "$home/scripts/local-extra" "$home/.local/bin" "$home/.kilo/skills/local-extra"
printf 'user script\n' > "$home/scripts/local-extra/keep"
printf 'user runner\n' > "$home/.local/bin/local-extra"
printf 'user skill\n' > "$home/.kilo/skills/local-extra/keep"
chmod 640 "$home/scripts/local-extra/keep" "$home/.kilo/skills/local-extra/keep"
chmod 750 "$home/.local/bin/local-extra"
printf 'services: {}\n' > "$tmp/project with spaces/docker-compose.yml"
touch "$tmp/project with spaces/Dockerfile"
mkdir "$tmp/project with spaces/dist"
printf 'fixture\n' > "$tmp/project with spaces/dist/keep"
run() {
  env -i HOME="$home" PATH="$tmp/bin" TMPDIR="$tmp" TEST_TRACE="$tmp/trace" TEST_PROJECT="$tmp/project with spaces" "$@"
}
deploy() { run "$real_bash" "$tmp/repo/user/init.sh" 30-scripts; }
check() { "$@" || { printf 'FAIL %s\n' "$*" >&2; exit 1; }; }
deploy > "$tmp/deploy.first" 2>&1 || { cat "$tmp/deploy.first"; exit 1; }
for name in dev build stack; do
  check test -x "$home/.local/bin/$name"
  check cmp "$step/script-runners/$name" "$home/.local/bin/$name"
  check cmp "$step/scripts/$name" "$home/scripts/$name"
done
printf 'PASS production selector installs dev/build/stack wrappers\n'
manifest "$home" > "$tmp/home.first"
deploy > "$tmp/deploy.second" 2>&1 || { cat "$tmp/deploy.second"; exit 1; }
manifest "$home" > "$tmp/home.second"
check cmp "$tmp/home.first" "$tmp/home.second"
check grep -Fxq 'user script' "$home/scripts/local-extra/keep"
check grep -Fxq 'user runner' "$home/.local/bin/local-extra"
check grep -Fxq 'user skill' "$home/.kilo/skills/local-extra/keep"
printf 'PASS second deployment preserves all bytes/modes and destination-only extras\n'

cd "$tmp/project with spaces"
run "$home/.local/bin/build" --help > "$tmp/build.help"
check grep -Fq 'Usage: build' "$tmp/build.help"
run "$home/.local/bin/build" clean --dry-run > "$tmp/build.clean"
check grep -Fq 'Cleaning build artifacts' "$tmp/build.clean"
check grep -Fq 'would remove:' "$tmp/build.clean"
check grep -Fxq 'fixture' "$tmp/project with spaces/dist/keep"
run "$home/.local/bin/dev" > "$tmp/dev.status"
check grep -Fq 'dev environment' "$tmp/dev.status"
run "$home/.local/bin/stack" --help > "$tmp/stack.help"
check grep -Fq 'Usage: stack' "$tmp/stack.help"
run "$home/.local/bin/stack" status > "$tmp/stack.status"
check grep -Fq 'fixture stopped' "$tmp/stack.status"
for name in dev build stack; do
  check grep -Fq "bash $home/scripts/$name" "$tmp/trace"
done
check test -z "$(grep -E 'forbidden|unexpected' "$tmp/trace" || true)"
printf 'PASS deployed wrappers execute real deployed help/status/offline clean with stubs\n'

# Update an existing managed file in the copied source, not the working tree.
printf '\n# isolated deployment update fixture\n' >> "$step/scripts/build"
deploy > "$tmp/deploy.update" 2>&1 || { cat "$tmp/deploy.update"; exit 1; }
check cmp "$step/scripts/build" "$home/scripts/build"
check grep -Fq 'isolated deployment update fixture' "$home/scripts/build"
check grep -Fxq 'user script' "$home/scripts/local-extra/keep"
manifest "$home" > "$tmp/home.updated"
deploy > "$tmp/deploy.updated-again" 2>&1 || { cat "$tmp/deploy.updated-again"; exit 1; }
manifest "$home" > "$tmp/home.updated-again"
check cmp "$tmp/home.updated" "$tmp/home.updated-again"
printf 'PASS present managed update syncs and subsequent deployment is unchanged\n'
for path in .config .ssh .docker .npm .cache .local/share .env; do
  check test ! -e "$home/$path"
done
while IFS= read -r entry; do
  case "${entry#"$home"/}" in scripts|scripts/*|.local|.local/bin|.local/bin/*|.kilo|.kilo/skills|.kilo/skills/*) ;; *) printf 'Unexpected HOME destination: %s\n' "$entry" >&2; exit 1 ;; esac
done < <(find "$home" -mindepth 1 -print)
printf 'PASS HOME contains only scripts, runners, skills; no config/service installation\n'
inputs > "$tmp/source.after"
if ! cmp -s "$tmp/source.before" "$tmp/source.after"; then
  printf 'INVALIDATED: production inputs changed during this test; rerun current source.\n' >&2
  exit 3
fi
printf 'PASS source unchanged during test (later source changes invalidate this receipt)\n'
printf 'Production input manifest SHA256: '
shasum -a 256 < "$tmp/source.before"
