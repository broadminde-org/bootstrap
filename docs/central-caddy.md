# Central Caddy — operator's guide

The host's central Caddy reverse proxy is provisioned by the repository's
`init.d/60-caddy` root-tier step to `/opt/infra/caddy/` (root:admins).
The single host Compose project is `infra`, at `/opt/infra/compose.yaml`.
On a provisioned host the source is normally `~/bootstrap/init.d/60-caddy`. It provisions, renders, and
builds but **never starts the
container** — you bring it up explicitly (see Container lifecycle). App stacks
register Caddyfile snippets and get TLS/routing automatically.

## Clean redeployment

This is a clean host deployment, not a migration. No old home-directory stack,
CLI shim, route state, or Compose project is imported. The operator's backup
remains the rollback asset. Stop the previous edge explicitly before cutover;
do not run two projects sharing ports or volumes. No agent runs these actions.

Root provisioning creates `admins`, adds the account resolved by
`require_deploy_user` to `admins` and `docker`, and authorizes existing explicit
admins members in `docker`. **Docker access is root-equivalent**: admins are
trusted host operators, not restricted application users. To enroll another
trusted account, an operator runs `sudo usermod -aG admins,docker ACCOUNT`;
Do not grant either group to untrusted users.

Group changes do not update an existing shell's supplementary groups. Start a
new login after enrollment in both groups. For an account whose current shell
already has `docker`, `newgrp admins` starts a shell with active `admins`
membership; it is not a substitute for activating a newly added `docker` group.
A plain `bash` child inherits the old groups and does not refresh membership.
Verify in the shell that will operate the stack:

```bash
id -nG                 # active groups of this process: needs admins and docker
id -nG ACCOUNT         # account database membership, not this shell's groups
stat -c '%U:%G %a %n' /opt/infra /opt/infra/.env /opt/infra/caddy/acmedns.json
```

Expected ownership/modes: root:admins `2770` for `/opt/infra`, `660` for
both secret files. These checks do not print secrets. Do not fix access by making
secrets world-readable or changing shared secrets to root-only `0600`.

Directories are root:admins `2770` (setgid); shared locks and atomic registry
generations are `0660`. `/opt/infra/.env` and `caddy/acmedns.json` are readable
only by root and admins. `/opt/infra/.env` is the host project's single runtime
environment file; Caddy has no second `.env`. Wildcard zones and the optional
ACME contact email come from the selected bootstrap conf. The same route lock serializes
provisioning, registration, and credential writes. Private-policy source gates,
effective inspection, pending-journal compensation and stopped-state refusal
remain mandatory; file ownership or Docker membership is not packet-path proof.

From the bootstrap checkout, **manual operator commands**:

```bash
sudo ./init.sh 60-caddy
./user/init.sh 60-caddy-context
./user/init.sh 30-scripts
bootstrap-access
# bootstrap-access saves credentials only; it prints, never executes, this:
sudo ./init.sh 60-caddy
```

Provisioning builds but does not start stopped Caddy. Before starting, restore
certificate data if desired. The following commands run in an **operator root
shell**, with absolute backup archive paths assigned explicitly. Archives must
contain volume-root contents (inspect with `tar -tf` first); if the earlier
backup wrapped a directory, choose the correct `--strip-components` after
inspection. Do not extract old stack files over the newly provisioned sources.

```bash
DATA_BACKUP=/absolute/path/to/caddy-data.tar
CONFIG_BACKUP=/absolute/path/to/caddy-config.tar
tar -tf "$DATA_BACKUP"
tar -tf "$CONFIG_BACKUP"
docker volume create infra_caddy_data
docker volume create infra_caddy_config
DATA_DIR=$(docker volume inspect -f '{{.Mountpoint}}' infra_caddy_data)
CONFIG_DIR=$(docker volume inspect -f '{{.Mountpoint}}' infra_caddy_config)
tar --numeric-owner -xpf "$DATA_BACKUP" -C "$DATA_DIR"
tar --numeric-owner -xpf "$CONFIG_BACKUP" -C "$CONFIG_DIR"
# Clean redeployment must not resume an old public/private live configuration.
rm -f "$CONFIG_DIR/autosave.json" "$CONFIG_DIR/caddy/autosave.json"
```

Restore only when both old and new Caddy are stopped. Certificate data is
retained; the stale autosave is deliberately excluded. Re-register desired
routes under the new registry, preserving denial before private backend startup.
An authorized operator starts only Caddy, without affecting other host services:

```bash
docker compose --project-directory /opt/infra up -d caddy
caddy-route reconcile
caddy-route list --json
```

Expected: project `infra`, container `caddy`, named volumes `infra_caddy_data`
and `infra_caddy_config`, healthy Caddy and verified desired/effective state.
Re-run fail2ban and CrowdSec provisioning manually after cutover if their
existing acquisition files reference old paths (`sudo ./init.sh 53-fail2ban`
and, on public hosts, `sudo ./init.sh 54-crowdsec`). The default is
`/opt/infra/caddy/logs/access.log` for CrowdSec; explicit `CADDY_LOG_PATH` still overrides it.
Fail2ban now manages SSH only, with no Caddy request-log dependency.
Offline tests do not prove live protection, restore success, or DNS issuance.

`caddy-route` enables HTTP request logging centrally on every compiled HTTPS
server, including public routes, private routes and private-denial responses.
Apps do not need a `log` directive. JSON request records go to
`/data/logs/access.log` in Caddy, mounted at
`/opt/infra/caddy/logs/access.log` on the host, with 100 MB rotation and five
retained files. Runtime diagnostics remain JSON on stderr, not in this file.
The merge replaces site-level logger mappings and host skips; `log_skip`,
`log_name` and equivalent request-variable overrides are rejected. Credential
headers retain Caddy's default redaction. An empty registry creates no HTTP
server or routes and cannot demonstrate request-log acquisition. This contract
does not establish logging for Caddy's automatically generated HTTP redirect
listener, TLS failures before HTTP, or security-tool detection/enforcement.

## Snippet contract

A snippet is a **Caddyfile fragment with site blocks only**:

```caddyfile
myapp.host.broadminde.org {
	reverse_proxy myapp:8080
}
```

(`/srv/www` inside the container is a read-only mount of `/opt/infra/www` on
the host — drop static assets there from any app stack.)

