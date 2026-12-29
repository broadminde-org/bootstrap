# Omnigent Linux Deployment

Disposition: active coordinator-container deployment contract. The official
coordinator is provider-free/auth-only; execution remains on the hardened native
runner. Source and offline tests do not qualify a live deployment. The operator
reported successful step 63, an active runner with `SHELL=/bin/sh`, and a working
live UI prompt after the terminal startup fix. This qualifies that startup fix
only, not every harness/provider, sandbox failure path, persistence, rerun,
reboot or rollback scenario.

## Release And Ownership

Enable both `docker` and `omnigent`. Root steps 15/25/63 require `docker` first,
then `omnigent`; Caddy is conditional, not a standalone prerequisite. Disabling a
capability skips provisioning, never uninstalls or stops existing components.

`versions.omnigent` is one exact release for the coordinator and native runner
package. With `omnigent.image` omitted, step 63 discovers the official `v<release>`
index, selects exactly one matching Linux host-architecture manifest and verifies
its existing release evidence before deploying its immutable digest. An optional
`omnigent.image` override must name
`ghcr.io/omnigent-ai/omnigent-server@sha256:<digest>` and pass the same checks.
Invalid present overrides (including empty/null values) refuse rather than fall
back. No `latest`, guessed digest, unpinned package upgrade or local build fallback
is supported. The example leaves the override commented out.

Preflight passes its admitted digest to activation, which revalidates that exact
image rather than independently resolving another one. Without an explicit
override, same-release reruns reuse the protected retained image and revalidate it;
changed release-tag evidence refuses rather than silently upgrading the image.
New release pins resolve a new verified image. Registry SPDX remains publisher
consistency evidence, not independently signed authenticity.

The inspected official **amd64 0.27.0** manifest is
`sha256:ef34f5d5ae11f10bb4d3f4913a8838a2e2a85b955416e4d4cfc933bb8b43271c`.
Its publisher SPDX attestation associates it with tag `v0.27.0` and short source
SHA `243ad3c`; the exact GitHub tag resolves independently to commit
`243ad3ceda26e43f6de6c960dba7e2333c029199`. This is bounded publisher consistency,
not signed authenticity or full-commit provenance. It is not proof
of local image availability or successful activation. Other architectures require
their own verified matching manifest; do not reuse the amd64 digest blindly.
Admission discovers child-manifest attestations through the exact release tag,
never by substituting the current `latest` image. Requested manifest bytes and
attestation descriptors remain digest-checked.

Step 60 continues to own `/opt/infra/compose.yaml` and Caddy's edge-only static
address. Step 63 owns a coordinator fragment and shared generated config/state
under `/opt/infra/omnigent`, owned by `root:admins` with directories `2770` and
files `0660`, not a competing full central project. Preflight admits only these
modes or legacy `0700`/`2700` directories and `0600` files with the same ownership
and group; apply migrates validated inodes without adopting foreign state,
symlinks or hard-linked files. The native runner remains private. Project name is
`infra`; service and integrated DNS label are `omnigent`. Admission must validate
the effective merged service, including operator overrides, before activation.
No privileged container, host networking, Docker socket, unexpected mounts or
networks are allowed. The inspected image runs as root inside the container;
host protection and container capability restrictions are not an execution sandbox.

The coordinator mounts rendered config read-only at `/config/config.yaml`, selected
by `OMNIGENT_CONFIG`; persistent host data mounts at `/data`. Explicit runtime
settings include `DATABASE_URL=sqlite:////data/artifacts/chat.db`,
`ARTIFACT_DIR=/data/artifacts`, internal TCP port `8000`, accounts authentication,
disabled automatic browser opening and a canonical accounts base URL. SQLite,
artifacts and accounts cookie material must persist under the protected data tree,
never ephemeral container storage or root-home defaults. This single-coordinator,
nonproduction layout has no PostgreSQL service or multi-replica contract.

Coordinator inputs contain only approved server/auth settings and mandatory
policies. Provider credentials, inference bindings and Claude/Codex/Pi installations
belong only to the runner. The paired existing
`OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME` and
`OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD` inputs seed the fresh human admin; existing
accounts are not reset on rerun. Keep seeds and cookie material protected and out
of argv, logs, examples and native-child environments.

## Mode And Compose Selection

`omnigent.caddy.mode` is `auto|disabled|required`. `disabled` selects standalone;
`required` requires enabled Caddy, an explicit canonical FQDN and a qualified
running central stack. `auto` integrates only when prerequisites qualify;
invalid present inputs or conflicting retained registrations refuse rather than
silently falling back. Existing mode/URL changes require reviewed migration.
`omnigent.port` defaults to `6767` for standalone publication; internal coordinator
port remains `8000`. Wildcard/LAN host binds are unsupported.

