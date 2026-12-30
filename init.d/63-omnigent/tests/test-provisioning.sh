#!/usr/bin/env bash
set -euo pipefail
[[ "$EUID" != 0 ]] || { echo 'Run as non-root.' >&2; exit 1; }
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
[[ -d "$HOME/.tmpdir" ]] || { echo 'Provision ~/.tmpdir first.' >&2; exit 1; }
export TMPDIR="$HOME/.tmpdir" PYTHONDONTWRITEBYTECODE=1
python="$HOME/.local/share/uv/tools/omnigent/bin/python"
[[ -x "$python" ]] || { echo 'Existing Omnigent interpreter required; no installation attempted.' >&2; exit 1; }
[[ -x /usr/bin/systemd-analyze ]] || { echo 'systemd-analyze required.' >&2; exit 1; }
shopt -s nullglob
for step in 15-python-runtime 25-node-runtime; do
  suites=("$ROOT/init.d/$step/tests/"test*.sh "$ROOT/init.d/$step/tests/"test*.py)
  [[ "${#suites[@]}" -gt 0 ]] || { echo "Required runtime suite absent: $step" >&2; exit 1; }
  for suite in "${suites[@]}"; do
    if [[ "$suite" == *.sh ]]; then
      bash "$suite"
    else
      "$python" -m unittest discover -s "$(dirname "$suite")" -p "$(basename "$suite")" -v
    fi
  done
done
for suite in test_regressions.py test_picker.py test_native_web.py test_private_inputs.py test_shared_native.py test_runner_environment.py test_orchestration.py test_coordinator.py test_release_contract.py test_coordinator_inputs.py test_playwright_service.py; do
  [[ -f "$ROOT/init.d/63-omnigent/tests/$suite" ]] || { echo "Required suite absent: $suite" >&2; exit 1; }
  "$python" -m unittest discover -s "$ROOT/init.d/63-omnigent/tests" -p "$suite" -v
done