- **Supported public subset**: canonical lowercase DNS site addresses on default
  HTTPS port 443, with host-scoped handlers such as matchers, `handle`, `route`,
  `tls`, `header`, `respond`, `reverse_proxy`, and `file_server`.
  Request logging is centrally owned; do not add site logger configuration.
  Explicit HTTP/alternate ports, catchalls, redirects and imports require migration;
  successful standalone adaptation alone does not establish registry acceptance.
- **Forbidden**: global blocks `({ ... })` — ACME email, storage, admin, CrowdSec, and
  logging are owned centrally. The register command rejects global blocks.
- `{env.VAR}` placeholders resolve inside the container (secrets only — e.g.
  `{env.CROWDSEC_BOUNCER_KEY}`). App-specific values (domains, upstreams) should
  be **rendered into the snippet by the app repo** (envsubst) before registration.
- Dual-mode: a snippet is also a valid `import` target for any standalone Caddy.

Registration enforces hostname ownership and private hostname/upstream reservations,
but does **not** provide a general safe-directive or safe-file-root sandbox.
Treat anyone who can register a snippet as fully trusted to
control the edge, including access to files and environment inside Caddy. See
`docs/caddy-route-security-review.md` in the bootstrap checkout before granting
app pipelines access.

## Registration

```bash
caddy-route register <app> <file.caddy>   # validate → verified load → manifest commit
caddy-route deregister <app>              # public removal; private deny tombstone
caddy-route list --json                   # desired/effective inspection (JSON)
caddy-route reconcile                     # manual replay (root run.sh does this when running)
caddy-route rebind-private APP --expected-upstream old.json --upstream new.json
```

- **Zero-downtime**: config changes are pushed via `POST /load` (Admin API over
  unix socket inside the container). No restart, no dropped connections.
- **Atomic**: `/load` rejects invalid configs — the running config is untouched.
- **Reconciliation**: a cached hash alone is not proof of effective state after
  restart or administrative changes. Inspect actual Admin API state.
- **Rollback boundary**: API rejection and filesystem restoration are distinct.
  Source regression checks and operator recovery are required; do not assume
  crash-safe disk/live transactions or immediate WebSocket revocation.

### Remove an app route

Inspect the registry before and after removal:

```bash
caddy-route list
caddy-route deregister myapp
caddy-route list
```

Deregistration removes a public entry from the sealed manifest and loads the
result. An absent entry is an idempotent reconciliation, not a `Not registered`
message. Legacy source files are retained and suppressed by their recorded
baseline, not deleted or reimported. Private deregistration instead retains the
hostname and upstream reservation as a terminal-403 deny tombstone, as does
`deny APP`. Public conversion requires a separate successful `deny`, then explicit
`convert-public APP snippet.caddy`. On failure, inspect pending recovery and effective
state before further teardown; journal compensation is not proof of live recovery.

### Explicit Private Rebind

`rebind-private` changes only the upstream of an existing private or deny entry.
Both files are bounded, no-symlink JSON objects with exactly `transport`, `host`,
and integer `port`, using the existing private-policy upstream rules. The expected
old upstream must match the canonical registry identity; stale requests fail,
including repeating the original request after success. Hostname, intent (including
deny), source policy, TLS automation and certificate storage are preserved. A deny
entry remains 403 until separately admitted with `register-private`.

Pending route/provision journals refuse without automatic recovery. Foreign files,
manifest corruption, duplicate ownership, invalid replacement or live/disk drift
also refuse. Review drift before deliberately running `reconcile`; do not blindly
overwrite a foreign live configuration. The full candidate is compiled and gated
before activation, then uses the existing fsynced journal, verified Admin API load
and manifest commit. Failure/interruption compensates to the old endpoint and
intent, not the new endpoint. Failed compensation retains the journal; inspect
`list --json`, then operator `reconcile` retries recorded recovery. Recovery restores
configuration, not a stopped backend, existing WebSockets or backend data.

**Reservation contract:** rebind never releases a previous native host port. The
entry's optional canonical `reserved_host_ports` list retains those ports across
further rebinds, deny/deregister and ordinary private registration. Public alias
admission and recovery consult them just like current host_tcp ports. No release or
broad cleanup operation is introduced. This extends sealed version-1 private entry
metadata; older tools reject it, so retain/install the new tool for recovery and
do not downgrade after rebind. Explicit `convert-public` remains the existing
separate downgrade operation and removes private reservations with private intent;
it is not part of this migration. edge_tcp still carries no native-port reservation
or promise of isolation from other edge peers.

#### Omnigent Operator Procedure

Manual only, working directory `/home/luke/bootstrap`. Prerequisites: protected
route/Caddy configuration backup, existing certificate-volume backup under the
normal volume-preserving procedure, reviewed native-state/unit backups and retired
backend handling from `omnigent/linux-deployment.md`; settled managed registry,
running central Caddy with valid DNS-01 configuration, and trusted operator
membership in both admins and docker (`id -nG`). Confirm intended route and current
source policy. Do not assume any previous native cleanup happened. Confirm the
replacement topology and step-63 inputs, image and runtimes before cutover. Rebind
does not test backend readiness; there can be 502 downtime until step 63 is ready.
For the step-63 sequence below, the captured route must have `intent: private`.
If it is a deny tombstone, rebind preserves denial; stop before step 63 and obtain
separate authorization to reactivate with `register-private` using the identical
hostname/sources and new upstream policy. Step 63 deliberately refuses deny state.

Install the new tool through ordinary step 60 after reviewing that step's changes
and prerequisites. This is privileged operator deployment, not an agent action;
it must not activate Omnigent or tear down the Compose project:

```bash
sudo ./init.sh 60-caddy
caddy-route rebind-private --help
caddy-route list --json
```

Expected: new CLI installed, existing managed state effective, no pending journals.
If the old installation needs a legacy migration, resolve it through its reviewed
procedure first. Capture the *actual* identity, never guess its old address/port or
route app. The following non-secret scratch capture fails unless exactly one
private/deny route owns the canonical hostname:

```bash
work=$(mktemp -d "$HOME/.tmpdir/omni-rebind.XXXXXXXX")
caddy-route list --json > "$work/before.json"
python3 - "$work" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
report = json.loads((p / 'before.json').read_text())
assert report['status'] == 'effective'
assert not report['pending_provision'] and not report['pending_recovery']
rows = [r for r in report['routes'] if r.get('hostname') == 'omni.broadminde.org']
assert len(rows) == 1 and rows[0]['intent'] in ('private', 'deny')
(p / 'app').write_text(rows[0]['app'])
(p / 'old.json').write_text(json.dumps(rows[0]['upstream']))
(p / 'new.json').write_text(json.dumps({'transport': 'edge_tcp', 'host': 'omnigent', 'port': 8000}))
PY
app=$(< "$work/app")
caddy-route rebind-private "$app" --expected-upstream "$work/old.json" --upstream "$work/new.json"
caddy-route list --json > "$work/after.json"
sudo ./init.sh 63-omnigent
caddy-route list --json
curl --fail --silent --show-error https://omni.broadminde.org/ -o /dev/null
openssl s_client -connect omni.broadminde.org:443 -servername omni.broadminde.org </dev/null
```

Inspect before/after: same app, hostname, intent, sources and unrelated routes;
new upstream `edge_tcp/omnigent/8000`, old native port retained, effective status
and no pending journal. Step 63 must select this same route app/URL/source policy;
it still refuses mismatches, never authorizes rebind itself. HTTPS checks run from
an allowed source and must establish valid TLS and coordinator readiness, not just
a 403 page. Compare certificate fingerprint/expiry with the protected pre-cutover
record and separately test denied sources, UI/WebSocket behavior and live recovery.
No certificate deletion, DNS change or forced issuance is required.

On failed/interrupted rebind, stop dependent rollout, inspect `list --json`, and
use `caddy-route reconcile` only after journal/state review; verify the old identity
and effective state. Do not delete journals to force success. After a committed
rebind, rollback is another explicit operation, only when the old backend has been
safely restored and its exposure reviewed:

```bash
caddy-route rebind-private "$app" --expected-upstream "$work/new.json" --upstream "$work/old.json"
caddy-route list --json
```

Rebind does not restore units, enrollment, SQLite, firewall rules or a retired
listener. Retained port reservations remain after rollback. Use matched backups
and the Omnigent rollback contract, never direct manifest/tombstone edits, project
teardown or certificate-volume deletion. Offline fixtures do not qualify these
live operator actions.

## Backend reachability

1. **Preferred — `edge` network**: add `networks: { edge: { external: true, name: edge } }`
   to app services Caddy proxies → snippet uses container names:
   `reverse_proxy myapp:8080`.
2. **Host-published ports**: app publishes `0.0.0.0:<port>` and snippet targets
   `host.docker.internal:<port>` (mapped via `extra_hosts`).

These are reachability patterns, not private access guarantees. Native host
listeners traverse INPUT; Docker-published traffic usually traverses FORWARD
after DNAT. The current port may be the container port, not the published port;
original-destination matching is a separate requirement. DOCKER-USER applies
only on compatible Docker iptables paths and does not universally cover native
listeners, host-originated traffic or direct routed containers. Both IP families,
hook order/attachment, UFW/CrowdSec coexistence and restart/reload continuity must
be proved. Never substitute a one-interface DROP or bridge-wide allowance for
Caddy-only identity. Shared `edge` containers are trusted callers unless isolated.

See [private dev routing](private-dev-routing.md) for the pending workflow and
operator gates. Do not publish a private backend before protection is verified.

## TLS modes

| Case | Mechanism | Snippet needs |
|---|---|---|
| Public or private automatically managed name | **DNS-01 only**, through the central acme-dns issuer | nothing — the global default applies |
| Wildcard name | DNS-01 through the same acme-dns account | the managed wildcard policy is retained; app snippets need no duplicate `tls` block |
| Intentional non-ACME site policy (for example a manually supplied certificate or `internal` issuer) | Explicit site policy | preserved unchanged |

The global Caddyfile configures one subject-less ACME default using
`dns acmedns /etc/caddy/acmedns.json` and explicitly disables both HTTP-01 and
TLS-ALPN-01. This is a host-wide default, not a wildcard-only feature. Every
automatically managed public or private name therefore needs its own public
`_acme-challenge` delegation, including names under a configured wildcard zone
when Caddy obtains a more-specific certificate.

Per-site TLS policies are preserved at registration and reconcile. Subject-scoped
DNS-01 policies keep their `subjects`, the global issuer's `email`/`ca` identity
is injected into their ACME issuers, and subject policies are ordered ahead of
the subject-less default. Caddy's auto-HTTPS adapter can emit an empty private
subject policy; merge explicitly gives that policy the global DNS-01 issuer so
it cannot suppress the default and fall back to HTTP/TLS-ALPN. Both fallback
challenges must be absent or explicitly disabled on accepted ACME issuers; the
central template explicitly disables both. The compiler does not synthesize
adapter-unstable `disabled` objects for policies that already contain only DNS.
An explicit ACME policy without acme-dns DNS-01, or with an
enabled `http` or `tls_alpn` challenge, conflicts with the central no-fallback
contract: registration/reconciliation fails with an actionable error rather than
rewriting that policy. Non-ACME intentional policies remain supported. Only the
existing `acmedns` DNS provider is supported for ACME.

Missing credentials or DNS-01 module support causes configuration/provider or
issuance failure; missing public delegation leaves issuance pending or failed.
**Neither condition permits HTTP-01 or TLS-ALPN-01 fallback.** Inspect Caddy logs,
supply the prerequisite, and retry. Existing valid certificates are not deleted
by this source change, but new issuance and renewal use DNS-01. Applying the
default to an existing host requires delegations for every automatically managed
hostname; public A/AAAA records alone are no longer sufficient. Review explicit
site ACME policies before applying it.

### DNS-01 setup

Run once per host:

```bash
/opt/infra/caddy/bin/acmedns-register
```

On first registration it writes `acmedns.json` and prints a generic
`_acme-challenge.<your-name>` CNAME pattern and an example, not a list of
configured names. If credentials already exist, it skips registration without
printing DNS records. Reuse the existing account's `fulldomain`; do not create a
new account per site or expose the credential file. `bootstrap-access` handles
registration and prints the configured wildcard CNAMEs; applying the root-tier
step remains a manual operator action.

