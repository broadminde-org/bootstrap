#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/../../../.." && pwd)"
scripts="$root/user/init.d/30-scripts/scripts"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/build-portability.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
mkdir -p "$scratch/bin" "$scratch/home" "$scratch/project with spaces/frontend/node_modules" "$scratch/project with spaces/backend"
project="$scratch/project with spaces"
if [[ "${1:-}" == --baseline ]]; then
  mkdir -p "$scratch/scripts/build.d" "$scratch/scripts/lib"
  for file in build build.d/common.sh build.d/10-frontend.sh build.d/15-swag.sh build.d/20-go-generate.sh build.d/30-binary.sh build.d/40-docker.sh lib/version.sh lib/retention.sh; do
    git -C "$root" show "HEAD:user/init.d/30-scripts/scripts/$file" > "$scratch/scripts/$file"
  done
  scripts="$scratch/scripts"
fi
cat > "$scratch/bin/tool" <<'EOF'
#!/usr/bin/env bash
[[ "${1:-}" != env ]] || exit 0
# FAIL_TOOL selects one tool (by symlink name) to fail; TOOL_RC sets the code.
if [[ -n "${FAIL_TOOL:-}" ]]; then
  [[ "$(basename "$0")" == "$FAIL_TOOL" ]] && exit "${TOOL_RC:-7}"
  exit 0
fi
exit "${TOOL_RC:-0}"
EOF
chmod +x "$scratch/bin/tool"
for tool in npm go swag docker; do ln -s tool "$scratch/bin/$tool"; done
touch "$project/frontend/package.json" "$project/backend/main.go" "$project/backend/go.mod" "$project/Dockerfile"
export HOME="$scratch/home" PATH="$scratch/bin:$PATH" NVM_DIR="$scratch/home/nvm"
export BUILD_HOOK_PROJECT_DIR="$project" BUILD_HOOK_APP=fixture BUILD_HOOK_DIST_DIR="$project/dist"
export BUILD_HOOK_SEMVER=1.0.0 BUILD_HOOK_GIT_SHA=fixture BUILD_HOOK_BUILD_NUM=1
export BUILD_HOOK_REGISTRY='' BUILD_HOOK_IMAGE_TAG=latest BUILD_HOOK_VERSION_TAG=v1.0.0-b1 BUILD_HOOK_PUSH_IMAGE=false
export BUILD_HOOK_LOG_FILE="$scratch/build.md" STEP_EVENTS_LOG="$scratch/events.jsonl"
for verbose in false true; do
  export BUILD_HOOK_VERBOSE="$verbose"
  for step in 10-frontend 15-swag 20-go-generate 30-binary 40-docker; do
    for rc in 0 7; do
      : > "$STEP_EVENTS_LOG"
      : > "$BUILD_HOOK_LOG_FILE"
      actual=0
      TOOL_RC="$rc" bash "$scripts/build.d/$step.sh" > "$scratch/output" 2>&1 || actual=$?
      if [[ "$rc" == 0 ]]; then [[ "$actual" == 0 ]]; else [[ "$actual" != 0 ]]; fi
      event=step_ok; [[ "$rc" == 0 ]] || event=step_fail
      jq -e -s --arg event "$event" 'any(.[]; .event == $event and (.ms | type == "number") and .ms >= 0)' "$STEP_EVENTS_LOG" >/dev/null
    done
  done
done
# Exercise the production entry point, not only its child scripts.
for rc in 0 7; do
  actual=0
  (cd "$project" && TOOL_RC="$rc" bash "$scripts/build" --no-docker) > "$scratch/output" 2>&1 || actual=$?
  if [[ "$rc" == 0 ]]; then [[ "$actual" == 0 ]]; else [[ "$actual" != 0 ]]; fi
done
# A generator failure must block the binary and docker steps: the runner must
# never build or push an image from stale generated code.
actual=0
(cd "$project" && FAIL_TOOL=go bash "$scripts/build" --no-push) > "$scratch/output" 2>&1 || actual=$?
[[ "$actual" != 0 ]]
events="$project/build-results/latest/build-events.jsonl"
jq -e -s 'any(.[]; .event == "step_fail" and .step == "20-go-generate")' "$events" >/dev/null
jq -e -s 'any(.[]; .event == "step_skip" and .step == "30-binary" and .reason == "code generation failed")' "$events" >/dev/null
jq -e -s 'any(.[]; .event == "step_skip" and .step == "40-docker" and .reason == "code generation failed")' "$events" >/dev/null
if jq -e -s 'any(.[]; .event == "step_ok" and .step == "40-docker")' "$events" >/dev/null; then
  printf 'FAIL: docker step ran after generator failure\n' >&2; exit 1
fi
grep -qF 'SKIPPED** — code generation failed' "$project/build-results/latest/build.md"
# A frontend-only project (no go.mod anywhere) skips generation and succeeds.
mkdir -p "$scratch/frontend-only/frontend/node_modules"
touch "$scratch/frontend-only/frontend/package.json"
(cd "$scratch/frontend-only" && bash "$scripts/build" --no-docker) > "$scratch/output" 2>&1
events="$scratch/frontend-only/build-results/latest/build-events.jsonl"
jq -e -s 'any(.[]; .event == "step_skip" and .step == "20-go-generate" and ((.err // "") | test("no go.mod")))' "$events" >/dev/null
printf 'PASS: five build steps, numeric events, both logging modes, build entry point, generator failure blocks docker, non-Go skip\n'
