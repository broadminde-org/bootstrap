#!/usr/bin/env bash
# Operator-run non-root offline checks. Never invokes live provisioners/services.
set -euo pipefail
[[ "$EUID" -ne 0 ]] || { echo "Run offline checks as an ordinary user, not root." >&2; exit 1; }
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
for dependency in bash uv node shellcheck; do
  command -v "$dependency" >/dev/null || { echo "Missing existing dependency: $dependency" >&2; exit 1; }
done
printf '%s\n' "Offline mock/configuration tests only; no actual adapter or network acceptance."
node --version
uv --version
shellcheck --version
for file in \
  "$ROOT/init.d/62-firewall-rule/run.sh" \
  "$ROOT/init.d/60-caddy/run.sh" \
  "$ROOT/init.d/60-caddy/stack/bin/caddy-route" \
  "$ROOT/user/init.d/30-scripts/scripts/dev" \
  "$ROOT/user/init.d/30-scripts/scripts/dev.d/50-vite.sh"; do
  bash -n "$file"
  shellcheck "$file"
done
uv run --no-project --offline --no-sync python3 -m unittest discover \
  -s "$ROOT/init.d/62-firewall-rule/tests" -v
uv run --no-project --offline --no-sync python3 -m unittest discover \
  -s "$ROOT/init.d/60-caddy/tests" -v
node --test "$ROOT/user/init.d/30-scripts/tests/dev-private-mode.test.cjs" \
  "$ROOT/user/init.d/30-scripts/tests/private-preflight.test.mjs" \
  "$ROOT/user/init.d/30-scripts/tests/private-dev-fixture.test.mjs"
printf '%s\n' "Offline checks finished. Actual Caddy adapter, staging and remote/lifecycle gates remain separate."
