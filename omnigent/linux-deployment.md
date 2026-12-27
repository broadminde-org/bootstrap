# Omnigent Linux Deployment

Disposition: active. Source and offline provisioning support are implemented.
Live service, Caddy packet-path, HTTPS/UI/API and reboot acceptance remain operator
milestones; no installed or running service is qualified by this document.

Entry point: operator command `sudo ./init.sh 63-omnigent` from the repository
root. Root orchestrates the baseline Python and Node steps separately as
`omnigent` and `omnigent-runner`; `user-run.sh` is an internal service-account
phase, not a second operator entry point.
Provider provisioning is specified in `provider-provisioning.md`.
Agents must never execute privileged provisioning. The automatic local worker
contract below does not establish live acceptance.

## Scope And Installation Contract

- Root 63 installs bubblewrap and creates or strictly validates the locked,
  nologin system accounts `omnigent` and `omnigent-runner`, each with a private
  primary group and no supplementary groups. It invokes existing user steps 20
  and 35 separately for each identity with the pinned config and a scrubbed
  `runuser` environment. Disabling `omnigent` does not uninstall it.
- Each identity has its own uv, managed CPython 3.12+, default nvm Node,
  Omnigent tool and native harnesses. Installation uses unpinned
  `uv tool install --upgrade`, copy link mode, no interpreter download and no
  forced replacement. Neither service shares writable tool or application state
  with the deploy user or the other service.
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
  same-endpoint restart on the owning tool/provider/unit change, and no restart
  on a no-op rerun. Foreign units/drop-ins/listeners are refused, never adopted
  or killed. Native harness readiness (tmux 3.3+ and bubblewrap) is separate from
  web readiness; verify bubblewrap non-privileged with `bwrap --version`.
- This supports new/rebuilt installations only. Existing deploy-user
  `~/.omnigent` state or legacy user units conflict and refuse before account or
  service mutation; legacy services, files, databases and registrations are not
  read, copied, chowned, stopped or repaired. Within the new layout, reruns
  preserve provider/user extras, runner tokens and host ID. No password reset or
  account recovery is attempted.
- After server readiness, the server-side helper alone uses the existing human
  admin seed from the pinned config's adjacent `.env` to create a non-admin
  invite. The runner consumes it through a protected handoff as application user
  `omnigent-runner`, registers and logs in with `issue_refresh: true`, discards
  its generated one-time password, and stores its ordinary JWT/refresh grant
  in `/var/lib/omnigent-runner/data/auth_tokens.json`. Valid runner credentials
  are reused on reruns. The human admin neither owns nor sees this host; runner
  workflows authenticate as the runner application identity. No new capabilities
  or configuration keys are added.

### Native Codex Provisioning

Optional `Azure_Kimi`/`Azure_Claude` entries declare `optional: true`, stripped
before native parsing. The renderer skips missing/empty referenced inputs and
removes previously owned skipped entries/env references without uninstalling
CLIs. Invalid present configuration fails; GPT remains required. Its single
readiness decision selects owned selected-nvm Pi installation for Kimi and
emits `claude-native` for ready Claude. The helper validates the owned
tool-bundled Claude SDK executable with an explicit-path version probe, then
exposes a symlink at owned selected-nvm `bin/claude`. Missing/incompatible bundles
and foreign managed-slot occupants or selected-executable shadowing refuse;
unrelated lower-priority CLIs are retained. No vendor/global install runs. Server and
runner each use their own selected-nvm PATH. Native generic anthropic providers set
`base_url` and `apiKeyHelper` in protected invocation settings, never global
credential config. No first-party login is needed on the credential-ready
configured path. Live Azure auth headers/model compatibility remain unproven.

Approved scoped defaults leave Azure_AI `default: true`, set Azure_Claude
`default: anthropic` and Azure_Kimi `default: pi`; Pi must not fall back to
Claude. The main native Claude picker is distinct from the `claude-sdk` agent.
New sessions explicitly select Azure_Claude and its deployment model, or Pi and
its Kimi shortlist. Offline probes do not qualify native execution, model calls
or live worker behavior. See `provider-provisioning.md`.

Each service-account phase uses its own installed Omnigent tool interpreter and its
`harness_cli_installed("openai")` compatibility gate. Compatible selected-nvm
Codex installations are retained; otherwise `try_install_harness_cli("openai")`
installs or upgrades the owned npm package. Omnigent owns supported version
constraints, not a bootstrap version pin. Foreign executables, packages or npm
prefixes are refused without replacement. API and installer failures are fatal.
A fresh uncached compatibility probe is reported separately from server health
and connected-worker status; neither authentication nor a model call is tested.

