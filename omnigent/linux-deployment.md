# Omnigent Linux Deployment

Disposition: active coordinator-container deployment contract. The official
coordinator is provider-free/auth-only; execution remains on the hardened native
runner. Source and offline tests do not qualify a live deployment. The operator
reported successful step 63, an active runner with `SHELL=/bin/sh`, and a working
live UI prompt after the terminal startup fix. This qualifies that startup fix
only, not every harness/provider, sandbox failure path, persistence, rerun,
reboot or rollback scenario.

## Release And Ownership

Enable both `docker` and `omnigent`. Root steps 15/63 require `docker` first,
then `omnigent`; 25 runs for `playwright OR omnigent`, requiring Docker whenever
Omnigent is enabled. Caddy is conditional, not a standalone prerequisite. Disabling a
capability skips provisioning, never uninstalls or stops existing components.

Omitted `versions.omnigent` resolves the newest stable official release; an explicit
exact pin is honored and recommended for reproducibility. One resolved exact release
selects the coordinator and native runner package. With `omnigent.image` omitted,
step 63 discovers the official `v<release>`
index, selects exactly one matching Linux host-architecture manifest and verifies
its existing release evidence before deploying its immutable digest. An optional
`omnigent.image` override must name
`ghcr.io/omnigent-ai/omnigent-server@sha256:<digest>` and pass the same checks.
Invalid present overrides (including empty/null values) refuse rather than fall
back. No guessed digest, independently unpinned runner upgrade or local build fallback
is supported. The example leaves the override commented out. Resolution and
subprocess failures must identify the failing operation with safe sanitized context,
never secrets. Newest-stable selection does not waive compatibility or admission
checks and must not silently fall back to a guessed or historical release.

Preflight passes its admitted digest to activation, which revalidates that exact
image rather than independently resolving another one. Without an explicit
override, same-release reruns reuse the protected retained image and revalidate it;
changed release-tag evidence refuses rather than silently upgrading the image.
New release pins resolve a new verified image. Registry SPDX remains publisher
consistency evidence, not independently signed authenticity.

The historically inspected official **amd64 0.27.0** manifest is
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
Integrated step 63 pins the coordinator's IPv4 address from inspected `edge`
state, excluding Caddy's subnet-plus-two identity, the gateway, auxiliary
reservations and other attached containers. A safe retained coordinator address
is reused; a coordinator occupying Caddy's address is recreated with a free
non-Caddy address. Overrides cannot restore dynamic allocation or change the
admitted address. This does not recreate `edge`, change Caddy or reserve its
address against unrelated dynamically addressed services. If Caddy is already
down from a collision, restore it before the step's canonical-URL readiness
check; step 63 deliberately never starts Caddy. Reboot acceptance remains an
operator check.
Step 63 publishes admitted root:admins `0660` same-name agent YAML files for
`claude-native-ui`, `codex-native-ui` and `pi-native-ui`, mounted read-only in
both Compose modes as each same-name directory's `config.yaml`.
`OMNIGENT_BUILTIN_AGENT_DIRS` lists those three bundle directories;
v0.27.0 materializes these after its native defaults and registers by directory name,
overriding the same-name built-ins. New/default UI agents receive agent-level
`web_search` (DuckDuckGo), `web_read` (Jina) and `web_fetch`. Existing/custom
session bundles are not rewritten and may lack these tools; create a new session
using a default UI agent to exercise the new bundle. Other agents are unchanged.
The templates preserve upstream prompts, executors, spawn and caller-process
filesystem fields; their Bash terminal uses the exact `native_shell_terminal_spec`
shape. Host-bound runners replace that declaration with the host shell inventory.
The mandatory server sandbox policy is unchanged. Redundant server-level tools
remain, but are not relied on to attach tools to these agents.
Offline template field checks and Compose admission do not prove registration or
live tool execution: upstream skips invalid extra registrations without failing
server startup. Health readiness alone does not qualify agent tool availability;
operator acceptance must inspect the default agent bundles and exercise each tool.
Recheck these v0.27.0 wrapper/schema assumptions when upgrading.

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

