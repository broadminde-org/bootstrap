#!/usr/bin/env bash
set -euo pipefail

# Offline regression: execute only reconciliation against scratch files and
# shell functions, never the root entry point or real hostnamectl.
step_dir="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d /tmp/kilo/hostname-test.XXXXXX)"
body="$(awk '/^# BEGIN hostname reconciliation$/ { inside=1; next } /^# END hostname reconciliation$/ { inside=0 } inside' "$step_dir/run.sh")"
export body work

run_case() {
  desired_hostname="$1" CURRENT="$2" bash -c '
    set -euo pipefail
    hosts_file="$work/hosts"
    cloud_config="$work/cloud/99-bootstrap-hostname.cfg"
    hostname() { printf "%s\n" "$CURRENT"; }
    hostnamectl() {
      if [[ "$1" == --static ]]; then
        printf "%s\n" "$CURRENT"
      else
        printf "%s\n" "$*" >> "$work/calls"
      fi
    }
    eval "$body"
  '
}

mkdir "$work/cloud"
printf '127.0.0.1 localhost\n127.0.1.1 old\n192.0.2.1 other alias\n' > "$work/hosts"
original="$(< "$work/hosts")"
run_case '' old
[[ "$(< "$work/hosts")" == "$original" && ! -e "$work/calls" && ! -e "$work/cloud/99-bootstrap-hostname.cfg" ]]

for invalid in Bad.name -bad bad- 123 "$(printf '%064d' 0)" 'bad name'; do
  if run_case "$invalid" old; then
    echo "ERROR: accepted invalid hostname" >&2
    exit 1
  fi
  [[ "$(< "$work/hosts")" == "$original" && ! -e "$work/calls" ]]
done

run_case new-host old
grep -qx 'set-hostname new-host' "$work/calls"
grep -qx $'127.0.1.1\tnew-host' "$work/hosts"
grep -qx '192.0.2.1 other alias' "$work/hosts"
grep -qx 'preserve_hostname: true' "$work/cloud/99-bootstrap-hostname.cfg"
touch -t 200001010000 "$work/hosts" "$work/cloud/99-bootstrap-hostname.cfg"
before="$(stat -c %y "$work/hosts")"
cloud_before="$(stat -c %y "$work/cloud/99-bootstrap-hostname.cfg")"
run_case new-host new-host
[[ "$(stat -c %y "$work/hosts")" == "$before" ]]
[[ "$(stat -c %y "$work/cloud/99-bootstrap-hostname.cfg")" == "$cloud_before" ]]
[[ "$(wc -l < "$work/calls")" == 1 ]]

# Simulate step 58 adding the domain after step 01; another step 01 is a no-op.
printf '127.0.0.1 localhost\n127.0.1.1\tnew-host.example.invalid new-host\n192.0.2.1 other alias\n' > "$work/hosts"
original="$(< "$work/hosts")"
touch -t 200001010000 "$work/hosts"
before="$(stat -c %y "$work/hosts")"
run_case new-host new-host
run_case new-host new-host
[[ "$(< "$work/hosts")" == "$original" && "$(stat -c %y "$work/hosts")" == "$before" ]]
[[ "$(wc -l < "$work/calls")" == 1 ]]

# A rename must not retain the old FQDN, and duplicate mappings collapse.
printf '127.0.1.1 new-host.example.invalid new-host\n127.0.1.1 duplicate\n' > "$work/hosts"
run_case renamed-host new-host
[[ "$(< "$work/hosts")" == $'127.0.1.1\trenamed-host' ]]
[[ "$(wc -l < "$work/calls")" == 2 ]]
run_case renamed-host renamed-host
[[ "$(wc -l < "$work/calls")" == 2 ]]

# Missing mappings are added without requiring step 58.
printf '127.0.0.1 localhost\n' > "$work/hosts"
run_case renamed-host renamed-host
grep -qx $'127.0.1.1\trenamed-host' "$work/hosts"

printf 'host:\n  hostname: "configured-host"\ncapabilities:\n  docker: false\n' > "$work/config.yml"
BOOTSTRAP_CONFIG_FILE="$work/config.yml" bash -c '
  set -euo pipefail
  source "$1/../lib/conf.sh"
  [[ "$(get_host_conf hostname)" == configured-host ]]
' bash "$step_dir"
echo 'Hostname offline regression tests passed.'