The root-owned native worker system unit is reconciled only at the same endpoint
after ownership and foreign-drop-in checks. Its explicit PATH selects the runner's
configured nvm Node; `EnvironmentFile=-/var/lib/omnigent-runner/config/env` uses
only the runner provider renderer's protected credentials, with no secrets inline.
The runner never reads the adjacent `.env`, admin seed or server files: root
mediates a transient provider-only JSON export from the server identity, consumed
through the renderer's private `--provider-input` path without changing user dotenv
parsing or quote/backslash values. Native Codex
consumes Omnigent's provider transport at runtime; provisioning never edits global
`~/.codex` configuration. Root reloads systemd only for unit changes and restarts
the worker only for runner tool/provider/unit changes, preserving endpoint, tokens
and host ID. Unchanged provisioning avoids either service restarting.

Operator acceptance must verify the printed fresh Codex readiness for each identity,
the selected worker PATH and protected env-file reference, stable host ID and
non-admin `omnigent-runner` application ownership, an idempotent rerun, and
persistence across reboot. The host is not visible in the human admin's host list.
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

## Standalone Activation

1. Add `omnigent: true` under `capabilities:` in the target gitignored host conf.
   Use `caddy.mode: disabled`, or `auto` with central Caddy absent.
   Supply the existing admin seed credentials in that config's adjacent `.env`;
   they must authenticate the live account, not merely seed a fresh database.
2. **Operator root shell, from the repository root:** run:

   ```bash
   sudo ./init.sh 63-omnigent
   ```

   Expected: bubblewrap and per-identity version-pinned prerequisites are present,
   both root-owned system units are enabled, and the server is active. After server
   readiness, automatic non-admin runner enrollment starts the native host system
   service and verifies its connection using runner credentials.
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
configured Omnigent hostname `omni.broadminde.org`, create this record in the
**public authoritative** `broadminde.org` DNS zone:

```text
_acme-challenge.omni.broadminde.org  CNAME  <existing-acme-dns-account-fulldomain>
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

The separate overlay DNS record for `omni.broadminde.org` supplies client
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
   firewall foundation if necessary, then run Omnigent:

   ```bash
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

5. Non-privileged verification:

   ```bash
   firewall-rule inspect omnigent --json
   caddy-route list --json
   systemctl is-active omnigent.service
   ss -ltnp 'sport = :6767'
   ```

   Expected: exact caller-only `/32` protection on Caddy's edge bridge and the
   default-bridge gateway listener, plus one ungated route to that endpoint.
   Root-side `ufw status numbered` must also show exactly one marked Caddy-address
   allowance to the gateway/port on that same edge interface.

## Endpoint Migration And Rollback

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

Use the existing regression suite and syntax/lint checks for the worker change;
they do not qualify a live service. From the repository root, the operator runs
`sudo ./init.sh 63-omnigent`, then reruns the same command. Check
`systemctl is-active omnigent.service` and `systemctl is-active
omnigent-host.service`; the rerun must retain the same runner-owned host and
create no duplicate registration or invite. The human admin UI does not list this
host because it belongs exclusively to non-admin application user
`omnigent-runner`. Provisioning verifies connection with that runner's JWT/refresh
grant, not administrator credentials. Integrated enrollment uses the validated
HTTPS endpoint; standalone uses its selected loopback endpoint. A running unit
alone is not proof of a connected worker. Live step/rerun and ownership/connection
confirmation remain unperformed operator acceptance.

For native Claude/Pi acceptance, the operator runs the same step 63 command and
reruns it from the repository root. Expected: `claude-native` readiness for
credential-ready Azure_Claude, a compatible owned SDK target exposed at the
selected-nvm `bin/claude`, each service's own selected-nvm PATH, and the same
connected runner-owned host after rerun. As root, inspect the per-identity links
and unit PATHs without printing credentials. New runner-owned native Claude
sessions explicitly select Azure_Claude/model and Pi sessions select the Kimi
shortlist; confirm Pi does not fall back to Claude and the configured
credential-ready path does not require first-party login. These checks are
distinct from the SDK agent. Actual model calls must separately qualify Azure
authentication headers and deployment-model compatibility; neither is proven.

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
