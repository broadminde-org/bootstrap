# Omnigent Linux Deployment

Disposition: active deployment contract. Shared-runtime source and offline
integration checks are complete; exact evidence is recorded in
[`Omnigent Shared Runtime Migration`](../.kilo/plans/1798355704094-omnigent-shared-runtime-migration.md).
Live service, Caddy packet-path, HTTPS/UI/API and reboot acceptance remain operator
milestones; no installed or running service is qualified here.

Entry points, all manual operator commands from the repository root:
`sudo ./init.sh 15-python-runtime`, `sudo ./init.sh 25-node-runtime`, then
`sudo ./init.sh 63-omnigent`. The selectors are independent: 63 requires existing
validated selections and installs neither prerequisite. `user-run.sh` is an internal
service-account phase installed under `/usr/local/lib/bootstrap/omnigent`, not a
second operator entry point. No numbered step executes another, directly or through
a runner. Deploy-user steps 20/35 and their tooling remain unchanged.
Provider provisioning is specified in `provider-provisioning.md`.
Agents must never execute privileged provisioning. The automatic local worker
contract below does not establish live acceptance.

## Scope And Installation Contract

- Root 15/25 each require `omnigent`, install immutable root-owned uv/managed
  CPython and official Node distributions under `/opt/bootstrap/runtimes`, and
  atomically publish validated root-owned `0644` `python.json`/`node.json` records.
  Records are data, never shell-sourced. Runtime steps never control services.
- Root 63 installs bubblewrap and creates or strictly validates the locked,
  nologin system accounts `omnigent` and `omnigent-runner`, each with a private
  primary group and no supplementary groups. It snapshots existing validated
  runtime selections (CPython 3.12+) and passes absolute runtime paths through a
  scrubbed `runuser` environment; it never installs runtimes or runs other steps.
  Disabling `omnigent` does not uninstall anything or stop existing services.
- Each identity owns `HOME/tools/python-FULL` (including private `bin`),
  `HOME/cli/node-vFULL`, Omnigent tool/native harnesses and private uv/npm caches.
  Selected root uv/CPython/Node are immutable and service-readable, never
  service-writable. Installation uses unpinned
  `uv tool install --upgrade`, copy link mode, no interpreter download and no
  forced replacement. Neither service shares writable tool or application state
  with the deploy user or the other service. `UV_TOOL_DIR`/`UV_TOOL_BIN_DIR` are
  private; `npm_config_prefix` selects the private CLI prefix. Unit PATH is private
  CLI bin, private tool bin, immutable Node bin, immutable uv bin, then system bins.
  No OS Python replacement, global PATH/profile change or shared writable app env.
- Root installs immutable helper code compare-before-write beneath
  `/usr/local/lib/bootstrap/omnigent`, with no tests, secrets or full repository
  copy. Services and integrated prestart need neither repository nor human homes.
  Deploy-user uv/Python, Ruff, nvm, developer npm tools, profiles, projects and
  lockfiles are unchanged by these root runtimes.
- Root owns `/etc/systemd/system/omnigent.service` (`User=omnigent`) and
  `omnigent-host.service` (`User=omnigent-runner`), enabled for `multi-user.target`.
  Server state is under `0700` `/var/lib/omnigent`; runner state is under `0700`
  `/var/lib/omnigent-runner`. Each has `config` and `data` subdirectories selected
  by `OMNIGENT_CONFIG_HOME` and `OMNIGENT_DATA_DIR`, plus `0600` `config/env`.
  Runtime directories are `/run/omnigent` and `/run/omnigent-runner`.
- Both units use `ProtectHome=true`, `NoNewPrivileges=true`, `PrivateTmp=true`,
  `ProtectSystem=strict`, `UMask=0077` and `ReadWritePaths=` limited to their own
  home/runtime. Human administration uses root service management; there are no
  shared read groups or human-home credentials.
- Compare-before-write, systemd unit verification, reload only on unit change,
  same-endpoint restart on the owning selected runtime/tool/provider/unit/helper
  or root-projected environment change, and no restart on an unchanged
  health-qualified rerun. Missing/mismatched activation receipts can require a
  recovery restart even without current-run installation changes.
  Foreign units/drop-ins/listeners are refused, never adopted
  or killed. Native harness readiness (tmux 3.3+ and bubblewrap) is separate from
  web readiness; verify bubblewrap non-privileged with `bwrap --version`.