An exact Node pin may reuse a matching validated immutable installation without
release-index access. Floating requests still resolve officially. Step 25 may
discard validated abandoned bootstrap staging attempts, never completed runtimes;
foreign, writable, linked or otherwise unsafe attempt state refuses recovery.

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
Matching private exact-release environments must be validated and reused without
upgrading transitive dependencies on every run. Fresh or changed selections may
install; foreign, broken or incompatible retained environments refuse. Renderer
change reporting uses normalized safe records, not arbitrary filenames or output.
Reuse checks the owned exact uv receipt, copy link mode, entrypoint/internal link
targets and an isolated CPython/package metadata probe. Before installation, the
helper publishes service-owned `0600` `.omnigent-attempt.json`, binding the tool-root
path/device/inode and selected Python/release. On ordinary retry, a matching marker
admits a receipt-less partial tree only after ownership, mode, file/link and
entrypoint checks. The tree is renamed to retained `.omnigent-interrupted-*`
quarantine without executing its code, admitted stale entrypoint links are removed,
and installation retries. The marker also permits reconciliation of those exact
dangling links after interruption following quarantine. Unmarked, mismatched or
unsafe partials refuse; a present uv receipt stays on strict completed-environment
validation rather than the partial-recovery path. Quarantines are retained, not
automatic cleanup targets.

The attempt marker is service-owned admission evidence, not proof against
replacement by that same service UID. Root-inode binding and tree checks do not
establish full mount/bind-mount exclusion or atomic race protection. Completed
release replacement/rollback retention is separate from partial recovery; do not
infer that every prior same-runtime environment survives uv upgrade. These source
boundaries require review and operator qualification, not stronger authenticity or
rollback claims from fixtures.

Service-phase reporting reduces `RESULT: changed ...` to `RESULT: changed`, admits
only fixed result/harness records, and screens helper failures instead of replaying
captured output. These source behaviors and local fixtures are not live recovery,
unchanged-rerun or restart qualification; those remain operator-only checks.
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

For 0.27.0, step 63 additionally applies the audited private runner native relay
filter correction (`provision_native_web.py`). It exposes all three web builtins
only when registered by the agent spec, preserving unrelated tools and excluding
`sys_os_*`. Original and exact managed source hashes are admitted; foreign drift
or another release refuses, with no relaxed adoption. Atomic source publication
preserves mode; the normal runner activation receipt fingerprints the helper,
including its patch bytes, and apply also checks reused private environments.
No dispatch, mandatory server sandbox, provider/auth wiring or coordinator image
is patched. The existing researcher inherits static harness/sandbox fields and
the existing spawn/native launch path resolves session model and runner inference
bindings; see [provider contract](provider-provisioning.md).
Operator apply/restart is still required, followed by restarting existing native
CLI/relay sessions or creating new sessions to rebuild their tool catalog. Offline
schema/mocked-dispatch tests do not qualify live search/read services, child-model
authentication, native provider compatibility or sandbox enforcement.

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
Full root runs order 15 before 25 before 63, with optional 38 between 25 and 63;
`--from 25` omits 15, single 63 runs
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

## Shared Playwright

Root `38-playwright` is the sole active shared owner of OS dependencies,
`@playwright/test`, official `@playwright/mcp` and their matching
Chromium, Firefox and WebKit revisions under `/opt/bootstrap/playwright`. The MCP
package uses a different engine/revision set from the test CLI; do not deduplicate
them or substitute project browsers. Root `06-playwright-deps.disabled` and user
`39-playwright.disabled` are retired and their old selectors must error, not run
all steps or silently succeed. Existing user packages/caches remain installed;
project-local packages/browsers remain project-owned. User cache maintenance must
not touch the shared trees or restore them through a user install.

### Offline Source Checks

From `/home/luke/bootstrap`, as non-root with an existing `$HOME/.tmpdir`:

```bash
/usr/bin/python3 -B -m unittest discover -s init.d/38-playwright/tests -v
/usr/bin/python3 -B tests/test_omnigent_capabilities.py
/usr/bin/python3 -B tests/test_playwright_runners.py
bash user/init.d/30-scripts/tests/playwright-cache.sh
bash init.d/63-omnigent/tests/test-provisioning.sh
```

The aggregate requires the existing
`$HOME/.local/share/uv/tools/omnigent/bin/python` and `/usr/bin/systemd-analyze`;
do not install prerequisites from an agent session. The new-step fixtures require
system Python's Linux memfd support and stub provisioning/launch commands. Cache
tests stub deletion and retain synthetic scratch. These checks qualify source
orchestration, not real installation, browsers, kernel confinement or live callers.

### Operator Opt-In And Ordering

