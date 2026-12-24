# Execution Plan: Omnigent Installer Step

**Disposition:** completed
**Objective:** Implement independent opt-in `user/init.d/45-omnigent`, an
unpinned uv-managed tool and marked systemd user unit, with offline tests and
configuration/documentation plumbing. Live qualification is outside this queue.

## Current State

Implemented `run.sh`, `.requires`, `omnigent.service`, and isolated tests under
`user/init.d/45-omnigent/`. Added `get_omnigent_conf`, canonical capability and
host/port example, root step 08 for bubblewrap, and AGENTS/README/codemap
documentation. `omnigent/linux-deployment.md` owns the remaining live acceptance
instructions. No host configurations were edited.

Upstream installer https://omnigent.ai/install.sh rechecked December 22, 2026:
copy link mode and Python 3.12 interface remain consistent with the researched
v0.26.0 contract. Approved bootstrap policy deliberately uses unpinned upgrades
instead of upstream force/reinstall. No upstream script was executed.

## Retained Decisions And Contracts

- Independent allowlist capability `omnigent`; omitted/false skips provisioning
  without removing installed tools. No Docker/dev prerequisite.
- `omnigent.host`/`port` use `get_omnigent_conf`; empty/omitted selects loopback
  for standalone or the discovered default-bridge gateway for integrated mode.
  Port defaults to 6767. Legacy wildcard/LAN binds are refused. No dual-stack claim.
- Existing managed CPython 3.12+ from step 20 and default nvm Node from step 35
  are required. No Python download, force/reinstall, extras or `omni setup`.
- Unpinned `uv tool install --no-config --upgrade --link-mode copy
  --managed-python --no-python-downloads --python <managed-bin> omnigent`.
- Unit runs foreground `omni server --host <host> --port <port>` with
  `WorkingDirectory=%h`, explicit resolved PATH and journal logging.
- Validate candidate before writing; reload only on unit change, restart on
  install/config change, repair inactive state, verify active state. Installation
  changes are detected using inventory plus tool-tree metadata/content.
- Refuse foreign units, symlinks, drop-ins and unverified/foreign listeners.
  Only a verified active owned MainPID listener is accepted on rerun.
- Unsafe paths (including spaces) and malformed host/port inputs are rejected.
  Changing nvm default requires rerunning the step.
- Native harness readiness (tmux 3.3+, bubblewrap) is informational and separate
  from web service state. Root step 08 installation remains operator-only.
- No generated credentials, skill imports or live service execution by agents.
  Declarative provider/admin-env rendering and verified Caddy integration are
  implemented by the successor queue `.kilo/plans/omnigent-central-caddy.md`.
- Applicable contracts: `AGENTS.md` and `omnigent/linux-deployment.md`.

## Acceptance Evidence

- `bash user/init.d/45-omnigent/tests/test-provisioning.sh`: PASS, 38 isolated
  scenarios. Includes real runner enabled/disabled gating, getter parsing and
  empty/default values, prerequisite failures, foreign ownership/listeners,
  rendering, install/config changes, no-op rerun, inactive repair and failures.
- Receipt: `/home/luke/.tmpdir/omnigent-tests.Py2A4z/` retains isolated fixture,
  command log and final output. All service/tool mutations were mocked.
- `bash -n` and `shellcheck` passed for `init.d/lib/conf.sh`, new step and tests.
- `git diff --check` passed.
- Candidate user-mode validation invocation is covered by mocks, including
  refusal to write on failure. Actual systemd validation remains live acceptance,
  not demonstrated by the offline harness.
- No real service start, sudo, commit or push was performed.

## Remaining Actions And Blockers

None for source/offline implementation. This completed plan is not an executable
live deployment queue. Host configuration, live systemd/service/UI, cloud
firewall, native harness, linger/logout and reboot qualification require a
separate operator action. Model/provider qualification remains separate from
source/offline completion. See `omnigent/linux-deployment.md` for exact commands and expected
results. Activation starts by adding `omnigent: true` under `capabilities:` in
the operator-owned target gitignored host configuration, then running
`./user/init.sh 45-omnigent` as the deploy user from the repository root.