- This supports new/rebuilt installations only. Existing deploy-user
  `~/.omnigent` state or legacy user units conflict and refuse before account or
  service mutation; legacy services, files, databases and registrations are not
  read, copied, chowned, stopped or repaired. Within the new layout, reruns
  preserve provider/user extras, runner tokens and host ID. No password reset or
  account recovery is attempted.
- Root's trusted system Python/PyYAML projects only `omnigent.providers` and
  `omnigent.inference` plus whitelisted resolved inputs from the runner-pinned
  config/adjacent `.env` into private service-owned `0600`
  transient `config/.bootstrap-input.json`. Server input alone may contain the paired
  existing admin seeds; runner input contains only provider values and rejects
  direct/aliased admin references. Neither service receives the host config path,
  full `.env` or ambient unrelated secrets. Missing system `python3-yaml` currently
  fails root config/input preflight before account/application mutation, with
  guidance to install it manually, never through a user/service phase.
- After server readiness, root projects only the existing human admin-seed
  username/password into a separate runner-owned non-linked `0600` handoff
  (`config/.runner-invite`, a retained internal pathname, no longer an invite).
  The helper uses `/auth/login` with `issue_refresh: true` for the configured
  existing human account, not `/auth/register` or `/auth/invite`. The password
  is transient, never argv/logs, provider snapshots or native-child env; cleanup
  removes the handoff before starting the host. The human JWT/refresh grant and
  admin authority persist in `/var/lib/omnigent-runner/data/auth_tokens.json`,
  expressly approved by the user. Matching grants/host ID are reused; cross-owner
  state refuses pending reviewed operator migration, without reset/deletion.
  Linux service/session/child identity remains `omnigent-runner`. Human UI access
  and unchanged rerun/reboot acceptance remain operator work; see
  `host-model.md#host-access-contract`.

Root `05-packages` owns the trusted `python3-yaml` dependency; step-63 failure
guidance names `sudo ./init.sh 05-packages` from repository root. The explicit apt
command in the rollout examples is an independent manual alternative, not an
implicit service installation.

Private input snapshots and enrollment handoffs are removed by identity-bound exit
cleanup, not retained configuration. Interrupted runs may leave them behind;
unexpected existing handoff paths refuse with operator-review guidance rather
than being overwritten or automatically adopted. Persistent root environment
files, activation receipts and application config/token state are separate.

The private application `config/env` remains service-owned. System units instead
load root-owned `0600` `/var/lib/bootstrap-omnigent/server.environment` and
`runner.environment`, generated directly from the same trusted root projection
(server seeds only on server, runner providers only). Root never reads these values
back from service-writable snapshots or `config/env`. Integrated root
`+ExecStartPre` uses isolated system Python (`-I`) and must not inherit a
service-controlled environment file; otherwise application state could inject
environment into the privileged gate. Root environment bytes participate in the
owning service's activation receipt.

Root-owned `0600` `server.applied.sha256`/`runner.applied.sha256` under
`/var/lib/bootstrap-omnigent` record each service's health-qualified desired
tool/CLI/config/unit/helper state. An interrupted update retains restart intent
until the matching service qualifies; a first managed active installation with no
receipt may need one restart. Verified units publish atomically, with unit-specific
`.reload-pending` markers retaining daemon-reload intent. Do not delete these
receipts to force a no-op rerun; they do not prove live operator acceptance.

### Version Selection And Switching

Real `EE_UV_VERSION`, `EE_PYTHON_VERSION` and `EE_NODE_VERSION` environment overrides
precede the runner-selected conf's existing `versions.uv/python/node`, then `latest`.
Python accepts numeric major/minor/exact requests and reuses matching managed
CPython without incidental patch upgrades; `latest` resolves only from the selected
uv's stable CPython catalog. Shared Node supports exact/partial requests; `latest`
selects the newest stable release actually marked LTS in the official index. No
guessed versions or silent fallback. User-tier nvm behavior is unchanged.
Valid alpha/RC entries in the official Node index are skipped for all requests;
malformed entries still fail. A mixed stable/prerelease index is supported without
allowing prerelease installation or relaxing the `latest` LTS requirement.

Step 15 prepares uv's empty root-owned, single-link `python/.lock` as `0644`
without replacing its inode. uv creates that file as `0666` (older versions:
`0777`), ignoring umask; only the exact validated coordination file is normalized.
Foreign ownership, links, nonempty contents and unsupported modes refuse without
repair. Managed minor-version aliases are resolved to validated canonical CPython
trees; records contain canonical executable paths, never aliases.