Integrated file order is the central base `/opt/infra/compose.yaml`, optional
`/opt/infra/compose.override.yaml`, source
`init.d/63-omnigent/coordinator.compose.yaml`, generated protected
`/opt/infra/omnigent/auth.compose.yaml`, then optional
`/opt/infra/omnigent/compose.override.yaml`. Standalone uses only
source `init.d/63-omnigent/coordinator-standalone.compose.yaml`, generated
`/opt/infra/omnigent/auth.compose.yaml`, then optional
`/opt/infra/omnigent/compose.standalone.override.yaml`; it does not load the Caddy
base or require Caddy interpolation inputs. The root coordinator phase reads source
fragments from the repository; it is not an installed standalone service CLI.
All inspection, activation and health callers must use the identical selected
file list and interpolation environment, with project directory `/opt/infra`.
Protected generated files are `/opt/infra/omnigent/config.yaml`, `data/`,
`auth.compose.yaml`, `selection.json`, `coordinator.applied.sha256` and integrated
`private-route.json`. Operator files are preserved, not adopted
without ownership/admission checks.

Generated authentication YAML escapes literal dollar signs for Compose interpolation.
Compose's `config --format json` re-escapes dollars in the resolved output, so
admission compares that serialized representation; enrollment retains the original
credential bytes. Later overrides cannot change approved seeds or the canonical URL.

Integrated joins external shared `edge`, publishes no backend port and registers
one private `edge_tcp` route to `omnigent:8000`. Other edge containers can reach
the coordinator: **shared-edge exposure is explicitly accepted**, not Caddy-only
isolation. Host-local reachability remains a live check. Existing route source
policy, including intentionally empty allowed sources, TLS and DNS-01 behavior
must remain unchanged. No native app-firewall/UFW registration or root prestart
gate protects this container. Unrelated native application rules remain intact.

Standalone uses only `infra_default`, publishes TCP `8000` on
`127.0.0.1:<omnigent.port>`, and performs no Caddy/firewall registration. Human
access uses an operator-managed SSH tunnel; the local runner uses the canonical
loopback HTTP URL. A synthetic client-side tunnel example is:

```bash
ssh -N -L 6767:127.0.0.1:6767 deploy@host.example.invalid
```

Run on the operator's client, substitute the actual host/account/configured port,
then use `http://127.0.0.1:6767` locally. Do not expose a wildcard port to avoid
the tunnel.

Activation targets only `docker compose --project-name infra` with the selected
explicit `-f` files and `up -d --no-deps omnigent`. This is an internal launch
contract, not a complete standalone operator command: protected inputs and
admission must be established by step 63. Never use generic `compose up -d` or
`compose down` to operate this feature. Caddy-only reruns must not activate or
recreate Omnigent. Compose success alone is not readiness; image/config/service
intent needs health-qualified receipts, including recovery after interruption.
Mounted config changes require explicit activation, not just a file write.
Do not print or capture effective Compose config: interpolation may expose secrets.

## Native Runner

Root 15/25 install immutable root-owned uv/managed CPython and official Node under
`/opt/bootstrap/runtimes`, publishing validated root-owned `0644`
`python.json`/`node.json` selection records. Records are data, never shell-sourced.
Real `EE_UV_VERSION`/`EE_PYTHON_VERSION`/`EE_NODE_VERSION` overrides precede selected
config, then `latest`. Python major/minor/exact requests reuse matching managed
CPython without incidental patch upgrades; latest uses the selected uv catalog.
Node latest selects stable LTS; valid prereleases are skipped, malformed entries
fail. Step 15 validates and normalizes only uv's exact empty root-owned single-link
lock, preserving its inode, and resolves minor aliases to canonical trees. Never
repair foreign trees broadly or delete locks to force recovery.

Step 63 requires existing records and CPython 3.12+, installs neither runtime and
never invokes another numbered step. Deploy-user steps 20/35, Ruff, nvm, profiles,
projects and lockfiles stay unchanged. Runtime-only steps never restart services.
Keep old immutable runtimes and private tool/CLI trees for reviewed rollback.

Only native `omnigent-runner` is provisioned: locked nologin account, private primary
group, no supplementary groups, `0700` `/var/lib/omnigent-runner`, private
`tools/python-FULL`, `cli/node-vFULL` and uv/npm caches. Install the exact
`omnigent==<versions.omnigent>` package with explicit immutable uv/CPython, copy
link mode, no Python downloads or force. Helpers are root-owned under
`/usr/local/lib/bootstrap/omnigent`, with no repository/human-home dependency.
The native coordinator account, tooling and `omnigent.service` are obsolete and
not part of the new launch path; retained legacy state is not automatically adopted.