After creating or replacing `acmedns.json`, recreate the container so the
individual bind mount and the DNS provider load the new credentials. A reload
or `docker restart` may retain the old mount after atomic file replacement:

```bash
cd /opt/infra
docker compose up -d --no-build --force-recreate caddy
```

This is a manual operator action. An existing private or corrupt registry requires
an approved recovery window with backends stopped and a reviewed gated recovery
generation; do not blindly recreate shared Caddy or resume an older public config.

One `acmedns-register` run yields one acme-dns account. Each certificate subject
requires its own `_acme-challenge` CNAME in the **public authoritative DNS zone**,
pointing at that same account `fulldomain`:

```
_acme-challenge.<name>.<base_domain>  CNAME  <existing-acme-dns-account-fulldomain>
```

For the `host` wildcard label, the CNAME is
`_acme-challenge.<hostname>.<base_domain>`. For the `*` label, the CNAME is
`_acme-challenge.<base_domain>` for the wildcard. The apex needs its own
registered app site, delegation and certificate. Overlay/NetBird DNS records only
resolve names for clients; they do not supply the public delegation that Let's
Encrypt follows for DNS-01 validation. Do not assume an overlay-only name can be
issued without the public `_acme-challenge` CNAME.

Acme-dns holds max 2 TXT records per account — stagger first issuance if errors
appear (the wildcard zone render prints each `*.zone` it writes; certificates
provision internally within a few minutes). Before applying the DNS-01 default to
an existing central stack, inventory all current hostnames and create every
required delegation; then apply root-tier `60-caddy` and inspect route convergence,
Caddy logs and certificate state. No offline test proves delegation or issuance.

## Wildcard zones

Wildcard zones are configured in `bootstrap.conf.yml` under the `caddy:` section:

```yaml
caddy:
  base_domain: example.com
  wildcards: "dev host"
  host_wildcard: false
  acme_email: "operator@example.com"
```

- **`base_domain`** — zone apex. A label `L` serves `*.L.base_domain`; the
  special label `host` serves `*.<hostname>.base_domain`; the special label
  `*` serves only `*.base_domain` as a wildcard placeholder. Register the
  apex separately through an app route.
- **`wildcards`** — space-separated DNS labels matching
  `^[a-z0-9]([a-z0-9-]*[a-z0-9])?$`, plus the special labels `*` and `host`.
  Empty string with `host_wildcard: false` = no zone snippets.
- **`host_wildcard`**: boolean, default `false`. When `true`, adds
  `<host.hostname>.<base_domain>` and `*.<host.hostname>.<base_domain>` using
  the `host` zone slot, requesting certificate coverage for both. Requires a valid
  configured `host.hostname`; an explicit `host` label is not duplicated.
  Apply root-tier `01-hostname` before `60-caddy`; a configured/runtime hostname
  mismatch is rejected so discovery advertises the provisioned zone correctly.
  When disabled, explicit `host` labels still use the current system hostname.
  Discovery and readiness checks include the automatically added zone.
  The exact hostname is a public placeholder response owned by `host-wildcard`;
  registering another route for that exact name is rejected as duplicate ownership.
- **`acme_email`** — optional ACME account contact email. Step 60 reads it from
  the selected bootstrap conf and renders the global Caddyfile email directive.
  Missing/empty omits the directive without preventing certificate issuance.
  Existing `ACME_EMAIL` entries in `/opt/infra/.env` are preserved but ignored;
  move any desired contact value to this YAML key. `bootstrap-access` checks
  the YAML setting without prompting for or writing an email. Apply changes
  manually with root-tier `./init.sh 60-caddy`; no container recreation is needed
  solely for an email change on a running stack. acme-dns credentials remain in
  the protected `/opt/infra/caddy/acmedns.json`, not the bootstrap conf.
- **Creds gate**: rendering activates only after `acmedns.json` holds a real
  acme-dns account. The render step prints a NOTE naming `bin/acmedns-register`
  as remediation when the gate blocks.

**Skip matrix** (each branch prints a NOTE naming the condition):
The matrix uses the effective labels, including `host` when `host_wildcard` is enabled.
1. `wildcards` empty → no zones rendered; stale `*-wildcard.caddy` files are
   removed (deliberate opt-out).
2. `wildcards` set, `base_domain` empty → skip everything; existing files
   untouched.
3. `wildcards` set, creds gate fails → skip everything; existing files
   untouched.
4. `wildcards` set + gate passes → render active zones; stale
   `*-wildcard.caddy` files removed only when every configured label validates.
   Invalid labels suppress stale cleanup; valid labels may still render.

**Cert-warming model**: each wildcard site block is a placeholder that warms a
cert. Apps register more-specific site blocks via `caddy-route` — the most
specific match wins. A registered app site MAY obtain its own cert via the
same acme-dns account (Caddy's internal cert-grant flow controls this; no
per-snippet TLS configuration is required).

**Stale cleanup**: dropped zones are removed from `routes.d/` and reconciled
away. The zone's certificate remains unused in `caddy_data` until it expires
and is not renewed.

**Reserved names**: app names ending in `-wildcard` are reserved at registration
(these are owned by the wildcard zone renderer).

## Port conflicts

The step **never starts a stopped container**, so running it on a host whose
80/443 are already held (e.g. a legacy per-stack caddy) is safe: it
provisions and builds, prints a warning naming the listeners, and stops
short of starting. The conflict then matters only when YOU start it —
`docker compose up -d` will fail loudly until the old service is stopped or
the ports are remapped via `/opt/infra/compose.override.yaml` (replacing
the base ports needs the `!override` tag; plain extra publishes/mounts merge
additively without one):

```yaml
services:
  caddy:
    ports: !override
      - "127.0.0.1:8085:80"
      - "127.0.0.1:8443:443"
```

## Container lifecycle

- **Start**: `cd /opt/infra && docker compose up -d caddy` — always an explicit
  operator action; the provisioning step never starts a stopped container.
  When the container is already running, re-running the step applies updates
  in place (rebuild + recreate on change) and reconciles the sealed manifest. Private/corrupt
  registry state refuses automatic recreation; use the approved recovery window.
  An existing registry on stopped Caddy refuses provisioning before managed writes;
  start and reconcile its current configuration first, or use clean redeployment.
  Missing initialized manifests or pending recovery state require operator recovery.