If a partial run installed CPython but failed on `python/.lock`, the operator can
retry `sudo ./init.sh 15` from the repository root with the corrected source. The
same version request reuses a matching managed interpreter and publishes the
selection without deleting or redownloading it. Do not manually delete locks or
recursively change permissions. Verify non-privileged metadata with:

```bash
stat -c '%U:%G %a %h %n' /opt/bootstrap/runtimes/python/.lock /opt/bootstrap/runtimes/python.json
```

Expected after successful retry: root-owned `0644` lock with one link and a
root-owned `0644` selection record. A successful step 15 does not qualify services.

A full `sudo ./init.sh` runs selected root steps in numeric order, including 15
before 25 before 63. `sudo ./init.sh --from 25` skips 15 and may reach 63 with a
missing Python selection; single 63 skips both runtime steps. Missing/invalid
records must fail with guidance, not trigger implicit provisioning. Runtime-only
updates publish selections but leave active services untouched until explicit step
63 provisions the selected private application environments. Keep old immutable
runtimes, private tool environments and CLI prefixes; there is no automatic pruning.

### Native Codex Provisioning

Optional `Azure_Kimi`/`Azure_Claude` entries declare `optional: true`, stripped
before native parsing. The renderer skips missing/empty referenced inputs and
removes previously owned skipped entries/env references without uninstalling
CLIs. Invalid present configuration fails; GPT remains required. Its single
readiness decision selects owned private-prefix Pi installation for Kimi and
emits `claude-native` for ready Claude. The helper validates the owned
tool-bundled Claude SDK executable with an explicit-path version probe, then
exposes a symlink at owned private CLI `bin/claude`. Missing/incompatible bundles
and foreign managed-slot occupants or selected-executable shadowing refuse;
unrelated lower-priority CLIs are retained. No vendor/global install runs. Server and
runner each use their own private CLI/tool PATH. Native generic anthropic providers set
`base_url` and `apiKeyHelper` in protected invocation settings, never global
credential config. No first-party login is needed on the credential-ready
configured path. Live Azure auth headers/model compatibility remain unproven.

The private CLI prefix's service-owned `0600` `.claude-exposure.json` records the
exact SDK target and pending replacement. A Python-only switch with unchanged Node
prefix may relink only the recorded validated old service-owned versioned SDK to
the newly validated tool SDK. Interrupted recorded old/new states are recoverable;
missing/mismatched/unsafe receipts and arbitrary same-home links refuse. Old tool
trees are retained. An exact already-current SDK exposure may acquire its receipt;
this is not general legacy executable adoption.

Approved scoped defaults leave Azure_AI `default: true`, set Azure_Claude
`default: anthropic` and Azure_Kimi `default: pi`; Pi must not fall back to
Claude. The main native Claude picker is distinct from the `claude-sdk` agent.
New sessions explicitly select Azure_Claude and its deployment model, or Pi and
its Kimi shortlist. Offline probes do not qualify native execution, model calls
or live worker behavior. See `provider-provisioning.md`.

### Mandatory Server Sandbox Baseline

Step 63 always renders server-wide `policies.admin__bootstrap_sandbox` into the
server identity's `config/config.yaml`, even without selected providers. The
system service explicitly passes `--config /var/lib/omnigent/config/config.yaml`;
config-home alone does not supply server default policies. This is not an
agent-only guardrail or runner-local policy. Existing providers, inference,
unrelated config and policies are preserved; the owned policy is reconciled last
in the server mapping and parsed before publication. Config changes participate
in existing changed-only activation. The static policy body is owned by tracked
`init.d/63-omnigent/server-config.yaml`, installed beside `render_config.py` as
root-owned `0644` data. The renderer loads this sibling only for the server and
refuses missing, malformed or unsupported fragments before publishing outputs.
Fragment bytes/mode participate only in server activation intent, not runner
restart detection. There are no new deployment keys, fallback policy or opt-out.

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

Verified against locally installed **Omnigent 0.27.0** source and offline
parser/transform tests, not just the adjacent `0.28.0.dev0` checkout. The function
transforms `sys_agent_start` and merges existing sandbox options. Explicit empty
read/env lists clear inherited agent grants; omission would retain them.
`write_paths: ['.']` replaces directory grants with a persistent workspace bind,
not copy-on-write. Empty `read_paths` adds no extra roots but does not remove
default system/toolchain, executable or workspace visibility. Other options,
including `write_files`, hidden-file allowances and `egress_rules`, remain
inherited. Bootstrap adds no egress restrictions; `allow_network: true` neither
clears existing egress rules nor guarantees direct access in every adapter.