`omnigent-host.service` runs as `omnigent-runner`, with explicit HOME/TMPDIR/PATH,
`ProtectHome=true`, `NoNewPrivileges=true`, `PrivateTmp=true`,
`ProtectSystem=strict`, `UMask=0077` and own-path-only `ReadWritePaths=`. PATH is
private CLI bin, private tool bin, immutable Node bin, immutable uv bin, system
bins; npm prefix is private. There is no lingering user manager or dependency on
the obsolete native server unit. Hardening does not itself prove per-agent sandboxing.

Root projects provider-only inputs to transient runner-owned `0600`
`config/.bootstrap-input.json`; the runner never reads the host config/full `.env`
or coordinator files. Application `config/env` is private; the unit reads only
root-projected `/var/lib/bootstrap-omnigent/runner.environment`, never trusts a
service-writable file as root environment. Enrollment alone consumes a separate
protected transient human credential handoff. `/auth/login` uses
`issue_refresh: true`, not an invite or account registration. Human JWT/refresh
grant and admin authority intentionally persist in private `data/auth_tokens.json`;
Linux child identity remains `omnigent-runner`. Passwords never reach providers or
native children. Matching grants and host ID are reused; cross-account grants or
inaccessible retained registrations refuse, never reset automatically.
Transient handoffs use inode-bound cleanup; unexpected leftovers require review.

