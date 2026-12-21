#!/usr/bin/env bash

# Replace one validated block, preserving dotfile symlinks and permissions.
managed_rc_block() {
  local file="$1" begin="$2" end="$3" content="$4" legacy="${5:-$2}" placement="${6:-replace}"
  if [[ -L "$file" ]]; then
    file="$(realpath "$file")" || return 1
    [[ -f "$file" ]] || { echo "ERROR: dangling rc symlink" >&2; return 1; }
  fi
  if [[ -e "$file" && ! -f "$file" ]]; then
    echo "ERROR: rc destination is not a regular file: $file" >&2
    return 1
  fi
  if [[ -f "$file" ]] && ! awk -v b="$begin" -v e="$end" -v old="$legacy" '
    $0 == b || $0 == old { if (seen++ || active) exit 1; active=1; next }
    $0 == e { if (!active || ended++) exit 1; active=0 }
    END { if (active || seen != ended) exit 1 }
  ' "$file"; then
    echo "ERROR: malformed or duplicate managed markers in $file" >&2
    return 1
  fi
  if [[ -f "$file" ]] && grep -qxF "$begin" "$file"; then
    local existing first
    existing="$(awk -v b="$begin" -v e="$end" '
      $0 == b { active=1; next } $0 == e { active=0; next }
      active { print }
    ' "$file")"
    IFS= read -r first < "$file" || true
    if [[ "$existing" == "$content" && ( "$placement" != prepend || "$first" == "$begin" ) ]]; then return 0; fi
  fi
  local tmp
  tmp="$(mktemp "${file}.bootstrap.XXXXXX")" || return 1
  if [[ -f "$file" ]]; then
    cp -p "$file" "$tmp" || { rm -f "$tmp"; return 1; }
    MANAGED_RC_CONTENT="$content" awk -v b="$begin" -v e="$end" -v old="$legacy" -v placement="$placement" '
      BEGIN {
        if (placement == "prepend") printf "%s\n%s\n%s\n", b, ENVIRON["MANAGED_RC_CONTENT"], e
      }
      $0 == b || $0 == old {
        if (placement != "prepend") printf "%s\n%s\n%s\n", b, ENVIRON["MANAGED_RC_CONTENT"], e
        seen=1; active=1; next
      }
      $0 == e { active=0; next }
      !active { print }
      END {
        if (!seen && placement != "prepend") printf "\n%s\n%s\n%s\n", b, ENVIRON["MANAGED_RC_CONTENT"], e
      }
    ' "$file" > "$tmp" || { rm -f "$tmp"; return 1; }
  else
    printf '%s\n%s\n%s\n' "$begin" "$content" "$end" > "$tmp"
  fi
  if [[ -f "$file" ]] && cmp -s "$file" "$tmp"; then
    rm -f "$tmp"
  else
    mv "$tmp" "$file" || { rm -f "$tmp"; return 1; }
  fi
}
