#!/usr/bin/env bash
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/../lib/common.sh"

apt-get install -y -o Dpkg::Options::="--force-confdef" \
  -o Dpkg::Options::="--force-confold" bubblewrap
