#!/usr/bin/env bash
# Offline only: no real steps, provisioning, privilege escalation, or real HOME.
# Shell snippets are deliberately expanded by isolated child interpreters.
# shellcheck disable=SC2016
set -euo pipefail
if (( BASH_VERSINFO[0] < 4 || (BASH_VERSINFO[0] == 4 && BASH_VERSINFO[1] < 3) )); then
  printf 'Run this test with Bash 4.3 or newer.\n' >&2
  exit 2
fi
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
scratch="${CONFIG_TEST_SCRATCH:-${TMPDIR:-/tmp}}"
[[ -d "$scratch" ]] || { printf 'Scratch root does not exist: %s\n' "$scratch" >&2; exit 2; }
scratch="$(cd "$scratch" && pwd -P)"
tmp="$(mktemp -d "$scratch/config-admission.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/repo/init.d/lib" "$tmp/repo/user/init.d" "$tmp/home" "$tmp/bin" "$tmp/step"
export HOME="$tmp/home"
unset BOOTSTRAP_CONFIG_FILE BASH_ENV ENV
conf="$tmp/repo/init.d/lib/conf.sh"
if [[ "${1:-}" == --head ]]; then
  git -C "$repo" show HEAD:init.d/lib/conf.sh > "$conf"
else
  cp "$repo/init.d/lib/conf.sh" "$conf"
fi
cp "$repo/user/init.sh" "$tmp/repo/user/init.sh"
# Remove exactly the root privilege preflight, only in the synthetic copy.
awk '/^if \[\[ \$EUID -ne 0 \]\]; then$/ { dropping=1; next } dropping && /^fi$/ { dropping=0; next } !dropping { print }' "$repo/init.sh" > "$tmp/repo/init.sh"
passed=0 failed=0
output="$tmp/output.initial"
check() {
  local name="$1" expected="$2" needle="$3" status=0
  shift 3
  output="$tmp/output.$((passed + failed))"
  "$@" > "$output" 2>&1 || status=$?
  if [[ "$status" == "$expected" ]] && { [[ -z "$needle" ]] || /usr/bin/grep -Fq -- "$needle" "$output"; }; then
    printf 'PASS %s\n' "$name"
    passed=$((passed + 1))
  else
    printf 'FAIL %s (expected status %s, observed %s; text %s)\n' "$name" "$expected" "$status" "$needle"
    while IFS= read -r line; do printf '  %s\n' "$line"; done < "$output"
    failed=$((failed + 1))
  fi
}
probe() { "$BASH" -c 'set -euo pipefail; source "$1"; load_conf "$2"; eval "$3"' _ "$conf" "$tmp/config.yml" "$1"; }
cat > "$tmp/config.yml" <<'EOF'
capabilities: # section comment
  docker: "true" # enabled
  dev: 'false'
versions:
  go: '1.26' # trailing comment
  node: 24   # bare scalar
  python: ""
skills:
  agents: 'kilo # literal'
  empty: '' # explicit empty
caddy:
  zone: "example.invalid"
github:
  source_rw: 'false'
EOF
check 'normalized scalars, quotes, comments and empty strings' 0 '' probe '[[ $(get_pinned_version go) == 1.26 && $(get_pinned_version node) == 24 && $(get_pinned_version python fallback) == fallback && $(get_skills_conf agents) == "kilo # literal" && ${_SKILLS_CONF[empty]} == "" && $(get_caddy_conf zone) == example.invalid && $(get_github_conf source_rw) == false ]]; cap_enabled docker; ! cap_enabled dev; ! cap_enabled unlisted'
for value in TRUE yes null '"unterminated' '[true]' ''; do
  printf 'capabilities:\n  docker: %s\n' "$value" > "$tmp/config.yml"
  check "reject malformed boolean [$value]" 2 'malformed bootstrap configuration' probe ':'