- **Stop**: `cd /opt/infra && docker compose stop caddy` — stays down across
  step re-runs. Compose uses `restart: unless-stopped`; a manually stopped
  container stays stopped across daemon restarts until explicitly started.
- **Restart**: Caddy resumes its autosaved configuration; inspect and reconcile
  against the sealed manifest. Private recovery requires the approved gated window.
- **Rebuild**: an operator runs `sudo ./init.sh 60-caddy` (wipes autosave, reconciles the manifest
  when running; a fresh uninitialized stack remains stopped). Failed image updates
  retain `.image-update-pending`, so an identical rerun retries build/application.
- **Compose retry**: owned Compose/environment writes first record
  `/opt/infra/caddy/.compose-update-pending`. Failed application or postconditions
  retain it; an identical rerun retries the running-stack update without a rebuild.
  It clears only after running-stack reconciliation and postconditions succeed.
  Fresh stopped stacks retain it until an operator starts Caddy and reruns the step;
  existing stopped registries and private/corrupt recreation still refuse updates.
  For private state, an operator may remove this marker only after applying the
  exact pending service/environment changes in the approved recovery window and
  verifying live service settings, health and gated registry convergence. Merely
  reconciling routes is not proof that service/environment changes were applied.
  The marker persists across failed reruns; it is not a power-loss-safe transaction.
- **Logs**: `docker logs caddy --tail 50` or read `/opt/infra/caddy/logs/access.log`
  (JSON, rotated 100MB×5)

Treat runtime and request logs as potentially sensitive: URLs, query strings,
and headers may contain secrets. Do not copy unreviewed logs into reports.

Always invoke compose **from the live dir** (or with
`docker compose --project-directory /opt/infra`) — an explicit
`-f /opt/infra/compose.yaml` suppresses `compose.override.yaml` discovery
and silently drops the host's per-host overrides.

## Teardown / opting out

Setting `caddy: false` in `bootstrap.conf.yml` only stops the provisioning
step from running — it does **not** undeploy anything. An installed central
Caddy keeps running (and holding ports 80/443) until torn down by hand:

```bash
cd /opt/infra && docker compose stop caddy
```

The named volumes persist afterwards. Remove them only if you are retiring
the stack for good — `infra_caddy_data` holds issued ACME certificates and
accounts, and `infra_caddy_config` holds the autosaved configuration:

```bash
# Remove the stopped container before removing its volumes; only retire Caddy.
docker compose --project-directory /opt/infra rm -f caddy
docker volume rm infra_caddy_config infra_caddy_data   # destructive: certs lost
```

## Day-2 operations

### Add a new app

```bash
# 1. Write a snippet in your app repo (e.g. myapp/myapp.caddy).
# 2. In your app's init.sh:
caddy-route register myapp ./myapp.caddy
```

### Upgrade Caddy version

Set `versions.caddy` in the active bootstrap config to an exact version (or
`"latest"` to resolve the newest stable release on each run), then re-run the
root-tier step manually. If omitted, the version defaults to `"latest"`. The step
updates the builder, compiled binary, and runtime together; review plugin
compatibility before upgrading.

```bash
sudo ./init.sh 60-caddy
```

### Debug a snippet

```bash
# Validate a snippet without registering it:
docker exec -i caddy caddy adapt --config - --adapter caddyfile < myapp.caddy

# See the running config:
docker exec caddy curl --unix-socket /run/caddy-admin.sock http://localhost/config/ | jq .

# Check cert status:
docker exec caddy curl --unix-socket /run/caddy-admin.sock http://localhost/config/apps/tls/certificates | jq .
```

### Verify a route end to end

```bash
# Public DNS, TLS, and routing:
curl -v https://myapp.example.com/

# Test this host directly while preserving hostname, SNI, and TLS validation:
curl --resolve myapp.example.com:443:127.0.0.1 https://myapp.example.com/

# Preferred edge-network upstream, from Caddy's network namespace:
docker exec caddy curl -fsS http://myapp:3000/healthz

# Confirm the application is attached to the edge network:
docker inspect myapp --format '{{json .NetworkSettings.Networks}}' | jq .
```

For a host-published upstream, replace the backend check with
`docker exec caddy curl -fsS http://host.docker.internal:<port>/healthz`.
Use an application endpoint that exists when `/healthz` is not provided.

### Troubleshooting routes

| Symptom | Checks and likely cause |
|---|---|
| Desired route absent | Run `caddy-route list --json`; inspect manifest identity, then register if appropriate |
| Desired route not effective | Inspect pending flags and errors; use approved recovery/reconcile, then inspect again |
| HTTP 404 | Confirm the request hostname exactly matches the site address; inspect the live config and test with `curl --resolve` |
| HTTP 502 | Test the upstream from inside Caddy; verify the container name, port, health, and `edge` network membership |
| Host upstream unreachable | Bind the service to its verified default-bridge gateway (never assume loopback translation); test `host.docker.internal:<port>` from Caddy |
| TLS or certificate failure | Verify the name's public `_acme-challenge` CNAME to the existing acme-dns account, credential bind mount and provider logs; overlay/client A/AAAA/CNAME resolution alone is insufficient. Never work around it by enabling HTTP-01/TLS-ALPN-01 |
| Caddy unavailable | Run `docker inspect caddy --format '{{json .State}}' \| jq .`, then inspect runtime logs and port conflicts |

`caddy-route list` and `list --json` both print JSON. `status` is `effective`,
`drift` or `unavailable`; the full compiled desired configuration is compared
internally with the Admin API, without printing secret-bearing configs. Reports
include route identities, `desired`, `effective`, `pending_provision` and
`pending_recovery`. Pending transactions report empty routes, `desired:
pending-transaction` and `effective: unverified`, not an empty healthy registry.
Exit is zero only for effective state with no pending transaction; drift,
unavailability or pending state exits nonzero. Invalid/corrupt state can instead
fail with stderr and no JSON. Inspection is read-only and does not repair journals.

### Sanitized native-backend topology