Native Claude Code (`claude-native`, not the SDK agent), Codex and Pi use the
runner's native terminal launch path and active sandbox launcher. Runtime,
bridge and credential setup can add internal grants independently of the policy;
Pi's inner adapter also grants npm resources and `.pi` state. This is not an exact
filesystem/env ceiling. Unsupported harness features can refuse startup.
Supervisor processes and in-process MCP tools are not automatically contained
by the child sandbox; systemd identity hardening is separate. Other policies can
further transform launch data. Recheck semantics after unpinned upgrades.

Operator-only acceptance on a disposable host, repository-root working directory:
run `sudo ./init.sh 63-omnigent`, then repeat it. Expect changed server config/unit
activation followed by no restart on an unchanged health-qualified rerun.
Non-privileged checks: `systemctl show omnigent.service -p ExecStart -p ActiveState`
and `systemctl is-active omnigent.service omnigent-host.service`. Through the
intended human UI account, create fresh native Claude, Codex and Pi sessions;
inspect effective sandbox launches, verify workspace writes persist and
ungranted paths remain unavailable, and exercise the selected providers. Check
startup refusal with unavailable bubblewrap/user namespaces rather than an
unsandboxed fallback. Review inherited options, internal grants and MCP execution
separately. Offline tests do not qualify live enforcement, model connectivity,
human UI access or reboot behavior. Agents never run these operator tests.

Each service-account phase uses its own installed Omnigent tool interpreter and its
`harness_cli_installed("openai")` compatibility gate. Compatible private-prefix
Codex installations are retained; otherwise `try_install_harness_cli("openai")`
installs or upgrades the owned npm package. Omnigent owns supported version
constraints, not a bootstrap version pin. Foreign executables, packages or npm
prefixes are refused without replacement. API and installer failures are fatal.
A fresh uncached compatibility probe is reported separately from server health
and connected-worker status; neither authentication nor a model call is tested.

The root-owned native worker system unit is reconciled only at the same endpoint
after ownership and foreign-drop-in checks. Its explicit PATH selects the runner's
private CLI/tool bins, then immutable Node/uv and system bins;
`npm_config_prefix` selects the runner's private CLI tree.
`EnvironmentFile=/var/lib/bootstrap-omnigent/runner.environment` uses
only root-projected runner provider credentials, with no secrets inline.
The runner never reads the adjacent `.env` or server files: root
projects provider-only JSON into runner-owned private `config/.bootstrap-input.json`,
consumed through the renderer's `--service-input` path without changing user dotenv
parsing or quote/backslash values. Only the enrollment helper receives a separate
transient human credential handoff; native children never receive its password.
Native Codex
consumes Omnigent's provider transport at runtime; provisioning never edits global
`~/.codex` configuration. Root reloads systemd only for unit changes and restarts
the worker for runner selected runtime/tool/provider/unit/helper or root-projected
environment changes, or missing/mismatched health-qualified activation receipts, preserving
endpoint, tokens and host ID. Unchanged provisioning creates no invite and avoids
either service restarting.

Operator acceptance must verify the printed fresh Codex readiness for each identity,
the selected worker PATH and protected env-file reference, stable host ID and
visibility/selectability for the intended human application account, a session on
the local host as Linux user `omnigent-runner`, an idempotent rerun, and identity
and access persistence across reboot. Current exclusive runner application
ownership does not meet this acceptance.
Live native model execution remains separate operator qualification, not an offline
test claim.

The verified foreground entry point is `omni server --host HOST --port PORT`.
Do not use `omni server --background`: the inspected upstream background helper
did not forward the requested endpoint. Do not use shell backgrounding or two
servers sharing application state.

## Endpoint Selection

`omnigent.port` defaults to `6767` and must be an integer in 1..65535. Empty or
omitted `omnigent.host` selects by topology; legacy wildcard/LAN/hostname binds
are refused before tool, provider, unit or service mutation.

```yaml
omnigent:
  host: ""
  port: "6767"
  caddy:
    mode: auto # auto | disabled | required
    hostname: "" # explicit canonical FQDN for integrated mode
    route_app: omnigent
    firewall_app: omnigent
```

- `disabled` selects `127.0.0.1` and skips Caddy discovery. An FQDN or non-default
  app identity is contradictory and rejected.
- `auto` with proven absence of `/opt/infra/caddy/central.json` selects loopback.
  Supplied integration settings in that state are rejected.
