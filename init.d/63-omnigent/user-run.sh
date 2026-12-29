#!/usr/bin/env bash
set -euo pipefail
[[ "${1:-install}" == install ]] || { echo 'ERROR: user-run.sh accepts install only.' >&2; exit 1; }
[[ "$(id -u)" != 0 ]] || { echo 'ERROR: service phase requires non-root.' >&2; exit 1; }
role="${OMNIGENT_SERVICE_ROLE:-runner}"
[[ "$role" == runner ]] || { echo 'ERROR: only native runner provisioning is supported.' >&2; exit 1; }
step_dir="$(cd "$(dirname "$0")" && pwd)"
die() { echo "ERROR: $*" >&2; exit 1; }
safe_path() { [[ "$1" =~ ^/[a-zA-Z0-9_./-]+$ ]] || die "Unsupported unsafe path: $1"; }
uv="${OMNIGENT_UV:?Validated shared uv required}"
python_bin="${OMNIGENT_PYTHON:?Validated shared CPython required}"
node_bin="${OMNIGENT_NODE_BIN:?Validated shared Node required}"
python_version="${OMNIGENT_PYTHON_VERSION:?CPython version required}"
node_version="${OMNIGENT_NODE_VERSION:?Node version required}"
release="${OMNIGENT_VERSION:?Exact Omnigent release required}"
[[ "$release" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die 'Omnigent release must be exact.'
[[ "$python_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$node_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die 'Invalid runtime versions.'
for path in "$uv" "$python_bin" "$node_bin"; do safe_path "$path"; done
[[ -x "$uv" && -x "$python_bin" && -x "$node_bin/node" ]] || die 'Shared runtime missing; run independent root steps 15-python-runtime and 25-node-runtime.'
"$python_bin" -c 'import sys; sys.exit(not (sys.implementation.name == "cpython" and sys.version_info >= (3, 12)))' || die 'Managed CPython 3.12+ required.'
tool_root="$HOME/tools/python-$python_version"
tool_bin="$tool_root/bin"
cli_prefix="$HOME/cli/node-v$node_version"
for path in "$HOME/tools" "$tool_root" "$tool_bin" "$HOME/cli" "$cli_prefix" "$cli_prefix/bin" "$HOME/.cache" "$HOME/.cache/uv" "$HOME/.cache/npm"; do
  safe_path "$path"
  [[ ! -L "$path" ]] || die "Linked private tool path: $path"
  if [[ -e "$path" ]]; then
    [[ -d "$path" && -O "$path" && "$(stat -c %a "$path")" == 700 ]] || die "Foreign or unsafe private tool path: $path"
  fi
done
for path in "$HOME/tools" "$tool_root" "$tool_bin" "$HOME/cli" "$cli_prefix" "$cli_prefix/bin" "$HOME/.cache" "$HOME/.cache/uv" "$HOME/.cache/npm"; do
  [[ -e "$path" ]] || mkdir -m 0700 "$path"
done
export UV_TOOL_DIR="$tool_root" UV_TOOL_BIN_DIR="$tool_bin"
export UV_CACHE_DIR="$HOME/.cache/uv" UV_PYTHON_INSTALL_DIR="${OMNIGENT_PYTHON_INSTALL_DIR:?Managed install directory required}"
export UV_PYTHON_DOWNLOADS=never npm_config_prefix="$cli_prefix" npm_config_cache="$HOME/.cache/npm"
PATH="$cli_prefix/bin:$tool_bin:$node_bin:$(dirname "$uv"):/usr/local/bin:/usr/bin:/bin"
export PATH
tool_python="$tool_root/omnigent/bin/python"
fingerprint() {
  "$uv" tool list --no-config || return 1
  if [[ -d "$tool_root/omnigent" ]]; then
    find "$tool_root/omnigent" -printf '%P %y %s %T@ %l\n' | LC_ALL=C sort
    [[ ! -f "$tool_root/omnigent/uv-receipt.toml" ]] || sha256sum "$tool_root/omnigent/uv-receipt.toml"
  fi
}
before="$(fingerprint)" || die 'Cannot fingerprint existing uv tools.'
"$uv" tool install --no-config --upgrade --link-mode copy --managed-python --no-python-downloads --python "$python_bin" "omnigent==$release"
after="$(fingerprint)" || die 'Cannot fingerprint installed uv tools.'
[[ -x "$tool_bin/omni" && -x "$tool_python" ]] || die 'uv installation did not provide Omnigent.'
"$tool_python" -I -c 'import importlib.metadata,sys; sys.exit(importlib.metadata.version("omnigent") != sys.argv[1])' "$release" || die 'Installed Omnigent metadata does not match the exact release.'
changed=false
[[ "$before" == "$after" ]] || changed=true
codex_out="$("$tool_python" "$step_dir/provision_codex.py" --node-bin "$node_bin" --cli-prefix "$cli_prefix")" || die 'Native Codex provisioning failed for runner.'
printf '%s\n' "$codex_out"
[[ "$codex_out" == *"RESULT: changed"* ]] && changed=true
service_input="$HOME/config/.bootstrap-input.json"
[[ -f "$service_input" && ! -L "$service_input" && -O "$service_input" && "$(stat -c %a "$service_input")" == 600 ]] || die 'Protected runner input is absent or unsafe.'
render_out="$("$tool_python" "$step_dir/render_config.py" --config "$HOME/config/config.yaml" \
  --env-file "$HOME/config/env" --state "$HOME/config/.bootstrap-providers" \
  --service-input "$service_input" --no-admin-seed)" || die 'Provider rendering failed for runner.'
printf '%s\n' "$render_out"
[[ "$render_out" == *"RESULT: changed"* ]] && changed=true
while IFS= read -r line; do
  [[ "$line" == HARNESS_READY:* ]] || continue
  read -r -a ready_harnesses <<< "${line#HARNESS_READY:}"
  for harness in "${ready_harnesses[@]}"; do
    [[ "$harness" == pi || "$harness" == claude-native ]] || die 'Invalid renderer harness decision.'
    harness_out="$("$tool_python" "$step_dir/provision_optional.py" --node-bin "$node_bin" --cli-prefix "$cli_prefix" --harness "$harness")" || die 'Optional harness provisioning failed.'
    printf '%s\n' "$harness_out"
    [[ "$harness_out" == *"RESULT: changed"* ]] && changed=true
  done
done <<< "$render_out"
picker_out="$("$tool_python" "$step_dir/provision_picker.py")" || die 'Native picker correction refused.'
printf '%s\n' "$picker_out"
[[ "$picker_out" == *"RESULT: changed"* ]] && changed=true
printf 'OMNIGENT_TOOL_BIN=%s\nOMNIGENT_TOOL_PYTHON=%s\nOMNIGENT_NODE_BIN=%s\nOMNIGENT_CLI_PREFIX=%s\nOMNIGENT_CHANGED=%s\n' \
  "$tool_bin" "$tool_python" "$node_bin" "$cli_prefix" "$changed"