`caddy-route topology --json` is a separate bounded read-only probe for native
host backends such as Omnigent. It does not take the registry lock or inspect the
Admin API. It freshly verifies that Caddy is running, attached only to `edge`
with matching static and effective IPv4 addresses, Docker's default bridge has
exactly one IPv4 gateway, its bridge interface is valid, and Docker-injected
`/etc/hosts` has exactly one numeric `host.docker.internal` mapping equal to that
gateway. Missing/stopped containers, extra networks, malformed responses,
ephemeral/duplicate/IPv6-only identities and mismatches fail without JSON output.

The version-1 result contains only `default_bridge_gateway`,
`default_bridge_interface`, `caddy_network`, `caddy_address`, `caddy_interface`
and `host_gateway`. `caddy_interface` is derived from the edge bridge attachment;
it is not the default bridge where native backends bind. The result exposes no
environment, unrelated network data, route state or secret-bearing
configuration. `central.json` advertises the probe but remains presence/interface
metadata, not live topology or readiness proof. Successful topology also does
not prove route effectiveness or native firewall protection; callers must inspect
both separately. Omnigent preparation/activation and staged migration are in
`omnigent/linux-deployment.md`.

### Fallback: standalone import

Snippets are valid standalone Caddyfile imports. On hosts without the central
stack, import the snippet directly:

```caddyfile
import path/to/myapp.caddy
```

Then `caddy reload` or restart the container.

## CrowdSec

The `public` capability gates bouncer key generation (Step 2). Rendering the
bouncer plugin gates on a nonempty configured key; disabling `public` does not
remove an existing key or disable an already rendered bouncer.
The existing central stack defaults to `http://host.docker.internal:8080`.
Step 50 creates and validates `edge` after Docker's daemon is running, using the
former step 60 random non-overlapping `/16` allocator within `172.16.0.0/12`.
An existing edge is validated, not replaced. Step 54 only discovers Docker's
default-bridge IPv4 gateway as LAPI destination, not edge's gateway, and edge's
actual interface/subnet as permitted sources. No manual
`CROWDSEC_LAPI_HOST_IPV4` configuration key is supported.
Docker's default `host-gateway` mapping targets that address; it does not translate
loopback. Custom daemon mappings that disagree are refused; operators must also
exclude dockerd command-line overrides. Caddy remains attached only to `edge`.
Step 60 consumes edge, preserving Caddy's subnet-plus-two static reservation.
Step 54 binds LAPI only to the discovered host address on TCP 8080 and updates local CrowdSec credentials
and the host firewall bouncer URL. No arbitrary localhost services are forwarded.

Every edge container is trusted to reach LAPI, with API authentication still
required. The dedicated `inet bootstrap_crowdsec` INPUT chain at priority -10
allows only gateway:8080 from loopback or the actual edge bridge and IPv4 subnet,
dropping other callers before normal filter-priority accepts. Active UFW and an
endpoint/interface/subnet-specific UFW allowance are required. This is native-host
INPUT traffic, not a Docker-published port; step 62's app policies are untouched.
The guard is atomically checked/applied and persisted in a systemd unit required
by CrowdSec after Docker. Failed guard startup prevents CrowdSec startup.

Before applying, stop any legacy wildcard LAPI and review broad old rules, local
overrides, and client URLs. A refusal does not stop an already-running service or
roll back staged files. Recreate edge only during an operator maintenance window,
then rerun 50 to validate, 54 to refresh the guard, and 60 to reconcile the reservation
before starting Caddy; stored bridge/subnet rules are not dynamically
refreshed. Firewall ruleset flushes erase the guard: reapply it and verify protection
before restarting services. Recheck after Docker/UFW/NetBird/CrowdSec restarts and
reboot. Local host processes remain trusted; this is not isolation from host root
or root-equivalent Docker operators. Live positive edge and negative non-edge/public
tests are required; offline tests do not certify the kernel packet path.
The bouncer is **fail-open** (hard-fails off)
so a broken link is silent: caddy serves traffic but enforces zero CrowdSec
decisions.

Provisioning-time checks are not continuous monitoring. Use a separate scheduled
health check or alert for outages between runs. If key generation fails, inspect
the `cscli` error before manual recovery; do not delete an existing registration
as a workaround.

### Manual LAPI Redeployment And Acceptance

This is the requested 50/54/60 contract, not proof of live provisioning or packet
paths. Review the deployed source first; older copies where 54 creates edge/requires
a manual address or 60 allocates edge must be updated before this sequence. All commands
below are **manual operator actions in an existing root shell**, with console
recovery available. Agents must not run them or acquire that shell. Start in the
bootstrap repository. Preserve certificate volumes, existing edge, routes and
backups; no teardown or network removal is part of this procedure. Confirm
`docker`, `caddy` and `public` capabilities are enabled in the selected host conf.
Review local overrides and remove legacy broad rules individually after review,
never flush the ruleset. Remove the obsolete manual address key from local config.
Step 52 requires `ufw.mgmt_ssh_cidr` in the selected bootstrap conf; the old
`MGMT_SSH_CIDR` environment/repo-root `.env` setting is no longer read. A specific
trusted management source is preferred. An explicit `0.0.0.0/0` is appropriate
only when the operator delegates SSH access control to the cloud-provider firewall;
upstream ACL enforcement is separate and must cover public IPv4/IPv6 exposure.
Do not substitute edge's subnet or silently default to an all-source rule.
Confirm console recovery and the existing SSH allowance before changing UFW.
Step 54 refuses legacy wildcard/custom listeners and local overrides. If the
primary file contains exactly one old bootstrap-marked IPv4 wildcard listener,
the operator may use this bounded reset; it does not discard other configuration:

```bash
(
set -euo pipefail
config=/etc/crowdsec/config.yaml
test -f "$config" && test ! -L "$config"
test ! -e "$config.local" && test ! -L "$config.local"
test "$(grep -Ec '^[[:space:]]*listen_uri:' "$config")" -eq 1
grep -Eq '^[[:space:]]*listen_uri:[[:space:]]*0\.0\.0\.0:8080[[:space:]]+# managed by bootstrap/init\.d/54-crowdsec' "$config"
systemctl stop crowdsec-firewall-bouncer crowdsec
cp -a -- "$config" "$config.before-lapi-reset.$(date -u +%Y%m%dT%H%M%SZ)"
sed -i -E 's|^([[:space:]]*listen_uri:)[[:space:]]*0\.0\.0\.0:8080[[:space:]]+# managed by bootstrap/init\.d/54-crowdsec.*$|\1 127.0.0.1:8080|' "$config"
)
```