done
printf 'capabilities:\n  docker: true\n  docker: false\n' > "$tmp/config.yml"
check 'duplicate key rejected' 2 'malformed bootstrap configuration' probe ':'
printf 'versions:\n  go: 24\nversions:\n  node: 24\n' > "$tmp/config.yml"
check 'duplicate section rejected' 2 'malformed bootstrap configuration' probe ':'
printf 'versions:\n  go: "unterminated\n' > "$tmp/config.yml"
check 'unterminated scalar rejected' 2 'malformed bootstrap configuration' probe ':'
for value in 'foo: bar' 'foo:' '# missing' '|literal' '>folded' '&anchor' '*alias' '!tag'; do
  printf 'versions:\n  go: %s\n' "$value" > "$tmp/config.yml"
  check "ambiguous plain scalar rejected [$value]" 2 'malformed bootstrap configuration' probe ':'
done
printf '  go: latest\n' > "$tmp/config.yml"
check 'orphan entry rejected' 2 'malformed bootstrap configuration' probe ':'
printf 'extras:\n    bad: value\n' > "$tmp/config.yml"
check 'malformed extra section rejected' 2 'malformed bootstrap configuration' probe ':'
rm "$tmp/config.yml"
check 'missing config disables capabilities and defaults versions' 0 'config file not found' probe '! cap_enabled docker; [[ $(get_pinned_version go) == latest ]]'
check 'absent requires admitted' 0 '' probe "step_requires_caps '$tmp/step'"
printf 'capabilities:\n  docker: true\n' > "$tmp/config.yml"
printf 'docker' > "$tmp/step/.requires"
check 'unterminated enabled requirement admitted' 0 '' probe "step_requires_caps '$tmp/step'"
printf 'unlisted' > "$tmp/step/.requires"
check 'unterminated unlisted requirement skipped' 1 '' probe "step_requires_caps '$tmp/step'"
printf 'unlisted\nbad name' > "$tmp/step/.requires"
check 'malformation after disabled requirement is admission error' 2 'malformed requirements' probe "step_requires_caps '$tmp/step'"
rm "$tmp/step/.requires"
mkdir "$tmp/step/.requires"
check 'nonregular requires rejected' 2 'unreadable requirements' probe "step_requires_caps '$tmp/step'"
rm -r "$tmp/step/.requires"
ln -s "$tmp/absent" "$tmp/step/.requires"
check 'dangling requires rejected' 2 'unreadable requirements' probe "step_requires_caps '$tmp/step'"
rm "$tmp/step/.requires"
printf '  docker  # comment\r\n\r\n# blank/comment\r\n' > "$tmp/step/.requires"
check 'requirements whitespace and CRLF normalized' 0 '' probe "step_requires_caps '$tmp/step'"
check 'parser read failure propagates without caching success' 2 'malformed bootstrap configuration' "$BASH" -c 'source "$1"; awk() { return 23; }; status=0; load_conf "$2" || status=$?; [[ $_CONF_LOADED == 0 ]] || exit 99; exit "$status"' _ "$conf" "$tmp/config.yml"
if [[ "$EUID" -ne 0 ]]; then
  chmod 000 "$tmp/step/.requires"
  check 'unreadable requirements rejected' 2 'unreadable requirements' probe "step_requires_caps '$tmp/step'"
  chmod 600 "$tmp/step/.requires"
  chmod 000 "$tmp/config.yml"
  check 'unreadable config rejected' 2 'not a readable regular file' probe ':'
  chmod 600 "$tmp/config.yml"
fi
rm "$tmp/config.yml"
mkdir "$tmp/config.yml"
check 'nonregular config rejected' 2 'not a readable regular file' probe ':'
rm -r "$tmp/config.yml"
ln -s "$tmp/absent" "$tmp/config.yml"
check 'dangling config rejected' 2 'not a readable regular file' probe ':'
rm "$tmp/config.yml"
printf 'capabilities:\n  docker: true\n' > "$tmp/repo/bootstrap.conf.yml"
printf 'capabilities:\n  docker: false\n' > "$tmp/repo/$(hostname).conf.yml"
check 'hostname override resolution' 0 '' "$BASH" -c 'source "$1"; load_conf "$(resolve_conf_file)"; ! cap_enabled docker' _ "$conf"
rm "$tmp/repo/$(hostname).conf.yml"
cat > "$tmp/bin/bash" <<'EOF'
#!/bin/sh
printf 'WRONG CHILD INTERPRETER\n' >&2
exit 91
EOF
chmod +x "$tmp/bin/bash"
for tier in root user; do
  if [[ "$tier" == root ]]; then runner="$tmp/repo/init.sh"; steps="$tmp/repo/init.d"; else runner="$tmp/repo/user/init.sh"; steps="$tmp/repo/user/init.d"; fi
  for name in 10-bad 20-skip 30-fail 40-success; do
    mkdir -p "$steps/$name"
    cat > "$steps/$name/run.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ "$HOME" == */config-admission.*/home ]] || exit 92
