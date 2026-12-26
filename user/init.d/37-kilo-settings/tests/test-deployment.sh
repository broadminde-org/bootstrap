#!/usr/bin/env bash
set -euo pipefail

# LOCAL REGRESSION: exercises copies of the user runner and reverse wrapper in
# disposable non-root state, with a rejecting client stub and no
# installation/network. This is not live deployment or official-client
# permission qualification.
# Usage from any CWD: bash /path/to/37-kilo-settings/tests/test-deployment.sh
[[ $EUID -ne 0 ]] || { echo 'Run as a non-root user.' >&2; exit 1; }
STEP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO="$(cd "$STEP/../../.." && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
work="$scratch/repo"
mkdir -p "$work/user/init.d/lib" "$work/init.d/lib" "$scratch/bin"
cp "$REPO/user/init.sh" "$work/user/init.sh"
cp "$REPO/user/sync-kilo-context.sh" "$work/user/sync-kilo-context.sh"
cp "$REPO/user/init.d/lib/common.sh" "$work/user/init.d/lib/common.sh"
cp "$REPO/init.d/lib/conf.sh" "$work/init.d/lib/conf.sh"
cp "$REPO/example.bootstrap.conf.yml" "$work/example.bootstrap.conf.yml"
cp -R "$STEP" "$work/user/init.d/37-kilo-settings"
cat > "$work/bootstrap.conf.yml" <<'CONF'
capabilities:
  dev: false
CONF
# No nvm stub: the step must not require or invoke nvm or the client.
cat > "$scratch/bin/kilo" <<'KILO'
#!/usr/bin/env bash
set -euo pipefail
# Any client invocation is unexpected: record it and reject, so no client
# command can silently return.
: > "$KILO_TEST_UNEXPECTED_MARKER"
exit 2
KILO
chmod 0755 "$scratch/bin/kilo" "$work/user/init.sh" "$work/user/sync-kilo-context.sh"
export HOME="$scratch/home" PATH="$scratch/bin:$PATH"
unset BOOTSTRAP_CONFIG_FILE KILO_OPTIONAL_SKILLS
export KILO_TEST_UNEXPECTED_MARKER="$scratch/unexpected-client-command"
# Prevent Python module loading from writing bytecode into the source tree.
export PYTHONDONTWRITEBYTECODE=1
managed="$work/user/init.d/37-kilo-settings"
live="$HOME/.config/kilo"
state="$HOME/.local/state/bootstrap/kilo-context"
mkdir -p "$live/rules" "$HOME/.kilo/skills/user-extra/nested"
printf '%s\n' 'old legacy content' > "$live/rules/workspace-temp.md"
printf '%s\n' 'keep' > "$HOME/.kilo/skills/user-extra/nested/extra.md"
printf '%s\n' 'keep local rule' > "$live/rules/user-extra.md"

fail() { echo "FAIL: $1" >&2; exit 1; }
deploy() {
  # Deliberately retain the caller's unrelated CWD; runner resolves its own tree.
  "$work/user/init.sh" 37-kilo-settings > "$scratch/deploy.out" 2>&1
}

# Existing structural/selection preflight must still reject before any writes.
if HOME="$scratch/fresh-home" KILO_OPTIONAL_SKILLS=unknown-skill deploy; then
  fail 'invalid selection passed preflight'
fi
[[ ! -e "$scratch/fresh-home" && ! -e "$work/.kilocodeignore" ]] || fail 'preflight rejection created state'
[[ ! -e "$KILO_TEST_UNEXPECTED_MARKER" ]] || fail 'preflight invoked a client'

# Fresh normal deployment performs offline synchronization only; no client runs.
KILO_OPTIONAL_SKILLS=skill-creator deploy
[[ ! -e "$KILO_TEST_UNEXPECTED_MARKER" ]] || fail 'normal deployment invoked a client'
for agent in architect code-reviewer mapper; do
  cmp -s "$managed/_config/kilo/agents/$agent.md" "$live/agents/$agent.md" || fail 'corrected agent not deployed'