- `auto` with valid running discovery requires an explicit FQDN and integrates.
  Presence with incomplete configuration fails; it never falls back to a wildcard.
- `required` fails when discovery is absent or integration prerequisites are not met.
- Permission, symlink/file-type, malformed JSON, stopped or incompatible discovery
  is an error, not absence. `central.json` supplies presence/interface discovery,
  never topology or readiness proof.

Integrated mode uses only a native TCP backend on Docker's numeric **default-bridge
IPv4 gateway**. `caddy-route topology --json` freshly proves that gateway and bridge
interface, Caddy's edge-only static IPv4 address and the exact matching
`host.docker.internal` mapping. It never uses edge's gateway or loopback translation.
The private Caddy route has no source-IP restriction; NetBird ACLs select peers.
Source restrictions, when required, are separate operator-applied policy.

## Rollout Review And Backups

All elevated commands here are **manual operator actions**, never agent execution.
Use a disposable/rebuilt host or an operator-reviewed partial new layout. Reported
prior cleanup is not proof of absent accounts/data/units/listeners. From repository
root, inspect before changes (non-privileged where possible):

```bash
getent passwd omnigent omnigent-runner
getent group omnigent omnigent-runner
systemctl show omnigent.service omnigent-host.service -p User -p Group -p FragmentPath -p DropInPaths -p ActiveState -p ExecMainStartTimestamp -p NRestarts
ss -ltn 'sport = :6767'
stat -c '%U:%G %a %n' /opt/bootstrap/runtimes /opt/bootstrap/runtimes/python.json /opt/bootstrap/runtimes/node.json
```

On a fresh host missing entries are expected, not a reason to manufacture them.
With a configured non-default port, inspect that exact port instead. Private homes
require operator root inspection without reading or printing credentials:

```bash
sudo stat -c '%U:%G %a %n' /var/lib/omnigent /var/lib/omnigent-runner /usr/local/lib/bootstrap/omnigent
```

Expected new-layout identities are locked nologin system users, private groups/no
supplementary groups, private `0700` homes and root-owned helpers/runtimes. Foreign
accounts, units/drop-ins/listeners or unsafe partial ownership require review, not
recursive repair, account reset or legacy adoption. Establish application-consistent
database/state backups under a separately reviewed maintenance procedure before
switching an active installation; a raw copy of a live database is not acceptance.
Preserve unit/runtime/helper backups outside the repo, root-only. Example metadata/
artifact backup, repository root, after consistency review:

```bash
backup="/root/bootstrap-omnigent-backup-$(date -u +%Y%m%dT%H%M%SZ)"
sudo install -d -m 0700 "$backup"
for path in /etc/systemd/system/omnigent.service /etc/systemd/system/omnigent-host.service /etc/systemd/system/omnigent.service.d /etc/systemd/system/omnigent-host.service.d /opt/bootstrap/runtimes /usr/local/lib/bootstrap/omnigent /var/lib/bootstrap-omnigent; do
  if sudo test -e "$path"; then sudo cp -a --parents "$path" "$backup/"; fi
done
printf 'Retain recovery backup: %s\n' "$backup"
```

Expected: only existing artifacts copied with metadata; absent fresh-host paths
stay absent. Record the backup location and separate coherent state-backup receipt.
Do not publish backups, env/input snapshots, token files or logs containing secrets.

## Standalone Activation

1. Add `omnigent: true` under `capabilities:` in the target gitignored host conf.
   Use `caddy.mode: disabled`, or `auto` with central Caddy absent.
   Supply the existing admin seed credentials in that config's adjacent `.env`;
   they must authenticate the live account, not merely seed a fresh database.
2. **Manual operator commands, from the repository root:** install the trusted
   system parser if needed, publish runtime selections, then explicitly apply 63:

   ```bash
   sudo apt-get install -y python3-yaml
   sudo ./init.sh 15-python-runtime
   sudo ./init.sh 25-node-runtime
   sudo ./init.sh 63-omnigent
   ```

   Expected: validated immutable root runtime selections and bubblewrap are present,
   both root-owned system units are enabled, and the server is active. After server
   readiness, existing-human-account login starts the native host system
   service and verifies its connection using the approved human grant.
   Standalone never calls route or firewall registration CLIs.

3. Expected result: active system units with the server listening on
   `127.0.0.1:6767`. Verify:

   ```bash
   systemctl is-active omnigent.service
   systemctl is-active omnigent-host.service
   ss -ltnp 'sport = :6767'
   curl --fail http://127.0.0.1:6767/
   ```