An unmarked listener, multiple listeners, or local override requires separate
operator review, not this reset. Step 54 subsequently discovers the default bridge
gateway, writes the final listener/client URLs and validates before activation.
Its package upgrade preserves existing conffiles without prompting; package hooks
can still start/restart services, so the recovery window remains necessary.
Run the deployment commands in a fail-fast subshell so a failed step does not
silently permit later activation. Perform read-only inspections separately:

```bash
# Inspect before stopping anything; this prints no credential contents.
systemctl cat docker crowdsec bootstrap-crowdsec-guard
ps -C dockerd -o args=
ufw status numbered
nft list ruleset
ss -lntp 'sport = :8080'
docker network inspect bridge edge
# Review daemon.json host-gateway-ip/host-gateway-ips and dockerd CLI overrides.
# Reject unsupported overrides rather than translating localhost.
```

```bash
(
set -euo pipefail
systemctl stop crowdsec-firewall-bouncer crowdsec
docker compose --project-directory /opt/infra -p infra stop caddy
./init.sh 50-docker
# Step 50 does not restart an already-running daemon; apply daemon changes now.
systemctl restart docker
./init.sh 52-ufw
./init.sh 54-crowdsec
if test -f /opt/infra/caddy/.route-state.json; then
  # Existing registries require the current Caddy API before managed updates.
  docker compose --project-directory /opt/infra -p infra up -d --no-build caddy
  caddy-route reconcile
fi
./init.sh 60-caddy
crowdsec -t -c /etc/crowdsec/config.yaml
fail2ban-client -t
docker compose --project-directory /opt/infra -p infra up -d caddy
# The request log may only now exist; reconcile acquisition and SSH protection.
./init.sh 53-fail2ban
./init.sh 54-crowdsec
)
```

```bash
# Separately exercise resume semantics; this runs ALL enabled steps from 50.
./init.sh --from 50
```

Use an operator-approved, already pulled image containing `curl` as its entrypoint;
set `LAPI_PROBE_IMAGE` to its immutable reference. An HTTP response, including
401/403/404, proves connectivity, not successful authentication. Negative probes
must time out with curl exit 28, not fail on DNS, missing image or container startup.

For a one-shot recheck after step 52, lifecycle changes, or reboot, run from the
bootstrap checkout in an existing operator root shell:

```bash
bash tests/operator_lapi_probes.sh
```

This operator-only script checks each service, Caddy's edge-only attachment and
reserved IP, host-gateway mapping, the exact LAPI listener, the live early INPUT
guard and active UFW. It requires host/edge HTTP 200, default-bridge timeout 28
with HTTP 000, and successful Caddy bouncer health/ping. It resolves the already
local `${LAPI_PROBE_IMAGE:-curlimages/curl:latest}` to its immutable image ID and
uses `--pull=never`; any override must contain `curl`. There are no service or
firewall mutations, routes, or decisions. Temporary probe containers use `--rm`
with EXIT/interrupt cleanup fallback; cleanup failure causes a nonzero exit.
The operator-approved NetBird ingress exception is retained. This recheck does
not test NetBird/cloud ACLs, external/public paths, automated detection, or TLS
issuance, and never repairs the guard before measuring it. Agents must not run it.
For host-gateway verification it filters the exact IPv4 alias from Caddy's
Docker-injected `/etc/hosts`, not `getent hosts` (which can return only the IPv6
result on dual-stack hosts). Duplicate identical IPv4 records are tolerated;
missing, conflicting or wrong IPv4 records fail with expected/observed diagnostics.

```bash
: "${LAPI_PROBE_IMAGE:?set an approved locally available curl image reference}"
docker image inspect "$LAPI_PROBE_IMAGE" >/dev/null
gateway=$(docker network inspect bridge | jq -er '.[0].IPAM.Config[] | .Gateway | select(contains(":") | not)')
docker network inspect edge | jq '.[0] | {Driver, Internal, IPAM, Options, Containers}'
docker inspect caddy | jq '.[0] | {networks: .NetworkSettings.Networks, extra_hosts: .HostConfig.ExtraHosts}'
docker exec caddy getent hosts host.docker.internal
ss -lntp 'sport = :8080'
nft list table inet bootstrap_crowdsec
ufw status verbose
systemctl is-active bootstrap-crowdsec-guard crowdsec crowdsec-firewall-bouncer
curl --noproxy '*' --connect-timeout 3 --max-time 5 -sS -o /dev/null -w '%{http_code}\n' "http://$gateway:8080/health"
docker run --rm --pull=never --network edge --add-host host.docker.internal:host-gateway "$LAPI_PROBE_IMAGE" --noproxy '*' --connect-timeout 3 --max-time 5 -sS -o /dev/null -w '%{http_code}\n' http://host.docker.internal:8080/health
if docker run --rm --pull=never --network bridge "$LAPI_PROBE_IMAGE" --noproxy '*' --connect-timeout 3 --max-time 5 -sS "http://$gateway:8080/health"; then
  printf '%s\n' 'FAIL: non-edge caller reached LAPI'
else
  rc=$?; test "$rc" -eq 28 || printf 'INVALID negative probe: exit %s\n' "$rc"
fi
docker exec caddy caddy crowdsec health --address unix//run/caddy-admin.sock
docker exec caddy caddy crowdsec ping --address unix//run/caddy-admin.sock
cscli metrics
cscli bouncers list
fail2ban-client status sshd
```

Confirm the listener is only `$gateway:8080`, the guard matches that destination
and actual edge interface/subnet, and Caddy resolves the default bridge gateway
while retaining only edge and its reserved address. From an independent non-edge
host with a verified route to the gateway, run the following in its operator shell;
set `LAPI_GATEWAY_IPV4` to the inspected address. Also probe the host's public IPv4
and IPv6 addresses via `LAPI_PUBLIC_ADDRESS` (bracket IPv6). No HTTP response is
permitted; public rejection alone does not prove the gateway INPUT guard.

```bash
: "${LAPI_GATEWAY_IPV4:?set inspected gateway}" "${LAPI_PUBLIC_ADDRESS:?set public address}"
curl --noproxy '*' --connect-timeout 3 --max-time 5 -v "http://$LAPI_GATEWAY_IPV4:8080/health"
curl --noproxy '*' --connect-timeout 3 --max-time 5 -v "http://$LAPI_PUBLIC_ADDRESS:8080/health"
```