done
[[ -f "$HOME/.kilo/skills/skill-creator/SKILL.md" ]] || fail 'selected optional absent'
[[ -f "$live/rules/workspace-temp.md" ]] || fail 'unknown retirement removed'
[[ -f "$HOME/.kilo/skills/user-extra/nested/extra.md" ]] || fail 'nested extra removed'
[[ "$(stat -c %a "$state")" == 700 ]] || fail 'state directory not private'
# Fixture receipt through the production recorder, selected skill refresh and
# owned eligible retirement. These local receipts are not live-client evidence.
mkdir -p "$HOME/.config/user-tmpfiles.d"
printf '%s\n' 'old owned tmpfiles content' > "$HOME/.config/user-tmpfiles.d/kilo-agent-tmp.conf"
python3 - "$managed/context-files.py" "$state" "$live/rules/workspace-temp.md" "$HOME/.config/user-tmpfiles.d/kilo-agent-tmp.conf" <<'PY'
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("receipt_fixture", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
content = Path(sys.argv[3]).read_bytes()
module.record(Path(sys.argv[2]), "config/rules/workspace-temp.md", content, content)
assert module.receipt(Path(sys.argv[2]), "config/rules/workspace-temp.md")["content"] == module.digest(content)
content = Path(sys.argv[4]).read_bytes()
module.record(Path(sys.argv[2]), "tmpfiles/kilo-agent-tmp.conf", content, content)
PY
printf '%s\n' 'Pending selected refresh.' >> "$managed/_kilo/skills/skill-creator/SKILL.md"
printf '%s\n' 'Pending config refresh.' >> "$managed/_config/kilo/rules/execution-focus.md"
KILO_OPTIONAL_SKILLS=skill-creator deploy
cmp -s "$managed/_kilo/skills/skill-creator/SKILL.md" "$HOME/.kilo/skills/skill-creator/SKILL.md" || fail 'selected optional not refreshed'
cmp -s "$managed/_config/kilo/rules/execution-focus.md" "$live/rules/execution-focus.md" || fail 'config not refreshed'
[[ ! -e "$live/rules/workspace-temp.md" ]] || fail 'owned retirement fixture was not actually eligible'
[[ ! -e "$HOME/.config/user-tmpfiles.d/kilo-agent-tmp.conf" ]] || fail 'owned tmpfiles retirement fixture was not actually eligible'
printf '%s\n' 'old legacy content' > "$live/rules/workspace-temp.md"
optional_before="$(sha256sum "$HOME/.kilo/skills/skill-creator/SKILL.md")"
printf '%s\n' 'new canonical optional body' >> "$managed/_kilo/skills/skill-creator/SKILL.md"
deploy
[[ "$(sha256sum "$HOME/.kilo/skills/skill-creator/SKILL.md")" == "$optional_before" ]] || fail 'deselected optional refreshed'

key='config/rules/execution-focus.md'
source="$managed/_config/kilo/rules/execution-focus.md"
target="$live/rules/execution-focus.md"
printf '%s\n' 'Reviewed non-sensitive local sentence.' >> "$target"
source_before="$(sha256sum "$source")"
"$work/user/sync-kilo-context.sh" > "$scratch/preview.out"
[[ "$(sha256sum "$source")" == "$source_before" ]] || fail 'preview changed source'
receipt_id="$(printf '%s' "$key" | sha256sum)"
receipt_id="${receipt_id%% *}"
receipt_before="$(sha256sum "$state/$receipt_id.json")"
"$work/user/sync-kilo-context.sh" --apply "$key" > "$scratch/import.out"
cmp -s "$source" "$target" || fail 'selected import did not converge'
[[ "$(sha256sum "$state/$receipt_id.json")" == "$receipt_before" ]] || fail 'import advanced deployment identity'
"$work/user/sync-kilo-context.sh" --apply "$key" > "$scratch/import-again.out"
printf '%s\n' 'Another local sentence.' >> "$target"
if "$work/user/sync-kilo-context.sh" --apply "$key" > "$scratch/stale.out" 2>&1; then
  fail 'stale baseline imported another change'
fi

# A changed JSONC migrates offline with no client invocation; earlier file
# deployment and receipts are retained, and repeated runs are idempotent.
printf '%s\n' 'Next canonical baseline.' >> "$source"
cp "$managed/tests/fixtures/no-instructions.jsonc" "$live/kilo.jsonc"
chmod 0640 "$live/kilo.jsonc"
json_before="$(sha256sum "$live/kilo.jsonc")"
deploy
[[ ! -e "$KILO_TEST_UNEXPECTED_MARKER" ]] || fail 'changed deployment invoked a client'
[[ "$(stat -c %a "$live/kilo.jsonc")" == 640 ]] || fail 'JSONC migration did not preserve mode'
[[ "$(sha256sum "$live/kilo.jsonc")" != "$json_before" ]] || fail 'changed JSONC was not migrated'
cmp -s "$source" "$target" || fail 'managed config file not refreshed'
grep -Fq 'structural checks passed (not effective-client validation)' "$scratch/deploy.out" || fail 'structural-only migration diagnostic missing'
if grep -Eq 'client startup|effective configuration' "$scratch/deploy.out"; then fail 'effective-client validation language returned'; fi
deploy
[[ "$(sha256sum "$state/$receipt_id.json")" != "$receipt_before" ]] || fail 'earlier successful receipt not advanced'
deploy
[[ -f "$live/rules/user-extra.md" ]] || fail 'user rule extra removed'
[[ ! -e "$KILO_TEST_UNEXPECTED_MARKER" ]] || fail 'deployment invoked a client'
echo 'PASS: isolated deployment/import convergence and offline JSONC migration with no client invocation (not enforcement)'