Switching an active service between loopback and integration is an endpoint
migration, not an in-place restart. Before disabling integration, the operator
must deny the old private route, then stop Omnigent. Loopback activation removes
previous non-loopback access; prove that during acceptance.

## Central Caddy Preparation And Activation

Use synthetic FQDNs only in examples. The operator supplies the real canonical
lowercase FQDN, verifies recovery access and NetBird ACLs, and ensures central
Caddy is running. Root step 62 owns the shared firewall registry, derives and
preserves the root-owned Caddy caller identity from fresh sanitized topology,
reconciles owned nftables state, and enables the reconciliation timer and status
socket. Run `sudo ./init.sh 62-firewall-rule` before step 63 when that foundation
has not yet been provisioned. Step 63 then registers only the selected Omnigent
identities. Existing identity changes, incomplete registries and non-converged
state refuse rather than resetting protection. `OMNIGENT_CADDY_PREPARE` is retired.

### DNS-01 Certificate Prerequisite

Central Caddy uses its existing acme-dns DNS-01 issuer for every automatically
managed certificate and does not fall back to HTTP-01 or TLS-ALPN-01. For the
operator-selected Omnigent hostname, create a record in its **public authoritative**
DNS zone. For the synthetic example `omni.example.net` in zone `example.net`:

```text
_acme-challenge.omni.example.net  CNAME  <existing-acme-dns-account-fulldomain>
```

Use the account target printed by the existing
`/opt/infra/caddy/bin/acmedns-register` registration, or obtain it securely from
the protected `/opt/infra/caddy/acmedns.json` without publishing its contents.
Do not invent a target, register another account solely for this hostname, or put
credentials in bootstrap config. Existing registration output and protected local
state are authoritative; this document intentionally contains no live target.

Step 63 reads only the existing account's public `fulldomain` and prints the exact
required record before registration and again after activation. It queries the
public Cloudflare DNS-over-HTTPS resolver and reports one of:

- `public CNAME verified`: the exact target is publicly visible and Caddy can
  acquire the certificate automatically.
- `public CNAME is ABSENT or not yet visible`: the private service still starts,
  but HTTPS cannot work until the public authoritative zone is corrected.
- `public CNAME could not be verified`: the lookup failed, so certificate
  acquisition is explicitly unconfirmed.

These checks do not print the acme-dns username/password or other credentials,
and they do not replace live HTTPS verification. Central Caddy, not Omnigent,
acquires and renews the certificate and retries automatically after propagation.

The separate overlay DNS record for the operator-selected hostname supplies client
resolution to the NetBird service address. It does **not** replace the public
`_acme-challenge` CNAME that Let's Encrypt follows for DNS-01 validation. The
configured `dev`/`host` wildcard subjects do not cover this exact hostname, so do
not add it to wildcard configuration merely to obtain a certificate. Before
applying central Caddy's changed default or expecting Omnigent HTTPS, ensure the
central acme-dns credentials and this public delegation exist. Missing
prerequisites cause failed/pending issuance, never another challenge mechanism.

Certificate issuance is independent of network authorization: NetBird peer ACLs
and the native backend's Caddy-only `/32` policy remain separate controls. The
step does not install a Caddy source-IP gate. The operator separately accepts
NetBird's exact broad `wt0` external-chain INPUT bypass under NetBird ACLs, so
native isolation is not claimed to be exclusively Caddy-only or independently
verified. A publicly delegated challenge name does not itself establish access.

### Route And Service Activation

1. Configure `omnigent.caddy.hostname`, optionally new app identities, and leave
   `host` empty. Optionally inspect sanitized topology as the deploy user:

   ```bash
   caddy-route topology --json
   ```

   Expected: version 1 with a numeric default-bridge gateway/interface, `edge`
   Caddy network, static Caddy address, Caddy edge-bridge interface and identical
   host gateway. The default and edge interfaces are distinct identities.