In the recovery-capable root shell, repeat the listener, rules, mapping, positive
and negative probes above after **each** lifecycle change below, and after reboot
and logging back in. Include NetBird only when installed. A ruleset flush or edge
recreation requires rerunning 50/54/60 and reacceptance before resuming traffic.

```bash
systemctl restart docker
systemctl restart bootstrap-crowdsec-guard
ufw reload
systemctl restart bootstrap-crowdsec-guard
systemctl restart crowdsec crowdsec-firewall-bouncer
# Only on a NetBird host:
systemctl restart netbird
systemctl restart bootstrap-crowdsec-guard
# Reboot only after the preceding checks pass and console recovery is available:
systemctl reboot
```

Generate deliberate HTTP traffic on an operator-approved test route and confirm
JSON request records, acquisition counters, detection and an authenticated bouncer
decision/rejection separately. The generic health probes do not establish these;
do not ban the recovery/SSH source. Record evidence before removing test decisions.

CrowdSec only installs its marked request-log acquisition when the configured
file exists and is readable (an empty existing file is valid). A missing file
removes only the marked managed drop-in; rerun step 54 when Caddy creates the
request log. Unmarked `acquis.yaml` documents and operator drop-ins are not
deleted based on their shape. Review legacy duplicate sources manually.
`crowdsec -t -c /etc/crowdsec/config.yaml` precedes service activation; running
installations restart after validation because collection updates also matter.
Fail2ban validates with `fail2ban-client -t` before starting/reloading; it
removes only exactly marked obsolete filters and retains SSH protection.
Validation failure does not roll back staged disk files and must be resolved
before a later service restart. It does not stop an already-running daemon.
Acquisition, detection, firewall packet paths, and Caddy rejection require
separate operator acceptance with deliberate traffic; the empty route registry
alone proves none of them.

Diagnostics:
```bash
docker exec caddy caddy crowdsec health --address unix//run/caddy-admin.sock
docker exec caddy caddy crowdsec ping  --address unix//run/caddy-admin.sock
docker exec caddy caddy crowdsec check <ip> --address unix//run/caddy-admin.sock
cscli bouncers list          # is caddy-edge registered?
```

## Architecture

- **One Caddy container per host**, named `caddy`, on the `edge` docker network.
- **`edge` network**: step 50 allocates or validates the IPv4 subnet, but the effective
  network and source-IP behavior require operator inspection. A gateway address
  is not peer identity. Never whitelist it to compensate for NAT in a private
  gate; stop if authorized and unauthorized requests become indistinguishable.
  Bootstrap does not provide migration or rollback for existing incompatible networks.
- **Admin API: unix socket only** (`/run/caddy-admin.sock` inside the container),
  reached via `docker exec caddy curl --unix-socket …`. No TCP admin surface.
  Docker access is root-equivalent; shared host files also require active
  `admins` membership. Both groups are for trusted operators only.
- **Ports**: shared 80 and 443 on IPv4/IPv6. Private hostname authorization must
  be enforced at Caddy without globally restricting public services. Discover
  UDP/HTTP3 publication as well; backend protection is a separate boundary.
- **Registry**: sealed `/opt/infra/caddy/.route-state.json` is the desired-state
  authority. Initial legacy `routes.d/*.caddy` inputs are recorded and retained;
  matching managed entries supersede them, and removed entries suppress them.
  Changed legacy bytes require migration. Loss of an initialized manifest is a
  hard error, not permission to reimport legacy files. Checksums detect corruption,
  not tampering by trusted operators who can rewrite and reseal state.
- **Static assets**: `/opt/infra/www/` on the host mounts to `/srv/www` (ro) in
  the container — the conventional root for `file_server` snippets.

## Discovery — well-known file for project agents

The provisioning step (60-caddy) writes a machine-readable discovery file at
`/opt/infra/caddy/central.json`. An authorized admin's project agent can read this file
to learn everything needed to register routes with the central Caddy:

```bash
# Discovery protocol for any project agent:
if [[ -f /opt/infra/caddy/central.json ]]; then
  jq . /opt/infra/caddy/central.json
fi
```

The file includes:

| Field | Content |
|---|---|
| `container.name` | `caddy` — Docker container name |
| `container.network` | `edge` — Docker network apps must join |
| `registration.cli` | Full path to `caddy-route` |
| `registration.commands` | Register/deregister/list/reconcile syntax |
| `snippet_contract` | What's allowed and forbidden in snippets |
| `backend_reachability` | Preferred (edge network) and fallback patterns |
| `static_assets.host_path` | `/opt/infra/www/` mounted at `/srv/www` for file_server snippets |
| `documentation.path` | Path to this guide |
| `status.running` | Running-container observation at the last provisioning run, not a health check |
| `base_domain` | Host zone apex from `caddy.base_domain` in bootstrap config |
| `wildcards` | Configured wildcard labels |
| `portal_mode` | Portal deployment mode (`dev` or `image`) from bootstrap config |
| `version` | Schema version (currently 2) |

The file is regenerated on every provisioning run. Its status can become stale
after operator lifecycle actions; neither `available: true` nor `status.running`
proves current health, CrowdSec decisions, or private packet-path protection.
An inaccessible file may indicate missing active `admins` membership, not absence.
Confirm access before treating a missing file as unprovisioned infrastructure.

## Related files

- `init.d/60-caddy/run.sh` — root-tier provisioning step
- `user/init.d/60-caddy-context/run.sh` — user-only skills/context installation
- `init.d/60-caddy/stack/` — Dockerfile, host compose, templates, helpers
- `init.d/60-caddy/stack/wildcard.caddy.tmpl` — config-driven wildcard zone template
- `git show 4019187:_plans/central-caddy.md` — historical specification;
  home-directory paths and ownership are superseded by this guide
- [caddy-conversions.md](caddy-conversions.md) — historical, non-runnable survey
- `init.d/53-fail2ban/run.sh` — SSH-only protection, no Caddy request-log dependency
- `init.d/54-crowdsec/run.sh` — LAPI + bouncer; grants the deploy
  user `crowdsec` group membership for config diagnostics; management remains root-only
