#!/usr/bin/env bash
# lib/conf.sh — unified bootstrap configuration reader.
#
# Parses a single bootstrap.conf.yml that contains these sections:
#
#   capabilities:        # feature flags (true/false)
#     docker: true
#     dev: false
#
#   versions:            # tool version pins
#     python: "3.13"
#     go: "latest"
#
#   skills:              # npx skills installation targets
#     agents: "kilo"
#
#   github:              # host credential role (drives bootstrap-access)
#     packages_read: false
#     packages_write: false
#     source_rw: false
#
#   ufw:                 # host firewall provisioning policy
#     mgmt_ssh_cidr: ""  # required source network for SSH
#
# Replaces the former caps.sh (capabilities only, bash-regex parser) and
# user/init.d/lib/versions.sh (versions only, standalone awk parser).
# All sections are parsed by a single section-aware awk function.
#
# Public interface:
#   resolve_conf_file                print the active config file path
#                                    (<hostname>.conf.yml over
#                                    bootstrap.conf.yml); returns 1 when
#                                    neither exists
#   load_conf [config_file]          parse and cache the config; safe to call
#                                    multiple times (idempotent after first load)
#   cap_enabled <name>               returns 0 if capability is enabled
#   step_requires_caps <step_dir>    returns 0 if all .requires caps pass
#   get_pinned_version <tool> [def]  returns pinned version string or default
#   get_skills_conf <key> [def]      returns skills section value or default
#   get_caddy_conf <key> [def]       returns caddy section value or default
#   get_github_conf <key> [def]      returns github section value or default
#   get_portal_conf <key> [def]      returns portal section value or default
#   get_cluster_conf <key> [def]     returns cluster section value or default
#   get_ufw_conf <key> [def]         returns ufw section value or default
#   get_host_conf <key> [def]        returns host section value or default
#   get_omnigent_conf <key> [def]    returns omnigent section value or default
#   get_omnigent_caddy_conf <key> [def]
#                                    returns nested omnigent.caddy scalar/default
#
# When no config_file is provided, load_conf resolves the default in order:
#   1. $BOOTSTRAP_CONFIG_FILE (environment) — exported by both init.sh runners
#      with the file THEY selected, so step subshells that re-source conf.sh
#      and call load_conf with no arguments (e.g. user-tier lib/common.sh)
#      resolve the same file, including a hostname-specific override.
#   2. bootstrap/bootstrap.conf.yml inferred from this script's own location
#      (conf.sh lives at bootstrap/init.d/lib/conf.sh).
#
# get_pinned_version auto-calls load_conf (from the default location) if the
# config has not been loaded yet — this covers step subshells that source
# lib/common.sh without the runner's explicit load_conf call being inherited.

# Guard against double-sourcing within the same shell process.
# Not exported: step sub-processes (./run.sh) must re-source conf.sh to get
# their own function definitions and array state. Exporting the guard would
# cause the guard to fire in child processes, leaving conf.sh's functions
# undefined in those shells.
[ -n "${_BOOTSTRAP_CONF_SH_LOADED:-}" ] && return 0
_BOOTSTRAP_CONF_SH_LOADED=1

declare -gA _CAP_ENABLED
declare -gA _KNOWN_CAP
declare -gA _TOOL_VERSION
declare -gA _SKILLS_CONF
declare -gA _CADDY_CONF
declare -gA _GITHUB_CONF
declare -gA _PORTAL_CONF
declare -gA _CLUSTER_CONF
declare -gA _UFW_CONF
declare -gA _HOST_CONF
declare -gA _OMNIGENT_CONF
_CONF_LOADED=0

# Infer default config path from this file's own location.
# conf.sh: bootstrap/init.d/lib/conf.sh → ../../ → bootstrap/bootstrap.conf.yml
_CONF_SH_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_CONF_ROOT="$(cd "$_CONF_SH_DIR/../.." && pwd)"
_DEFAULT_CONF="${BOOTSTRAP_CONFIG_FILE:-$_CONF_ROOT/bootstrap.conf.yml}"