2. **Operator root shell, from the repository root:** provision the shared
   runtime selections and firewall foundation if necessary, then run Omnigent:

   ```bash
   sudo apt-get install -y python3-yaml
   sudo ./init.sh 15-python-runtime
   sudo ./init.sh 25-node-runtime
   sudo ./init.sh 62-firewall-rule
   sudo ./init.sh 63-omnigent
   ```

   Step 62 is idempotent and preserves existing applications and tombstones. A
   fresh host without central Caddy defers registry activation; integrated mode
   requires running central Caddy and its fresh sanitized topology.

   Step 63 validates config, prerequisites, owned system-unit state, active
   endpoint and current listeners before registration. It freshly inspects
   topology and compare-before-writes non-secret 0600 policies under root-owned
   `/var/lib/bootstrap-omnigent/`. The firewall policy has owner `bootstrap`,
   purpose `caddy_host_backend`, the selected TCP port and Caddy interface, and
   exactly `<caddy_address>/32`; the route has an empty `allowed_sources` list
   (no Caddy source-IP gate) and a `host_tcp` upstream to the selected gateway/port.
   Root also requires active UFW and exactly one narrow allowance from the Caddy
   address to the selected gateway/port on Caddy's edge interface, marked
   `bootstrap Omnigent Caddy backend <firewall_app>`. Missing rules are added; duplicates and
   changed managed rules refuse. This is necessary because an allowed return from
   the app firewall continues into UFW's default-deny INPUT policy.

3. Integrated execution runs `firewall-rule validate` and `preview`, then
   `caddy-route validate-private`. Existing matching registrations converge;
   pending recovery, tombstones, denied routes and identity/source/interface drift
   refuse before mutation. The sole source-policy migration accepts the legacy
   exactly `100.64.0.0/10` gate at the same live private hostname and upstream and
   replaces it with the ungated form; other existing source changes still refuse.
   Registration order is `firewall-rule add`, the narrow UFW allowance, then
   `caddy-route register-private`, then a fresh strict root gate including UFW.
   A partial failure
   retains already registered protection and never installs/activates Omnigent or
   automatically denies/deregisters anything. Correct the reported cause and rerun
   the same command only while the selected identities remain eligible. A failed
   first route transaction can recover to `intent: deny`; the next run deliberately
   refuses that identity, so operator review and staged migration to a new identity
   are required rather than another same-identity registration attempt.

4. Only after that gate do the separate server and runner phases install/upgrade
   Omnigent, render their own providers and let root manage their system units.
   Root repeats the complete gate before tool/provider/unit mutation and immediately
   before server restart; integrated `ExecStartPre` uses systemd's `+` prefix to
   rerun the root-only app-firewall/route gate for recovery and boot. Root-only UFW
   inspection is not delegated to either service account; a missing UFW allowance
   fails closed at the packet path. Cached snapshots
   and CLI installation do not authorize activation. The listener must exactly
   match the selected numeric address before and after activation; wildcard, IPv6
   and additional sockets are refused.

5. Non-privileged verification. Set `firewall_app` to the configured
   `omnigent.caddy.firewall_app` (default `omnigent`), not a different existing app:

   ```bash
   firewall_app=omnigent # replace if the selected config uses a custom app name
   firewall-rule inspect "$firewall_app" --json
   caddy-route list --json
   systemctl is-active omnigent.service
   ss -ltnp 'sport = :6767'
   ```

   Expected: exact caller-only `/32` protection on Caddy's edge bridge and the
   default-bridge gateway listener, plus one ungated route to that endpoint.
   Root-side `ufw status numbered` must also show exactly one marked Caddy-address
   allowance to the gateway/port on that same edge interface.

## Endpoint Migration And Rollback

Runtime/application switching is separate from endpoint migration. Runtime steps
alone never stop/restart services; explicit step 63 consumes the new selection and
restarts only affected services. Before switching, retain old runtimes,
`HOME/tools/python-FULL`, `HOME/cli/node-vFULL`, unit/helper backups and coherent
application data backups. Review Omnigent/schema compatibility before rollback;
reselecting an old interpreter does not downgrade an unpinned application or undo
a database migration. A reviewed rollback must restore a compatible application,
runtime selection, private trees, units/helpers and data together as needed.
No automatic cleanup, account/password reset, host-ID change, database move or
route deregistration is provided. On partial failure, preserve state and diagnose
under operator authority rather than deleting old trees or retrying foreign state.

Private hostname/upstream identities and firewall owner/port/purpose are immutable.
An FQDN or upstream-address change requires a **new route app**; a port change
requires **both new route and firewall apps**. Never reuse/deregister old identities
or clear tombstones. Existing upgraded sessions may survive route denial until
Omnigent stops.

For each migration:

1. Operator applies terminal denial to the old route (`caddy-route deny OLD_APP`),
   then stops Omnigent (`sudo systemctl stop omnigent.service`), closing upgraded
   sessions. To roll back exposure, deny the new route before stopping its backend
   as well.
