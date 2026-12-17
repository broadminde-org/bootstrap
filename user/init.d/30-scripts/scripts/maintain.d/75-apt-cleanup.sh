#!/usr/bin/env bash
# Apt autoremove and autoclean.
# @tier 2
# @sudo true
# @summary Apt autoremove and autoclean
set -uo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/../lib/maintain-common.sh"

if [[ "$(uname -s)" == Darwin ]]; then
  log_skip "apt cleanup is Linux-only"
  exit 0
fi

export DEBIAN_FRONTEND=noninteractive
sudo_run apt-get autoremove -y || exit 1
sudo_run apt-get autoclean -y || exit 1
sudo_run apt-get clean -y || exit 1
log_ok "Apt cleanup complete"