[[ "${BASH_VERSINFO[0]}" -ge 4 ]] || exit 93
printf 'SYNTHETIC %s\n' "${PWD##*/}"
[[ "${PWD##*/}" != 30-fail ]]
EOF
    cp "$steps/$name/run.sh" "$steps/$name/run.macos.sh"
  done
  printf 'unlisted\nbad name' > "$steps/10-bad/.requires"
  printf 'unlisted' > "$steps/20-skip/.requires"
  check "$tier collect-and-report and child interpreter" 1 '2 script(s) failed' env PATH="$tmp/bin:$PATH" "$BASH" "$runner"
  runner_output="$output"
  check "$tier continued after admission and execution failure" 0 'SYNTHETIC 40-success' /usr/bin/grep -F 'SYNTHETIC 40-success' "$output"
  check "$tier disabled step did not execute" 1 '' /usr/bin/grep -F 'SYNTHETIC 20-skip' "$runner_output"
  check "$tier admission error reported distinctly" 0 'capability admission error' /usr/bin/grep -F 'capability admission error' "$runner_output"
  cp "$steps/40-success/run.sh" "$steps/50-flat.sh"
  if [[ "$tier" == root && "$(uname -s)" == Darwin ]]; then
    check 'root Darwin flat step remains Linux-only' 0 'Linux-only step' "$BASH" "$runner" 50
  else
    check "$tier flat step supported child interpreter" 0 'SYNTHETIC' env PATH="$tmp/bin:$PATH" "$BASH" "$runner" 50
  fi
  printf 'capabilities:\n  docker: yes\n' > "$tmp/repo/bootstrap.conf.yml"
  check "$tier malformed config aborts before steps" 2 'malformed bootstrap configuration' "$BASH" "$runner"
  check "$tier malformed config ran no synthetic steps" 1 '' /usr/bin/grep -F 'SYNTHETIC' "$output"
  rm "$tmp/repo/bootstrap.conf.yml"
  check "$tier missing config runs ungated step" 0 'SYNTHETIC 40-success' "$BASH" "$runner" 40
  mkdir "$tmp/repo/bootstrap.conf.yml"
  check "$tier nonregular config is admission error, not missing" 2 'not a readable regular file' "$BASH" "$runner" 40
  rmdir "$tmp/repo/bootstrap.conf.yml"
  printf 'capabilities:\n  docker: true\n' > "$tmp/repo/bootstrap.conf.yml"
  mkdir "$tmp/repo/$(hostname).conf.yml"
  check "$tier nonregular hostname override must not fall back" 2 'not a readable regular file' "$BASH" "$runner" 40
  rmdir "$tmp/repo/$(hostname).conf.yml"
  if /bin/bash -c '(( BASH_VERSINFO[0] < 4 ))'; then
    check "$tier unsupported Bash early diagnostic" 2 'requires Bash 4.3 or newer' /bin/bash "$runner"
  fi
done
if /bin/bash -c '(( BASH_VERSINFO[0] < 4 ))'; then
  check 'library unsupported Bash diagnostic' 2 'requires Bash 4.3 or newer' /bin/bash -c 'source "$1"' _ "$conf"
fi
printf '%s passed; %s failed. Root runner is a copied nonprivileged fixture, not live qualification.\n' "$passed" "$failed"
[[ "$failed" == 0 ]]