2. Update endpoint/FQDN and new app config.
3. Run `sudo ./init.sh 63-omnigent` from the repository root. It registers the new
   root-owned protection and private route before activation, retaining old
   deny/tombstone state. Same-endpoint unchanged reruns do not restart. Any active
   endpoint change is refused rather than migrated.

A failed preflight changes nothing and reports an already-running service without
claiming it was stopped or quarantined. Inspection is a point-in-time observation,
not a lifecycle lease; there is no activation-state database.

## Persistence And Acceptance

Root 63 enables both system units for `multi-user.target`; no lingering user
manager is used. Non-privileged status checks are `systemctl status
omnigent.service` and `systemctl status omnigent-host.service`. Boot persistence
requires a separate operator reboot test. The units use `After=`/`Wants=` for
`network-online.target`; `Restart=on-failure` provides retry, not readiness proof.

Offline entry point (ordinary user, never sudo):

```bash
bash init.d/63-omnigent/tests/test-provisioning.sh
```

The combined entry point covers both runtime installers, existing regressions,
picker, private inputs, native helpers and real copied orchestration behind
fail-closed mocks. It verifies both real unit templates with actual
`systemd-analyze verify` in standalone and integrated cases. The completed plan
records exact test/lint receipts and retained baseline diagnostics; none qualify
a live service. From the repository root, the operator runs
`sudo ./init.sh 63-omnigent`, then reruns the same command. Check
`systemctl is-active omnigent.service` and `systemctl is-active
omnigent-host.service`; the rerun must retain the same human-owned host and
create no duplicate registration or invite. Acceptance also requires visibility
and selectability in the intended human account's normal UI and a session on the
local host as Linux user `omnigent-runner`. Provisioning checks only the
human JWT/refresh grant and connection, not human UI access. Resolve any existing
cross-owner state through reviewed migration under `host-model.md#host-access-contract` before
rollout. Integrated enrollment uses the validated
HTTPS endpoint; standalone uses its selected loopback endpoint. A running unit
alone is not proof of a connected worker. Live step/rerun and ownership/connection
confirmation remain unperformed operator acceptance.

For native Claude/Pi acceptance, the operator runs the same step 63 command and
reruns it from the repository root. Expected: `claude-native` readiness for
credential-ready Azure_Claude, a compatible owned SDK target exposed at the
private CLI `bin/claude`, each service's own private CLI/tool PATH, and the same
connected human-owned local host after rerun. As root, inspect the per-identity links
and unit PATHs without printing credentials. New runner-owned native Claude
sessions explicitly select Azure_Claude/model and Pi sessions select the Kimi
shortlist; confirm Pi does not fall back to Claude and the configured
credential-ready path does not require first-party login. These checks are
distinct from the SDK agent. Actual model calls must separately qualify Azure
authentication headers and deployment-model compatibility; neither is proven.

Operator runtime-switch acceptance must additionally verify immutable root ownership
and denial of runtime writes, service/child UIDs, private CLI/tool/cache ownership,
denial of cross-service and human-home access, retention of old runtime/private
trees, and unchanged active services after runtime-only selectors. Record service
start timestamps/restart counts before runtime-only runs and before/after the
unchanged step-63 rerun with the non-privileged `systemctl show` command above.
Expected: runtime-only selectors leave service timestamps unchanged; an unchanged
63 rerun restarts neither unit and creates no invite or host-ID change. No active
unit, version probe or mocked ownership check proves these live boundaries.

Operator integrated acceptance must additionally prove Caddy reachability and
reserved caller identity; direct-backend denial on relevant interfaces/families,
non-Caddy edge callers and alternate host IPs; HTTPS UI/assets, `/v1/info`,
authenticated APIs, login/logout/cookies, browser streaming and worker WebSocket
tunnels; authorized/unauthorized overlay behavior; public-IP Host/SNI denial;
forwarded-header spoofing with zero backend invocation; and staged migration,
network recreation, protection loss/reconciliation with retained tombstones.
Stop acceptance on NAT collapse. Review redirects/external URLs, proxy trust and
query-token logging. Offline checks establish none of these live behaviors.

## References

- Install: https://omnigent.ai/quickstart/install
- Shared server: https://omnigent.ai/docs/deploy/overview
- Configuration: https://omnigent.ai/docs/reference/configuration
- Central Caddy: `docs/central-caddy.md`
- Private routing: `docs/private-dev-routing.md` and its acceptance record
- Firewall operations: `init.d/62-firewall-rule/OPERATIONS.md`
