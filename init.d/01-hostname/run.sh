#!/usr/bin/env bash
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"
. "$(dirname "$0")/../lib/conf.sh"

# 01-hostname: optional host identity, before apt and hostname consumers.
desired_hostname="$(get_host_conf hostname)"
hosts_file=/etc/hosts
cloud_config=/etc/cloud/cloud.cfg.d/99-bootstrap-hostname.cfg

# BEGIN hostname reconciliation
if [[ -z "$desired_hostname" ]]; then
  echo "==> host.hostname unset; leaving hostname unchanged."
  exit 0
fi

if [[ ${#desired_hostname} -gt 63 || ! "$desired_hostname" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?$ || "$desired_hostname" =~ ^[0-9]+$ ]]; then
  echo "ERROR: host.hostname must be a lowercase DNS label (1-63 characters, letters/digits/hyphens, not all numeric)." >&2
  exit 1
fi

command -v hostnamectl >/dev/null || { echo 'ERROR: hostnamectl is required.' >&2; exit 1; }

# Preserve step 58's matching FQDN mapping, but discard stale names on rename.
desired_hosts="$(awk -v name="$desired_hostname" '
  $1 == "127.0.1.1" {
    if (!found++) {
      if ($2 == name || ($3 == name && index($2, name ".") == 1 &&
          $2 ~ /^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$/)) print
      else print "127.0.1.1\t" name
    }
    next
  }
  { print }
  END { if (!found) print "127.0.1.1\t" name }
' "$hosts_file")"

if [[ -d "$(dirname "$cloud_config")" ]]; then
  desired_cloud_config=$'# Managed by bootstrap/init.d/01-hostname\npreserve_hostname: true'
  if [[ ! -f "$cloud_config" || "$(< "$cloud_config")" != "$desired_cloud_config" ]]; then
    printf '%s\n' "$desired_cloud_config" > "$cloud_config"
    chmod 0644 "$cloud_config"
  fi
fi

if [[ "$(< "$hosts_file")" != "$desired_hosts" ]]; then
  printf '%s\n' "$desired_hosts" > "$hosts_file"
fi

if [[ "$(hostnamectl --static)" != "$desired_hostname" || "$(hostname)" != "$desired_hostname" ]]; then
  hostnamectl set-hostname "$desired_hostname"
else
  echo "==> Hostname already set to $desired_hostname."
fi
# END hostname reconciliation