Operators, not agents, merge the capability opt-in and optional reproducibility
pins below into the runner-selected host
config (`<hostname>.conf.yml` takes precedence over `bootstrap.conf.yml`), preserving
all unrelated values and extras. Do not copy over an existing human config:

```yaml
capabilities:
  playwright: true
versions:
  playwright: "1.66.1"
  playwright_mcp: "0.0.88"
```

Omitted version keys independently resolve the newest stable official npm release
for each package; explicit exact pins are honored without a hardcoded pair restriction.
The example pins are historical, not qualification of newer versions. Resolution
and subprocess errors require contextual safe sanitized diagnostics, never secrets.
Existing 0.27.0/offline evidence does not qualify newer releases or live behavior.

Exact unchanged package selections can reuse authentic local selection/completion
evidence without npm registry access. Local ownership, installed-content fingerprints,
package/engine/browser identities and the matching Node/platform selection are
still checked. Legacy completion evidence requires a registry-backed apply to
publish the stronger receipt; consumers refuse it until migration. Legacy apply
validates metadata without executing retained package code before registry/integrity
admission. Fresh, changed and floating selections still resolve
registry metadata; registry failure never authorizes adopting unknown packages.

Apply reconciles bubblewrap and selected-engine OS dependencies even for completed
releases. This apt reconciliation can require network despite npm-offline package
reuse. Provenance-marked interrupted releases are retained in quarantine and rebuilt
without executing partial installed code; unmarked legacy or tampered partials
remain operator-review-only. Preserve quarantine/rollback trees for reviewed recovery;
these changes do not make OS package mutations transactional.

Omitted/false `playwright` skips provisioning, never uninstalls. It requires neither
`dev`, Docker nor Omnigent. Root 25 runs for `playwright OR omnigent`; Omnigent still
requires Docker, including direct 25 invocation and when both consumers are enabled.
General `.requires` semantics remain AND. Independent 38 requires an existing
validated shared Node record (Node >=20), not Python or step 15; it never executes
25, falls back to system Node/nvm, downloads on launcher invocation or activates
services. Admit only supported Debian/Ubuntu platforms and usable unprivileged
namespaces; no platform override or unconfined fallback.

DNS admission binds only the resolved `/etc/resolv.conf` file read-only, never
`/run` or a resolver runtime directory. The exact systemd-resolved targets
`/run/systemd/resolve/{resolv.conf,stub-resolv.conf}` and their immediate directory
may be owned by root or the `systemd-resolve` system account. Their no-follow
metadata must remain consumer-readable, non-group/world-writable and free of
special modes; the file must be regular and single-link, the directory real,
and `/run/systemd` and its ancestors still root-owned and safe. Other targets
retain strict root-owned admission. This DNS-data exception does not relax
shared runtime ownership or admit resolver sockets/state. Live DNS/browser
compatibility remains part of operator acceptance.

Manual operator commands, working directory `/home/luke/bootstrap`, after reviewing
existing ownership, compatible retained runtimes and a protected rollback checkpoint:

```bash
sudo ./init.sh 25-node-runtime
sudo ./init.sh 38-playwright
```

Expected: validated root-owned shared Node, pinned immutable CLI/MCP/browser trees,
then a validated published selection and shared wrappers. No Omnigent activation.
Missing Node must fail with step-25 guidance. A failed installation/publication must
retain the previous valid selection and old trees. OS package changes are not
transactional. After synthetic non-root acceptance, repeat these single-step
commands separately to qualify unchanged reruns. On a disposable host, separately
exercise `sudo ./init.sh --from 25` only after reviewing every later enabled step:
resume is not a Playwright-only command and may activate 63.

