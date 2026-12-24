# Omnigent Linux Deployment

Disposition: active. Source and offline provisioning support are implemented.
Live service, Caddy packet-path, HTTPS/UI/API, linger and reboot acceptance remain
operator milestones; no installed or running service is qualified by this document.

Entry point: `user/init.d/45-omnigent/run.sh`, after the baseline Python and Node
steps. Provider provisioning is specified in `provider-provisioning.md`.

## Scope And Installation Contract

- User-tier unpinned `uv tool install --upgrade` with copy link mode, existing
  uv-managed CPython 3.12+, no interpreter download and no forced replacement.
- A marked systemd **user** unit under `~/.config/systemd/user/`, with the default
  nvm Node directory in its explicit PATH. Changing that alias requires a rerun.
- Compare-before-write, systemd unit verification, reload only on unit change,
  same-endpoint restart on tool/provider change, and no restart on a no-op rerun.
- Foreign units/drop-ins/listeners are refused, never adopted or killed. Native
  harness readiness (tmux 3.3+ and bubblewrap) is separate from web readiness.
  If bubblewrap is absent, the operator runs `sudo ./init.sh 08-omnigent-deps`
  from the repository root; expected result is a successful apt install, verified
  non-privileged with `bwrap --version`. Disabling `omnigent` does not uninstall it.
- Existing application identity, databases, sessions, provider/user configuration
  and user extras remain intact. No worker enrollment or credential generation.

The verified foreground entry point is `omni server --host HOST --port PORT`.
Do not use `omni server --background`: the inspected upstream background helper
did not forward the requested endpoint. Do not use a root system service, shell
backgrounding or two servers sharing application state.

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
The private Caddy route allows exactly `100.64.0.0/10`; NetBird ACLs select peers.
Public/open-LAN modes and per-peer Caddy CIDRs are outside this step.

## Standalone Activation

1. Add `omnigent: true` under `capabilities:` in the target gitignored host conf.
   Use `caddy.mode: disabled`, or `auto` with central Caddy absent.
2. As the deploy user, from the repository root, run:

   ```bash
   ./user/init.sh 20-python
   ./user/init.sh 35-node
   ./user/init.sh 45-omnigent
   ```

3. Expected result: an active marked unit listening on `127.0.0.1:6767`. Verify:

   ```bash
   systemctl --user is-active omnigent.service
   ss -ltnp 'sport = :6767'
   curl --fail http://127.0.0.1:6767/
   ```

Switching an active service between loopback and integration is an endpoint
migration, not an in-place restart. Before disabling integration, the operator
must deny the old private route, then stop Omnigent. Loopback activation removes
previous non-loopback access; prove that during acceptance.

## Central Caddy Preparation And Activation

Use synthetic FQDNs only in examples. The operator supplies the real canonical
lowercase FQDN, verifies recovery access and NetBird ACLs, and owns all route and
firewall registration. Step 45 never registers or removes either identity.

1. Configure `omnigent.caddy.hostname`, optionally new app identities, and leave
   `host` empty. From the repository root, as the deploy user, run:

   ```bash
   OMNIGENT_CADDY_PREPARE=1 ./user/init.sh 45-omnigent
   ```

   Preparation validates config, unit/listener ownership and fresh topology, then
   compare-before-writes an atomic 0600 non-secret policy at
   `~/.local/state/omnigent/caddy/private-route.json`. It does **not** install or
   upgrade Omnigent, render providers, write/reload the unit, start/restart the
   service, register routes or mutate firewall state. It refuses an active service
   whose endpoint would change.

2. Inspect sanitized topology as the deploy user:

   ```bash
   caddy-route topology --json
   ```

   Expected: version 1 with a numeric default-bridge gateway/interface, `edge`
   Caddy network, static Caddy address, Caddy edge-bridge interface and identical
   host gateway. The default and edge interfaces are distinct identities.

3. **Operator root shell, from the repository root:** create a firewall policy
   using the exact topology values and selected port/app. Its schema is exactly:

   ```json
   {
     "version": 1,
     "app": "omnigent",
     "owner": "bootstrap",
     "purpose": "caddy_host_backend",
     "protocol": "tcp",
     "port": 6767,
     "ingress_interface": "<caddy_interface>",
     "allowed_sources": ["<caddy_address>/32"]
   }
   ```

   Register authoritative protection and the prepared private route:

   ```bash
   sudo /usr/local/sbin/firewall-rule add omnigent /absolute/operator/omnigent-firewall.json
   sudo /usr/local/bin/caddy-route register-private omnigent /home/<deploy-user>/.local/state/omnigent/caddy/private-route.json
   ```

   Replace identities consistently when non-default apps are configured. Expected:
   fresh `firewall-rule inspect` is protected and `caddy-route list` is effective
   with no pending journal. These root commands are manual operator actions;
   agents must never execute them.

4. As the deploy user, from the repository root, run normal activation:

   ```bash
   ./user/init.sh 45-omnigent
   ```

   Before any tool/provider/unit mutation this requires fresh authoritative exact
   firewall inspection, one matching effective private route with no pending
   recovery/provision, and an unexpired firewall observation after route inspection.
   Cached snapshots and CLI installation do not authorize activation. The complete
   check is repeated immediately before start/restart and by integrated
   `ExecStartPre`, so systemd recovery, login and boot starts cannot bypass it.
   The listener must exactly match the selected numeric address before and after
   activation; wildcard, IPv6 and additional sockets are refused.

5. Non-privileged verification:

   ```bash
   firewall-rule inspect omnigent --json
   caddy-route list --json
   systemctl --user is-active omnigent.service
   ss -ltnp 'sport = :6767'
   ```

   Expected: exact caller-only `/32` protection on Caddy's edge bridge and the
   default-bridge gateway listener, plus one `100.64.0.0/10`-gated route to that endpoint.

## Endpoint Migration And Rollback

Private hostname/upstream identities and firewall owner/port/purpose are immutable.
An FQDN or upstream-address change requires a **new route app**; a port change
requires **both new route and firewall apps**. Never reuse/deregister old identities
or clear tombstones. Existing upgraded sessions may survive route denial until
Omnigent stops.

For each migration:

1. Operator applies terminal denial to the old route (`caddy-route deny OLD_APP`),
   then stops Omnigent (`systemctl --user stop omnigent.service` as the deploy
   user), closing upgraded sessions. To roll back exposure, deny the new route
   before stopping its backend as well.
2. Update endpoint/FQDN and new app config; run preparation.
3. Operator registers new root-owned protection and the new private route, retaining
   old deny/tombstone state.
4. Run normal step 45 to verify and activate. Same-endpoint unchanged reruns do
   not restart. Any active endpoint change is refused rather than migrated.

A failed preflight changes nothing and reports an already-running service without
claiming it was stopped or quarantined. Inspection is a point-in-time observation,
not a lifecycle lease; there is no activation-state database.

## Persistence And Acceptance

Linger is reported but never enabled by the step. If required, a trusted operator
runs `sudo loginctl enable-linger <deploy-user>` from any working directory, then
the deploy user verifies `loginctl show-user "$USER" -p Linger` and
`systemctl --user status omnigent.service`. Boot persistence requires a separate
operator reboot test. The unit intentionally has no `After=network-online.target`;
`Restart=on-failure` provides retry, not a readiness claim.

Offline entry point:

```bash
bash user/init.d/45-omnigent/tests/test-provisioning.sh
```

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