# Read the deliberately small capabilities subset of YAML. Unlike the general
# config reader, this rejects malformed and duplicate entries rather than
# silently treating them as disabled.
_capability_entries() {
  local file="$1"
  awk -v file="$file" '
    /^capabilities:[[:space:]]*(#.*)?$/ { if (found++) { print file ": duplicate capabilities block" > "/dev/stderr"; exit 1 }; inside=1; next }
    inside && /^[^[:space:]#]/ { inside=0 }
    inside {
      if (/^[[:space:]]*(#.*)?$/) next
      if ($0 !~ /^  [a-z_][a-z0-9_]*:[[:space:]]*(true|false)[[:space:]]*(#.*)?$/) {
        print file ":" NR ": malformed capability entry: " $0 > "/dev/stderr"
        exit 1
      }
      line=$0
      sub(/^  /, "", line)
      key=line
      sub(/:.*/, "", key)
      if (seen[key]++) { print file ":" NR ": duplicate capability: " key > "/dev/stderr"; exit 1 }
      sub(/^[^:]*:[[:space:]]*/, "", line)
      sub(/[[:space:]#].*$/, "", line)
      print key "=" line
    }
    END { if (!found) { print file ": missing capabilities block" > "/dev/stderr"; exit 1 } }
  ' "$file"
}

# Validate the active host config against the checked-in example (the single
# registry of recognized capabilities). Missing host keys remain disabled.
validate_capabilities() {
  local example="$_CONF_ROOT/example.bootstrap.conf.yml" entries key val
  [[ -f "$example" ]] || { echo "ERROR: capability registry missing: $example" >&2; return 1; }
  entries="$(_capability_entries "$example")" || return 1
  _KNOWN_CAP=()
  while IFS='=' read -r key val; do
    [[ -n "$key" ]] && _KNOWN_CAP["$key"]=1
  done <<< "$entries"

  local active="${1:-}"
  [[ -n "$active" && -f "$active" ]] || { echo 'ERROR: bootstrap config missing (capabilities block required).' >&2; return 1; }
  entries="$(_capability_entries "$active")" || return 1
  while IFS='=' read -r key val; do
    [[ -n "$key" ]] || continue
    if [[ ! -v _KNOWN_CAP[$key] ]]; then
      echo "ERROR: unknown capability '$key' in $active" >&2
      return 1
    fi
  done <<< "$entries"
}

# Preflight every discovered active step before provisioning changes the host.
# In a multi-capability .requires, prerequisites come first and the feature
# being selected comes last (e.g. docker then caddy).
validate_step_requirements() {
  local path file cap feature required line
  validate_node_consumers || return 1
  for path in "$@"; do
    [[ "$path" == *.disabled ]] && continue
    [[ -d "$path" && -f "$path/run.sh" ]] || continue
    file="$path/.requires"
    [[ -f "$file" ]] || continue
    feature=""
    required=()
    while IFS= read -r line || [[ -n "$line" ]]; do
      [[ "$line" =~ ^[[:space:]]*(#.*)?$ ]] && continue
      cap="${line#"${line%%[![:space:]]*}"}"
      cap="${cap%"${cap##*[![:space:]]}"}"
      if [[ ! "$cap" =~ ^[a-z_][a-z0-9_]*$ || ! -v _KNOWN_CAP[$cap] || "$cap" == woodpecker ]]; then
        echo "ERROR: invalid or unknown capability '$cap' in $file" >&2
        return 1
      fi
      required+=("$cap")
      feature="$cap"
    done < "$file"
    if [[ -n "$feature" ]] && cap_enabled "$feature"; then
      for cap in "${required[@]}"; do
        if ! cap_enabled "$cap"; then
          echo "ERROR: $file enables '$feature' but requires '$cap: true'." >&2
          return 1
        fi
      done
    fi
  done
}

# Step 25 has independent consumers, unlike conjunctive .requires files.
validate_node_consumers() {
  if cap_enabled omnigent && ! cap_enabled docker; then
    echo "ERROR: omnigent enables shared Node but requires 'docker: true'." >&2
    return 1
  fi
}

# Validate exact Playwright pins before the general reader can normalize them.
# Other tools retain their existing version policies.
validate_playwright_versions() {
  cap_enabled playwright || return 0
  awk '
    /^versions:/ {
      if (found++) { print "ERROR: duplicate versions block" > "/dev/stderr"; bad=1 }
      if ($0 !~ /^versions:[[:space:]]*(#.*)?$/) {
        print "ERROR: malformed versions block" > "/dev/stderr"; bad=1
      }
      inside=1; next
    }
    inside && /^[^[:space:]#]/ { inside=0 }
    inside && /^[[:space:]]*playwright(_mcp)?[[:space:]]*:/ {
      line=$0; sub(/^[[:space:]]*/, "", line)
      key=line; sub(/[[:space:]]*:.*/, "", key)
      if (seen[key]++) { print "ERROR: duplicate versions." key > "/dev/stderr"; bad=1 }
      if ($0 !~ /^  playwright(_mcp)?:[[:space:]]*("[0-9]+\.[0-9]+\.[0-9]+"|[0-9]+\.[0-9]+\.[0-9]+)[[:space:]]*(#.*)?$/) {
        print "ERROR: versions." key " requires an exact numeric release" > "/dev/stderr"; bad=1
      }
    }
    END {
      if (!seen["playwright"] || !seen["playwright_mcp"]) {
        print "ERROR: playwright requires versions.playwright and versions.playwright_mcp exact pins" > "/dev/stderr"; bad=1
      }
      exit bad
    }
  ' "${1:-$_DEFAULT_CONF}"
}

# resolve_conf_file — print the active config file path:
#   <repo root>/<hostname>.conf.yml when present, else
#   <repo root>/bootstrap.conf.yml.
#
# The repo root is inferred from this file's own location, so the result
# always matches the conf.sh copy that was sourced (every caller sources
# conf.sh from the checkout it wants to configure). Returns 1 when neither
# file exists; the caller decides how to report that (the runners proceed
# with all capabilities disabled, the interactive access scripts abort).
resolve_conf_file() {
  local hostname_conf default_conf
  hostname_conf="$_CONF_ROOT/$(hostname).conf.yml"
  default_conf="$_CONF_ROOT/bootstrap.conf.yml"

  if [[ -f "$hostname_conf" ]]; then
    printf '%s\n' "$hostname_conf"
  elif [[ -f "$default_conf" ]]; then
    printf '%s\n' "$default_conf"
  else
    return 1
  fi
}

# _parse_section <file> <section>
#
# Prints "key=value" pairs from the named YAML section using section-aware awk.
# Strips leading whitespace, inline comments, and surrounding double-quotes from
# values. Exits the section when a new top-level key (unindented) is encountered.
_parse_section() {
  local file="$1" section="$2"
  awk -v section="$section" '
    $0 ~ "^" section ":"            { in_section=1; next }
    in_section && /^[^[:space:]#]/  { in_section=0 }
    in_section && /^[[:space:]]+[a-z_]+:/ {
      sub(/^[[:space:]]+/, "")
      key = substr($0, 1, index($0, ":") - 1)
      val = substr($0, index($0, ":") + 1)
      sub(/^[[:space:]]+/, "", val)
      sub(/[[:space:]]*#.*$/, "", val)
      gsub(/"/, "", val)
      if (section == "versions") sub(/[[:space:]]+$/, "", val)
      if (key != "" && val != "") print key "=" val
    }
  ' "$file"
}

# _parse_subsection <file> <section> <subsection>
#
# Prints only scalar keys immediately below a two-space nested mapping. The
# deliberately small bootstrap YAML reader must not confuse omnigent.caddy
# keys with similarly named provider fields.
_parse_subsection() {
  local file="$1" section="$2" subsection="$3"
  awk -v section="$section" -v subsection="$subsection" '
    $0 ~ "^" section ":[[:space:]]*(#.*)?$" { in_section=1; next }
    in_section && /^[^[:space:]#]/ { in_section=0; in_subsection=0 }
    in_section && $0 ~ "^  " subsection ":[[:space:]]*(#.*)?$" { in_subsection=1; next }
    in_subsection && /^  [^[:space:]#]/ { in_subsection=0 }
    in_subsection && /^    [a-z_]+:/ {
      line=$0
      sub(/^    /, "", line)
      key=substr(line, 1, index(line, ":")-1)
      val=substr(line, index(line, ":")+1)
      sub(/^[[:space:]]+/, "", val)
      sub(/[[:space:]]*#.*$/, "", val)
      gsub(/"/, "", val)
      if (val != "") print key "=" val
    }
  ' "$file"
}

# load_conf [config_file]
#
# Parses both the capabilities: and versions: sections and caches results in
# _CAP_ENABLED and _TOOL_VERSION. Idempotent: a second call in the same shell
# process is a no-op. If no file is given, uses _DEFAULT_CONF.
#
# When the config file is missing, _CONF_LOADED remains 0: cap_enabled returns
# false for all capabilities (steps with .requires are skipped) and
# get_pinned_version returns its default (usually "latest").
# shellcheck disable=SC2120  # callers live in other files (init.sh runners)
load_conf() {
  [[ "$_CONF_LOADED" == "1" ]] && return 0

  local config_file="${1:-$_DEFAULT_CONF}"

  if [[ -z "$config_file" || ! -f "$config_file" ]]; then
    echo "Warning: config file not found ($config_file) — all capabilities disabled, versions default to 'latest'." >&2
    return 0
  fi

  echo "Using bootstrap config: $config_file" >&2
  _CONF_LOADED=1

  local key val
  while IFS='=' read -r key val; do
    [[ -n "$key" ]] && _CAP_ENABLED["$key"]="$val"
  done < <(_parse_section "$config_file" "capabilities")

  while IFS='=' read -r key val; do
    [[ -n "$key" ]] && _TOOL_VERSION["$key"]="$val"
  done < <(_parse_section "$config_file" "versions")

  while IFS='=' read -r key val; do
    [[ -n "$key" ]] && _SKILLS_CONF["$key"]="$val"
  done < <(_parse_section "$config_file" "skills")

  while IFS='=' read -r key val; do
    [[ -n "$key" ]] && _CADDY_CONF["$key"]="$val"
  done < <(_parse_section "$config_file" "caddy")

  while IFS='=' read -r key val; do
    [[ -n "$key" ]] && _GITHUB_CONF["$key"]="$val"
  done < <(_parse_section "$config_file" "github")

  while IFS='=' read -r key val; do
    [[ -n "$key" ]] && _PORTAL_CONF["$key"]="$val"
  done < <(_parse_section "$config_file" "portal")

  while IFS='=' read -r key val; do
    [[ -n "$key" ]] && _CLUSTER_CONF["$key"]="$val"
  done < <(_parse_section "$config_file" "cluster")

  while IFS='=' read -r key val; do
    [[ -n "$key" ]] && _UFW_CONF["$key"]="$val"
  done < <(_parse_section "$config_file" "ufw")

  while IFS='=' read -r key val; do
    [[ -n "$key" ]] && _HOST_CONF["$key"]="$val"
  done < <(_parse_section "$config_file" "host")

  while IFS='=' read -r key val; do
    [[ -n "$key" ]] && _OMNIGENT_CONF["$key"]="$val"
  done < <(_parse_section "$config_file" "omnigent")
}

# cap_enabled <name>
#
# Returns 0 (true) only if the named capability is explicitly set to "true"
# in the loaded config. Returns 1 otherwise: unlisted capabilities are
# disabled (allowlist — the conf names everything a host turns on, so a
# typo'd key or a newly introduced capability can never silently activate).
# If no config was loaded, all capabilities are disabled.
cap_enabled() {
  local cap="$1"

  if [[ "$_CONF_LOADED" == "0" ]]; then
    return 1
  fi
  if [[ ! -v _CAP_ENABLED[$cap] ]]; then
    return 1
  fi
  [[ "${_CAP_ENABLED[$cap]}" == "true" ]]
}

# step_requires_caps <step_dir>
#
# Reads <step_dir>/.requires (if present) and returns 0 when every listed
# capability is enabled. Returns 1 (skip the step) when any required
# capability is disabled. Blank lines and # comments are ignored.
step_requires_caps() {
  local step_dir="$1"
  local requires_file="$step_dir/.requires"

  if [[ ! -f "$requires_file" ]]; then
    return 0
  fi

  local cap
  while IFS= read -r cap || [[ -n "$cap" ]]; do
    [[ -z "$cap" || "$cap" =~ ^[[:space:]]*# ]] && continue
    cap="${cap#"${cap%%[![:space:]]*}"}"
    cap="${cap%"${cap##*[![:space:]]}"}"
    if ! cap_enabled "$cap"; then
      return 1
    fi
  done < "$requires_file"
  return 0
}

# get_pinned_version <tool> [default]
#
# Returns the pinned version string for <tool> from the versions: section,
# or <default> (which itself defaults to "latest") if the tool is not found.
# Auto-calls load_conf from the default location if not already loaded —
# this ensures step subshells that do not inherit the runner's load_conf call
# still get correct version data.
get_pinned_version() {
  local tool="$1"
  local default="${2:-latest}"

  if [[ "$_CONF_LOADED" == "0" ]]; then
    load_conf
  fi

  if [[ -v _TOOL_VERSION[$tool] && -n "${_TOOL_VERSION[$tool]}" ]]; then
    echo "${_TOOL_VERSION[$tool]}"
  else
    echo "$default"
  fi
}

get_skills_conf() {
  local key="$1"
  local default="${2:-}"

  if [[ "$_CONF_LOADED" == "0" ]]; then
    load_conf
  fi

  if [[ -v _SKILLS_CONF[$key] && -n "${_SKILLS_CONF[$key]}" ]]; then
    echo "${_SKILLS_CONF[$key]}"
  else
    echo "$default"
  fi
}

get_caddy_conf() {
  local key="$1"
  local default="${2:-}"

  if [[ "$_CONF_LOADED" == "0" ]]; then
    load_conf
  fi

  if [[ -v _CADDY_CONF[$key] && -n "${_CADDY_CONF[$key]}" ]]; then
    echo "${_CADDY_CONF[$key]}"
  else
    echo "$default"
  fi
}

get_host_conf() {
  local key="$1" default="${2:-}"
  if [[ "$_CONF_LOADED" == "0" ]]; then
    load_conf
  fi
  printf '%s\n' "${_HOST_CONF[$key]:-$default}"
}

get_omnigent_conf() {
  local key="$1" default="${2:-}"
  if [[ "$_CONF_LOADED" == "0" ]]; then
    load_conf
  fi
  printf '%s\n' "${_OMNIGENT_CONF[$key]:-$default}"
}

get_omnigent_caddy_conf() {
  local key="$1" default="${2:-}" entries actual actual_key
  if [[ "$_CONF_LOADED" == "0" ]]; then
    load_conf
  fi
  [[ -f "$_DEFAULT_CONF" ]] || { printf '%s\n' "$default"; return; }
  entries="$(_parse_subsection "$_DEFAULT_CONF" omnigent caddy)"
  while IFS='=' read -r actual_key actual; do
    if [[ "$actual_key" == "$key" && -n "$actual" ]]; then
      printf '%s\n' "$actual"
      return
    fi
  done <<< "$entries"
  printf '%s\n' "$default"
}

get_ufw_conf() {
  local key="$1"
  local default="${2:-}"

  if [[ "$_CONF_LOADED" == "0" ]]; then
    load_conf
  fi

  if [[ -v _UFW_CONF[$key] && -n "${_UFW_CONF[$key]}" ]]; then
    echo "${_UFW_CONF[$key]}"
  else
    echo "$default"
  fi
}

# get_github_conf <key> [default]
#
# Returns a key from the github: section (host credential role:
# packages_read, packages_write, source_rw), or <default> (empty) when unset
# or the section is absent — both mean the host holds read-only credentials.
get_github_conf() {
  local key="$1"
  local default="${2:-}"

  if [[ "$_CONF_LOADED" == "0" ]]; then
    load_conf
  fi

  if [[ -v _GITHUB_CONF[$key] && -n "${_GITHUB_CONF[$key]}" ]]; then
    echo "${_GITHUB_CONF[$key]}"
  else
    echo "$default"
  fi
}

get_portal_conf() {
  local key="$1"
  local default="${2:-}"

  if [[ "$_CONF_LOADED" == "0" ]]; then
    load_conf
  fi

  if [[ -v _PORTAL_CONF[$key] && -n "${_PORTAL_CONF[$key]}" ]]; then
    echo "${_PORTAL_CONF[$key]}"
  else
    echo "$default"
  fi
}

get_cluster_conf() {
  local key="$1" default="${2:-}"
  if [[ "$_CONF_LOADED" == "0" ]]; then
    load_conf
  fi
  if [[ -v _CLUSTER_CONF[$key] && -n "${_CLUSTER_CONF[$key]}" ]]; then
    printf '%s\n' "${_CLUSTER_CONF[$key]}"
  else
    printf '%s\n' "$default"
  fi
}