When both consumers are enabled, the explicit sequence is root `25 -> 38 -> 63`
(after Omnigent's separate Python/Docker prerequisites). Run
`sudo ./init.sh 63-omnigent` only under its separate deployment gate; 38 itself
does not register an MCP, install a transport/service or change runner/coordinator
configuration. Shared wrappers do not replace user `playwright` or project-selected
revisions. Disabling/re-enabling, controlled Node/package changes, interrupted
publication, reboot and retained-selection rollback need separate operator checks.
Never delete old releases to force a rerun or claim automatic OS dependency rollback.

`bootstrap-playwright test [args]` and `bootstrap-playwright --help` invoke the
exact selected native test CLI as the non-root caller, with a scrubbed environment,
private HOME/tmp scratch under the caller's provisioned `HOME/.tmpdir`, and the
selected browser cache. Native project tests can access the caller's project
workspace and are **not MCP-confined**; do not run untrusted project code or infer
MCP isolation from their success. Only the `test` subcommand accepts test arguments;
install, uninstall and general command passthrough are refused. Confined CLI smoke
and selector-only MCP remain separate entrypoints without caller workspace grants.

### Matched Checkpoint And Rollback

These are manual root operator actions only, working directory
`/home/luke/bootstrap`. Before upgrade, qualify the current selection through
non-root inventory, all three smoke/client runs below, and its ownership/link
admission. Review the retained Node/release/launcher identities, verify all four
checkpoint sources are root-owned regular single-link files with safe parents,
and verify `/var/lib/bootstrap-playwright-checkpoints` is absent or a safe
root-owned directory. No live clients, installer or other state writer may run
during checkpoint/restore. Stop clients gracefully; 38 has no service to stop.

For an existing qualified installation, preserve the matched set in a new protected
checkpoint, not a user-writable location (fresh installation has no old checkpoint):

```bash
sudo install -d -o root -g root -m 0700 /var/lib/bootstrap-playwright-checkpoints
checkpoint="/var/lib/bootstrap-playwright-checkpoints/$(date -u +%Y%m%dT%H%M%SZ)"
sudo mkdir -m 0700 -- "$checkpoint"
sudo cp --preserve=mode,ownership,timestamps --no-dereference -- /opt/bootstrap/playwright/selection.json /opt/bootstrap/playwright/dispatch.py /usr/local/bin/bootstrap-playwright /usr/local/bin/bootstrap-playwright-mcp "$checkpoint/"
```

Expected: a new root-only checkpoint containing `selection.json`, `dispatch.py`
and both wrappers, with their original safe metadata. If mkdir fails, stop; do
not reuse/overwrite a checkpoint. Retain its exact path outside chat/log artifacts.
Immutable launcher bundles are
`/opt/bootstrap/playwright/launchers/SHA256/{playwright.py,runtime.py,smoke.cjs}`;
retain these and every referenced Node/release/browser tree in place. Never restore
selection alone across a dispatcher/wrapper change or replace immutable trees.

For rollback, set `checkpoint` to the exact reviewed protected checkpoint path.
Verify the complete matched set, referenced trees and destination parent ownership
again; refuse links/foreign files, incompatible OS dependencies, missing retained
trees or leftover `.rollback` staging files. Do not proceed with active consumers
or provisioning. Stage each regular file in its protected destination directory;
restore dispatch/wrappers first and publish selection last:

```bash
sudo install -o root -g root -m 0644 "$checkpoint/dispatch.py" /opt/bootstrap/playwright/.dispatch.rollback
sudo mv -T -- /opt/bootstrap/playwright/.dispatch.rollback /opt/bootstrap/playwright/dispatch.py
sudo install -o root -g root -m 0755 "$checkpoint/bootstrap-playwright" /usr/local/bin/.bootstrap-playwright.rollback
sudo mv -T -- /usr/local/bin/.bootstrap-playwright.rollback /usr/local/bin/bootstrap-playwright
sudo install -o root -g root -m 0755 "$checkpoint/bootstrap-playwright-mcp" /usr/local/bin/.bootstrap-playwright-mcp.rollback
sudo mv -T -- /usr/local/bin/.bootstrap-playwright-mcp.rollback /usr/local/bin/bootstrap-playwright-mcp
sudo install -o root -g root -m 0644 "$checkpoint/selection.json" /opt/bootstrap/playwright/.selection.rollback
sudo mv -T -- /opt/bootstrap/playwright/.selection.rollback /opt/bootstrap/playwright/selection.json
```

Stop on any failed command and keep consumers stopped; this matched multi-file
restore is not crash-transactional. Expected after all commands: old selected
identities with the matched dispatcher/wrappers. As non-root, rerun inventory,
all three CLI smoke/client checks and compare to the qualified checkpoint before
resuming callers. No runtime selection, Omnigent service/config, user package or
project lockfile is changed. No automatic old-tree, checkpoint or OS package
cleanup/downgrade occurs. A fresh failed install without a valid checkpoint must
remain unavailable rather than adopt foreign state or enable a retired owner.

### Synthetic Non-Root Acceptance

Run as an ordinary non-root operator from `/home/luke/bootstrap`, never as root
or through a live agent/provider session. Use only synthetic fixtures, not real
credentials, existing private files or production pages. These are native stdio
acceptance callers, not Kilo/Omnigent integration:

```bash
id -u
bootstrap-playwright inventory
bootstrap-playwright --version
bootstrap-playwright smoke chromium
bootstrap-playwright smoke firefox
bootstrap-playwright smoke webkit
python3 -B init.d/38-playwright/acceptance.py --browser chromium
python3 -B init.d/38-playwright/acceptance.py --browser firefox
python3 -B init.d/38-playwright/acceptance.py --browser webkit
```

Expected: nonzero UID; exact package/engine/browser inventory from the retained
selection; CLI smoke success for all three browsers. The source-owned client uses
`/usr/local/bin/bootstrap-playwright-mcp` by default (`--launcher` accepts an
explicit wrapper path), selects only the fixed browser enum and exercises two
independent stdio clients. Require initialize/catalog, synthetic navigation,
snapshot, normal click/form interaction, inline screenshot and close; second-client
state must remain independent and child processes must exit. It deliberately uses
`browser_run_code_unsafe` only against its synthetic workspace/private sentinels
and shared/runtime write probes to qualify confinement despite accepted server
code. All excluded reads and admitted-tree writes must refuse; a catalog or normal
navigation alone is not containment evidence. Require environment/FD non-exposure
and launcher EOF cleanup, not merely a successful process exit. The client emits
`PASS chromium`, `PASS firefox` or `PASS webkit` with a check summary and a retained
synthetic scratch path; require zero exit status too, since EOF cleanup follows the
summary. It closes browsers and stdio and requires launcher exit. Synthetic scratch
is deliberately retained under `HOME/.tmpdir` for the provisioned tmpfiles policy;
do not shell-delete it or confuse that retained fixture with MCP disposable state.

Check shared inventory again after acceptance. Separately qualify missing
bubblewrap/namespace refusal on a disposable VM without weakening host protection,
Chromium's own sandbox, and Firefox/WebKit behavior. Accessible admitted mounts and
loopback/private/internet networking are accepted exposure, not denial claims.
Source/offline fixtures do not establish these kernel/browser results; installation,
rerun, reboot, recovery and containment remain operator-pending until recorded.

### Accepted Exposure And Agent Restrictions

The official MCP catalog retains `browser_run_code_unsafe`. It executes arbitrary
JavaScript in the **server process**, not just the browser page: assume it can read
every admitted mount, spawn available executables, modify disposable state, download
code, create listeners and reach available loopback, private-network and internet
endpoints. Normal fixed browser startup options do not constrain arbitrary server
code or its children. Origin filters are not network isolation; stronger network
isolation is outside this milestone. No credential-bearing Unix sockets are admitted.

Bubblewrap must protect excluded caller workspace/home and runner config/data/auth,
keep admitted runtime/browser/system trees read-only, clear caller environment and
extra file descriptors, and give each client disposable HOME/temp/output. Chromium's
own sandbox must also be explicitly enabled, with nested user namespaces retained;
Firefox/WebKit require separate qualification without Chromium-specific guarantees.
Missing bubblewrap or unusable namespaces must refuse, never retry unconfined or
with `--no-sandbox`. Inline screenshots are supported; persistent profiles and
workspace download/upload integration are deferred.

Recommended exact agent instruction for a separately approved caller migration:

```text
Do not call browser_run_code_unsafe. Use normal Playwright browser tools for
navigation, snapshots, clicks, forms and inline screenshots. Do not use another
tool, script, subprocess or downloaded code to bypass this restriction. Do not
read or transmit credentials/private host state, probe loopback or private-network
services, create listeners, attach external browsers, or request persistent
profiles or broader filesystem access. If the task needs any of these operations,
stop that operation and report the required separate approval.
```

These instructions are defense in depth, not an enforced security boundary.
Verified client-side call denial may supplement them; hidden catalogs and unverified
permissions do not remove unsafe server-code capability. The synthetic operator
acceptance below deliberately invokes that tool to test confinement; it is not
permission for ordinary agents to bypass the recommended restriction.

### Caller And Integration Gate

Existing Kilo MCP callers, agent definitions and human configs remain unchanged.
The approved Omnigent integration uses official HTTP transport, not a protocol
bridge or upstream patch. With both `capabilities.playwright` and
`capabilities.omnigent` enabled, explicit root step 63 provisions the native
`bootstrap-playwright-mcp.service`, a dedicated internal `bootstrap_playwright`
Docker network, an endpoint-specific nftables INPUT guard and a read-only
`/opt/infra/omnigent/mcp-registry.yaml` catalog. Only the coordinator joins the
additional network; Caddy's networks and unrelated firewall tables are unchanged.
The service binds only that network's discovered host gateway on fixed TCP 8931.
The dedicated nftables guard admits its bridge and host loopback and drops other
ingress to this endpoint. A narrow UFW allowance additionally admits TCP 8931 from
the dedicated subnet/interface to its gateway; an early nftables `accept` alone
does not bypass UFW's later default-deny INPUT processing.
Trusted root/Docker operators can join that network. This is not authentication.

`bootstrap-playwright-mcp-http PRIVATE_GATEWAY 8931` is the fixed Chromium service
entrypoint. It retains the stdio launcher's clean environment, sealed configuration,
read-only mounts and bubblewrap confinement, but runs a long-lived official HTTP
server. No service/runtime download occurs at invocation. The registry allowlist
excludes server-process `browser_run_code_unsafe` and workspace file uploads;
the upstream tool still exists and confinement must withstand arbitrary server code.

The `playwright` service is selectable per session in the composer, or through
Omnigent's documented `--mcp-service playwright`; it is not automatically attached.
The registry receives no tokens (`auth: none`) on its private transport. The existing
mandatory coordinator sandbox is unchanged. Built-in Omnigent browser enablement
is not part of this integration.

### Operator Integration Rollout

Run only as a human operator, from the repository root, after reviewing protected
backups and explicitly enabling both capabilities in the selected host config:

```bash
sudo ./init.sh 25-node-runtime
sudo ./init.sh 38-playwright
sudo ./init.sh 63-omnigent
sudo systemctl status bootstrap-playwright-mcp.service
sudo nft list table inet bootstrap_playwright_mcp
```

Expected: the service completes an MCP initialization/catalog readiness probe on
the dedicated gateway, the ingress guard and narrow UFW allowance are present,
and the composer offers `playwright`. An active systemd unit alone is not MCP
readiness. Do not publish Compose configuration,
service journals or browser output containing sensitive data. As a non-root human,
check `bootstrap-playwright inventory` and select `playwright` in a new session.
Use synthetic browser content to exercise catalog, navigation, snapshot, click/form,
inline screenshot and close through actual separate Omnigent tool calls. Verify
unsafe server-code tool calls are refused by the registry, not merely hidden.

**Known limitation:** Omnigent 0.27.0 creates a fresh upstream MCP session per registry
operation and does not forward Omnigent session identity. Official isolated HTTP
clients do not prove continuity across those calls. User approval defers this
qualification until deployment; it does not establish successful browser behavior.
Test two concurrent Omnigent sessions, state separation, cleanup/reconnection and
failure behavior. Do not use real credentials or private authenticated browser
state before qualification. Do not switch to shared/persistent profiles to conceal
failed continuity, or claim isolation from separate tabs/catalog selection.

The prior shared-launcher containment/namespace acceptance remains required. Also
verify the endpoint is unreachable from non-admitted interfaces, ordinary reruns
do not restart an unchanged MCP service, and reboot restores the guard before
the MCP listener. Inspect actual `nft -j` output on the deployed nftables version;
mocked echo-back fixtures do not qualify the guard's structural readback admission.
Exercise interrupted enable/disable recreation and service-file upgrades, including
superseding an interrupted target with a new target or reviewed rollback.
Offline tests do not establish these packet paths, reboot or namespace behavior.
Disabling a capability removes registry attachment on explicit 63 but
does not uninstall or automatically stop the retained service/network. To retire
the service, the operator explicitly stops/disables it; retain files and packages
for reviewed rollback. Runtime-only step 25/38 never activates this service.

## References

- Provider contract: `provider-provisioning.md`.
- Human access: `host-model.md#host-access-contract`.
- Central Caddy and private routing: `../docs/central-caddy.md`, `../docs/private-dev-routing.md`.
- Existing native firewall operations: `../init.d/62-firewall-rule/OPERATIONS.md`.
- Selected release: https://github.com/omnigent-ai/omnigent/tree/v0.27.0/deploy/docker