Runner activation follows coordinator readiness and human-owned registration
verification. Unchanged health-qualified reruns preserve grant/host ID without
unnecessary restarts; missing/mismatched receipts can require recovery activation.
Receipts and reload markers are implementation state, not live acceptance evidence
or deletion targets. See [provider provisioning](provider-provisioning.md) and
[human UI acceptance](host-model.md#host-access-contract).

## Mandatory Server Sandbox Baseline

Tracked `init.d/63-omnigent/server-config.yaml` remains the owner of the fixed
coordinator-wide baseline. Render it even without providers, explicitly load it
through `OMNIGENT_CONFIG`, and preserve reviewed unrelated non-provider settings
and policies. Never replace it with runner-only or agent-only policy.

Step 63 also merges `web_search` (`search_provider: duckduckgo`), `web_read`
(`read_provider: jina`), and `web_fetch` into the coordinator configuration's
`tools.builtins`, preserving unrelated tools and replacing same-name entries.
No API keys are added. DuckDuckGo receives queries and Jina receives URLs;
keyless services may rate-limit, and `web_fetch` may incur child-model usage.
This verifies configuration output, not tool exposure in existing agent sessions.

```yaml
policies:
  admin__bootstrap_sandbox:
    type: function
    function:
      path: omnigent.policies.builtins.safety.enforce_sandbox
      arguments:
        sandbox_type: linux_bwrap
        allow_network: true
        write_paths: ['.']
        read_paths: []
        env_passthrough: []
```

The 0.27.0 parser/transform semantics are offline evidence only. The policy
transforms agent launch requests dispatched to the external native runner; Docker
is not that sandbox. Persistent workspace binds replace directory grants, explicit
empty read/env lists clear inherited extra grants, and other options such as
`write_files`/egress rules can remain. Default toolchain visibility and adapter
internal grants still exist. Supervisor/in-process MCP execution is not
automatically contained. Network allowance is not a promise of direct network
access in every adapter. Recheck semantics on release changes.

## Operator Retirement And Rebind

This is a fresh coordinator/database deployment, not adoption or migration of
`/var/lib/omnigent`. Preserve old native state for rollback. Ordinary private
registration still cannot replace upstream identity. The explicit operator
`caddy-route rebind-private APP --expected-upstream old.json --upstream new.json`
now supports the retained hostname without changing private intent/access/TLS or
certificate storage. Old native port reservations are retained, not released.
Follow [the exact rebind and recovery procedure](../docs/central-caddy.md#explicit-private-rebind)
before ordinary step-63 admission; provisioning never implicitly authorizes this
migration. `deregister` still retains a deny tombstone. A new app name must not be
assumed to release an occupied hostname. Do not delete registries, tombstones,
nftables tables, all UFW rules or certificate volumes.

Before destructive work, the operator records the actual installed units/drop-ins,
runtime selections, legacy route/firewall/UFW definitions and enrollment layout.
Stop both native services before copying SQLite/state. Manual operator commands,
working directory `/home/luke/bootstrap`, for protected backups of existing paths:

```bash
sudo systemctl stop omnigent-host.service omnigent.service
backup="/root/bootstrap-omnigent-backup-$(date -u +%Y%m%dT%H%M%SZ)"
sudo install -d -m 0700 "$backup"
for path in /etc/systemd/system/omnigent.service /etc/systemd/system/omnigent-host.service /etc/systemd/system/omnigent.service.d /etc/systemd/system/omnigent-host.service.d /opt/bootstrap/runtimes /usr/local/lib/bootstrap/omnigent /var/lib/bootstrap-omnigent /var/lib/omnigent /var/lib/omnigent-runner /opt/infra/omnigent; do
  if sudo test -e "$path"; then sudo cp -a --parents "$path" "$backup/"; fi
done
printf 'Retain protected recovery backup: %s\n' "$backup"
```

Expected: services inactive, only existing artifacts copied with metadata, backup
root-only. Missing units on a fresh host require no stop command. Nonprivileged
checks: `systemctl is-active omnigent.service omnigent-host.service` and
`ss -ltn 'sport = :6767'` (substitute configured old port); old listener must be gone.
Backups contain secrets: never publish them. Preserve registry/UFW recovery records
under the existing tooling's reviewed procedure before retiring exact owned rules.
Those operations do not themselves rebind the private route.
Record `systemctl is-enabled omnigent.service` before retirement. After backups
and the route migration blocker are resolved, the operator must prevent the old
coordinator from returning on reboot:

```bash
sudo systemctl disable omnigent.service
```

Expected: old coordinator remains inactive and disabled. Nonprivileged checks:
`systemctl is-active omnigent.service` and `systemctl is-enabled omnigent.service`.
The new step never disables or removes legacy units automatically. A rollback must
restore the recorded enablement state as well as the matched old unit and data.

### Manual Enrollment Retirement

Only for the existing tracked runner layout, after backup and while stopped.
This optional operator-authorized reset removes old runner logins and application
host identity, not providers, harnesses or workspaces. Do not restart against the
old coordinator afterwards. A new host without identity needs no cleanup.

```bash
sudo /usr/bin/python3 - <<'PY'
import os
import stat
import tempfile
from pathlib import Path
import yaml

config = Path('/var/lib/omnigent-runner/config/config.yaml')
tokens = Path('/var/lib/omnigent-runner/data/auth_tokens.json')
for path in (config, tokens):
    if path.is_symlink():
        raise SystemExit(f'Refusing symlink: {path}')
    if path.exists():
        metadata = path.stat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise SystemExit(f'Refusing unexpected file type or links: {path}')
if config.exists():
    metadata = config.stat()
    values = yaml.safe_load(config.read_text()) or {}
    if not isinstance(values, dict):
        raise SystemExit('Refusing non-mapping runner config')
    values.pop('host', None)
    with tempfile.NamedTemporaryFile(
        mode='w', dir=config.parent, prefix='.enrollment-reset-', delete=False
    ) as output:
        yaml.safe_dump(values, output, sort_keys=False)
        os.fchown(output.fileno(), metadata.st_uid, metadata.st_gid)
        os.fchmod(output.fileno(), stat.S_IMODE(metadata.st_mode))
        replacement = output.name
    os.replace(replacement, config)
tokens.unlink(missing_ok=True)
print('Runner authentication and host identity cleared; other config retained.')
PY
```

Expected: confirmation, runner remains inactive. Verify absent token file and
`host` section through protected operator checks without printing config/secrets.
Fresh enrollment may create a new host ID; subsequent reruns must preserve it.
Never automatically reset newly deployed SQLite, cookie secrets or enrollment.

## Rollout And Acceptance

All privileged/Docker-daemon/live harness operations are manual operator actions, never
agent execution. After resolving retirement blockers and reviewing ownership,
overrides, image provenance, mode/URL and protected seed inputs, use repository-root
entry points:

```bash
sudo apt-get install -y python3-yaml
sudo ./init.sh 50-docker
sudo ./init.sh 15-python-runtime
sudo ./init.sh 25-node-runtime
sudo ./init.sh 63-omnigent
```

The apt command is an alternative to root 05's parser dependency. Integrated mode
also requires already qualified central Caddy; standalone does not run step 60.
Full root runs order 15 before 25 before 63; `--from 25` omits 15, single 63 runs
neither prerequisite. Expected after qualified activation: healthy pinned
coordinator, persistent fresh data, active native runner with intended human grant.
No native server unit or native Omnigent INPUT/UFW gates are installed.
Nonprivileged checks: `systemctl is-active omnigent-host.service`; standalone
`ss -ltn 'sport = :6767'` and `curl --fail http://127.0.0.1:6767/health`.
Integrated `caddy-route list --json` must show the selected private `edge_tcp`
upstream without exposing credentials. For a manual root coordinator-only preflight,
working directory repository root, set the absolute path of the runner-selected
host config (do not assume `bootstrap.conf.yml` if a hostname override is selected):

```bash
conf=/absolute/path/to/selected.conf.yml
sudo /usr/bin/python3 init.d/63-omnigent/coordinator_inputs.py preflight --bootstrap-conf "$conf"
```

Expected: sanitized selection JSON containing version/image, integrated flag,
hostname, port, server URL and route identity, or a fail-closed error. This checks
admission without creating managed state, but can inspect Docker and query release
evidence, so it remains operator-only. The same helper's `apply` action is the
coordinator-only targeted activation phase; normal integrated deployment uses
`sudo ./init.sh 63-omnigent` so runtime/runner/enrollment checks are not bypassed.
Do not invoke the offline `coordinator.py` library as a provisioning command.

Central Caddy owns certificate acquisition. The actual selected hostname needs a
public `_acme-challenge.<hostname>` CNAME to the existing acme-dns account target;
overlay DNS does not replace it. Do not invent or disclose credential material.
DNS warnings do not prove HTTPS; verify actual UI/assets, accounts cookies and
authenticated streaming/WebSocket tunnels separately.

Operator acceptance includes intended human UI visibility/selectability, a real
native Claude/Codex/Pi sandboxed session as `omnigent-runner`, persistence of
workspace writes, refusal without bubblewrap/user namespaces, provider calls,
accepted edge-peer exposure versus loopback-only standalone publication, and no
unexpected public ingress. Repeat `sudo ./init.sh 63-omnigent`, then separately
reboot: grant, host ID, SQLite/artifacts/cookie state and image must persist without
unnecessary rerun restarts. Remote overlay hosts require separate qualification.

For a reviewed rollback checkpoint, stop only the new runner and its coordinator.
Manual operator commands from the repository root, after checking the selected
container's image, labels and mounts against the protected selection:

```bash
sudo systemctl stop omnigent-host.service
coordinator_id="$(sudo docker ps -q --filter label=com.docker.compose.project=infra --filter label=com.docker.compose.service=omnigent)"
if [[ -n "$coordinator_id" ]]; then
  [[ "$coordinator_id" =~ ^[0-9a-f]{12,64}$ ]] || { printf 'Refusing ambiguous coordinator selection\n' >&2; exit 1; }
  sudo docker stop "$coordinator_id"
fi
```

Expected: runner inactive and the sole selected coordinator stopped; Caddy and
unrelated services are untouched. Verify with
`systemctl is-active omnigent-host.service` and a protected operator container
inspection. Do not use
project-wide `down`, orphan removal or data-volume deletion.

Rollback then preserves new data separately and restores a matched old native runtime/tool/unit,
database/config and enrollment backup. Restore old native protection before its
listener and restore its original route only through supported tooling. Explicit
rebind restores only the route upstream, not the backend or its data. Never point
an older image at a newer schema
without downgrade evidence. Discarded enrollment backups cannot promise the old ID.
Partial failures preserve state for diagnosis, not broad deletion or adoption.

Offline regression entry point, ordinary user from repository root:

```bash
bash init.d/63-omnigent/tests/test-provisioning.sh
```

Requires the existing Omnigent tool interpreter, PyYAML, systemd-analyze and Docker
Compose client. Synthetic interpolation tests invoke only client-side `config`,
with `--env-file /dev/null`; daemon operations, route changes and service activation
are mocked. Production root ownership/shared-parent admission uses simulated metadata,
not privileged filesystem mutations.

Offline checks must cover both modes, disabled inputs, effective Compose admission,
runner-only providers/harnesses, pinned release matching, policy loading,
health-qualified recovery and stable enrollment. They do not prove live readiness,
UI access, sandbox enforcement, packet paths, idempotent rerun, reboot or rollback.

## References

- Provider contract: `provider-provisioning.md`.
- Human access: `host-model.md#host-access-contract`.
- Central Caddy and private routing: `../docs/central-caddy.md`, `../docs/private-dev-routing.md`.
- Existing native firewall operations: `../init.d/62-firewall-rule/OPERATIONS.md`.
- Selected release: https://github.com/omnigent-ai/omnigent/tree/v0.27.0/deploy/docker
