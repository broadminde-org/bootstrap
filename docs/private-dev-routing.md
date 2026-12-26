# Private Dev Routing

## Status and Authority

This is a source-implemented, unvalidated workflow, not an approved deployment. See
[the execution and acceptance record](private-dev-routing-acceptance.md).
Public `caddy-route register` accepts snippets but does not create a private gate;
it still enforces existing private-intent and hostname/upstream reservations.
Source now includes root-owned native TCP policy tooling, constrained private
registration, recovery journals, live read-only inspection and a disposable
Vite/API/WebSocket fixture. Offline integration, actual adapter and isolated parser
checks pass; operator network acceptance remains pending. Do not expose a backend or infer
authorization from DNS, TLS or source.

Agents may edit bootstrap source and conduct permitted offline checks. Operators
alone deploy, use root commands, change services/firewalls/routes/DNS/NetBird ACLs
or run staging. Docker access is not an escalation workaround.

## Required Onboarding Order

1. Obtain disposable-VM/staging approval, recovery console and public/SSH/NetBird
   baseline. Use only a bootstrap-owned disposable fixture, never another app.
2. Select a canonical exact hostname and explicit ingress source CIDRs. For overlay
   ingress, always allow the entire overlay, such as `100.64.0.0/10`; NetBird ACLs
   own peer authorization, so do not require narrower overlay client CIDRs or
   per-peer allowlists. On an open LAN, source-CIDR restrictions are optional.
   Never authorize a gateway or bridge-wide source to compensate for NAT. Caddy
   accepts broad source ranges and preserves terminal denial for other sources.
3. Operator configures split DNS to the current overlay address and NetBird ACLs
   for the intended peers manually. DNS is naming, not authorization. Do not
   duplicate those peer ACLs as narrower Caddy client CIDRs.
4. Prove Caddy sees distinct authorized/unauthorized peer connection IPs through
   published ingress. Stop if NAT collapses them; never allow the shared gateway.
5. Select and verify backend isolation before startup. An unpublished shared-edge
   service trusts other edge containers; use proved dedicated isolation if needed.
   Native non-loopback TCP and Docker publication need distinct INPUT/FORWARD,
   IPv4/IPv6, original-DNAT and lifecycle evidence. Managed sockets are unsupported.
6. Validate the shipped constrained private route contract before use: exact
   hostname ownership, Host/SNI agreement, `remote_ip` authorized branch containing
   every upstream handler and terminal denial. All paths/API/upgrades are covered.
7. Configure Vite with explicit `allowedHosts: [hostname]`, pinned port,
   `strictPort: true`, HMR host, protocol `wss` and client port 443. The app must
   actually consume configuration; exported variables alone do not configure it.
   A changed or occupied port must fail before routing, not silently rediscover.
8. Run the full remote acceptance matrix with upstream counters. No denial may
   invoke the backend. Retain redacted timestamp/source/interface/family evidence.

Ordinary `dev up` must never register routes or mutate firewall state. Legacy broad
binding is not safe private mode. Private opt-in must refuse unsupported protection
before any process or infrastructure startup. Do not recommend a socket bridge
until mount, permission, target, restart and teardown support exists and is tested.

## Operator Prerequisites

Run root-tier provisioning before user-tier Caddy context installation. The step numbers
belong to separate runners: root `62-firewall-rule` installs the CLI before user
`60-caddy-context` when the root tier is run first. Root `60-caddy` precedes step 62
and only warns if firewall tooling is missing; that warning does not authorize
private backend startup. On an approved host, an operator can
install just the prerequisite from a root shell in the bootstrap repository:

```bash
./init.sh 62-firewall-rule
```

Expected result: `/usr/local/sbin/firewall-rule` and its systemd units are
installed. With running central Caddy or an existing registry, the step also
initializes/reconciles the registry, configures caller identity, enables the
reconciliation timer/status socket, and mutates only the owned nftables table;
fresh non-Caddy hosts defer registry activation. Public Caddy provisioning
only warns if the CLI is absent; private startup refuses an absent or unusable
CLI. Before starting private listeners, the operator must register policy using
`init.d/62-firewall-rule/OPERATIONS.md`, verify exact live protection, and establish
the matching effective source-gated private Caddy route. CLI installation or
registry convergence is not startup authorization.

On the approved disposable host, record these non-secret diagnostics manually.
Root shell commands are for the operator only; do not paste secret-bearing output.

```bash
# Operator root shell, both families; inspect only, no mutation.
iptables --version
ip6tables --version
iptables-save
ip6tables-save
ufw status verbose
ip -brief address
systemctl is-active docker
systemctl is-active crowdsec-firewall-bouncer
```

Expected evidence: one known Docker firewall backend/frontend, exact hook order
before early accepts/conntrack, actual NetBird interface lifecycle, both families,
no unprotected alternative publication/direct-routing path and retained SSH/access.
These diagnostics alone do not prove continuity. Inspect sanitized Docker network
and publication data manually without disclosing container environment/credentials.
Do not deploy the untested source or grant broad sudo access. Step 62's
provisioning scope is the shared firewall registry, its root-owned caller identity,
the dedicated owned nftables table, and its reconciliation/inspection units; it
never starts an application backend.

## Source Contracts

| Owner | Contract |
|---|---|
| `init.d/62-firewall-rule` | Versioned native TCP schema, root registry, atomic dedicated inet table, permanent deny tombstones |
| `init.d/60-caddy/stack/bin/caddy_route.py` | Public/private intent, exact hostname ownership, terminal source-IP gate, full effective config and durable recovery |
| `user/init.d/30-scripts/scripts/dev.d/private-preflight.mjs` | Explicit private frontend startup, live exact firewall and Caddy route checks, no automatic mutation |
| `init.d/63-omnigent` | Root prerequisite/registration orchestration and deploy-user loopback or verified native Omnigent backend; exact firewall-before-route registration, fresh activation gates and no root-owned application files |
| `user/init.d/30-scripts/tests/private-dev-fixture` | Explicit Vite host/HMR config, API/WS and frontend counters, disposable probe |
| `init.d/60-caddy/context.py` | Source docs/skills for user 60-caddy-context and root-generated discovery at /opt/infra/caddy/central.json |

Firewall examples and exact operator initialization/recovery commands are in
`init.d/62-firewall-rule/OPERATIONS.md`, installed as stack
`docs/firewall-operations.md` by the context generator.
The strict schema is `init.d/62-firewall-rule/policy.schema.json`. Root-owned
`/etc/bootstrap-firewall-rule/operator.json` defines a reserved static Caddy IP
and bridge interface. Current dynamic IPs, gateway addresses and bridge subnets
are not stable caller identity. Use the tracked static-address compose override
template only in an approved operator recovery window.

Supported firewall purposes are `overlay_host_service` and `caddy_host_backend`.
They own the selected native TCP port across host addresses and both families.
Docker publication/direct-routing and managed socket bridges are deliberately
unsupported. Their schema/transport combinations reject rather than silently
install incomplete protection. The inspected empty FORWARD hook is not publication
protection. Local host users/processes are within the trust boundary.

The native `overlay_host_service` schema currently rejects whole-overlay CIDRs,
unlike the supported full-overlay Caddy ingress contract. Aligning that native
schema requires a separately authorized executor/schema change, an update to
`test_empty_broad_overlay_and_overlapping`, and refreshed offline checks; this
documentation pass does not change runtime enforcement or claim native support.
The `caddy_host_backend` caller remains the exact reserved Caddy identity.

Private route JSON has exactly `version`, `hostname`, `allowed_sources` and
`upstream` (`transport`, `host`, integer `port`). `host_tcp` uses an explicit IP;
`edge_tcp` uses a service label and does not prove shared-edge isolation. CIDRs
must be explicit; an empty list explicitly disables source-IP gating. For overlay
ingress, allow the entire overlay or leave the route ungated and delegate peer
authorization to NetBird ACLs; on an open LAN, source-CIDR restrictions are
optional. Broad Caddy ingress does not broaden the separately protected native
backend caller policy. Unknown fields, duplicate keys and unsupported forms
reject. Public compatibility is restricted to canonical default-HTTPS site blocks;
alternate listeners, catchalls, redirects/imports and unsafe wildcard handlers need
explicit migration. No arbitrary private snippets or ordinary public downgrade.

After source acceptance, an operator-approved route workflow is:

```bash
# Deploy user, disposable fixture only; these mutate routes and need approval.
caddy-route validate-private fixture-web "$FRONTEND_ROUTE_POLICY"
caddy-route validate-private fixture-api "$API_ROUTE_POLICY"
caddy-route register-private fixture-web "$FRONTEND_ROUTE_POLICY"
caddy-route register-private fixture-api "$API_ROUTE_POLICY"
caddy-route list --json
```

Each policy uses a separate exact configured hostname and the protected native
backend's explicit bind/port. Reserve both frontend and API private upstreams;
neither may also be exposed by a public Caddy route or an ambiguous upstream alias.
Route registration precedes backend activation, so authorization can be checked
without an upstream listening. HTTP automatic redirects and certificate warming
remain independent of authorization and must never invoke an app.

`deny APP` and private `deregister APP` retain private hostname intent with a
terminal 403. Public conversion requires a separate `deny`, then explicit
`convert-public APP snippet.caddy`; it is never an ordinary register operation.
Root firewall `deregister` keeps port-deny tombstones indefinitely; there is no
unproved retirement/port-reuse shortcut.

## Disposable Vite Recipe

Step 30 installs fixture sources at `$HOME/share/bootstrap/private-dev-fixture`
without installing dependencies or starting anything. Direct pins are Vite 8.4.2
and ws 8.23.2 from official npm metadata. The shipped npm lockfile was verified
with a clean scratch-directory `npm ci --ignore-scripts --no-audit --no-fund`
and successful Vite/ws imports. No fixture server was started.

Copy the fixture into an operator-owned disposable working directory, review its
`.env.example` and `.probe.env.example`, then install dependencies as a non-root
user after network/install approval. Run API and frontend in separate terminals;
neither command registers a route or firewall rule:

```bash
npm run api
npm run frontend
```

The default is loopback-only local calibration, not Docker-Caddy reachability.
For approved native-host staging, configure `PRIVATE_DEV_TRANSPORT=host_tcp`, an
explicit numeric bind, both firewall app IDs and both private Caddy route IDs.
Root step 62 provisions the status socket and reconciliation timer when central
Caddy or an existing registry is available; fresh non-Caddy hosts defer registry
activation. Both API and frontend must see fresh
authoritative root inspection and matching effective private Caddy identities
before listening. Failed/missing inspection refuses; no cache or caller assertion
substitutes for live protection. See fixture README for exact configuration keys.

Ordinary `dev up` retains legacy binding/discovery and performs no policy/route
mutations. Explicit generic private startup is frontend-only: require
`DEV_PRIVATE_MODE=1`, `DEV_PRIVATE_TRANSPORT=host_tcp`, `DEV_PRIVATE_HOSTNAME`,
`DEV_PRIVATE_FIREWALL_APP`, `DEV_PRIVATE_ROUTE_APP`, explicit `FRONTEND_DEV_HOST`
and `FRONTEND_PORT`. Custom backends, Air/uv and infrastructure startup refuse in
this mode; activate a separately protected API via the fixture workflow. Vite
receives strict pinned-port arguments and hostname/wss/443 configuration, which
the application must consume. Changed port, lost protection or missing gate
prevents readiness and compensates the newly started frontend.

Live inspection is point-in-time, not a lease against subsequent hook deletion.
Normal per-table manager updates should preserve the dedicated table, but that
must be demonstrated on staging. Uncontrolled flush/hook-loss lifecycles require
backend quarantine/refusal; timer repair and a pre-start check do not prove no
exposure window. Do not activate until applicable operator lifecycle gates pass.

Omnigent uses the same native-TCP protection contract but binds only the freshly
probed default-bridge gateway, with one Caddy route without source-IP limiting
and a caller-only `/32` firewall source. Root step 63 validates both
policies, registers firewall protection before the private route, and requires a
fresh topology/firewall/route gate before deploy-user installation and every
start/restart. Standalone performs no registration. Partial registrations remain
for diagnosis and retry; no automatic deny, deregistration or rollback occurs.
FQDN/upstream changes need a new route app; port changes need new route and
firewall apps. Deny the old route before stopping the old backend and retain
tombstones. Active endpoint migration is never performed by restarting the unit.
Exact commands and acceptance are in `omnigent/linux-deployment.md`.

## Offline Checks

Run as an ordinary user from the bootstrap repository, never with sudo:

```bash
bash tests/private-dev-routing.sh
```

The entrypoint uses existing offline dependencies, syntax/lint checks and injected
unit/configuration tests. It never runs live provisioners or accesses Docker.
The 2026-12-14 follow-up ran this entrypoint successfully: 77 firewall tests,
50 Caddy/context tests and 22 dev/fixture tests, plus its syntax/lint checks.
Generated-context equivalence is covered. Earlier execution-denial notes are
historical; actual adapter, parser and live network acceptance remain separate.

Actual Caddy custom-adapter checking is separate:
`uv run --no-project python init.d/60-caddy/tests/operator_caddy_adapter.py --container caddy`.
This passed on 2026-12-14 against the existing Caddy 2.11.4 container with acmedns
and CrowdSec modules, using version/list-modules/adapt only and sanitized environment.
It requires a matching local custom binary/modules or the explicitly authorized
existing-container adapter mode; it must not silently downgrade
to mock or stock-Caddy acceptance.

For approved disposable parser testing only, the root operator can create an
empty namespace and run the isolated actual-nft round-trip. This is not host packet
path proof and must never be executed by an agent:

```bash
ip netns add bootstrap-fw-parser
/usr/bin/python3 tests/operator_nft_parser.py --namespace bootstrap-fw-parser
ip netns delete bootstrap-fw-parser
```

Expected result is parser acceptance and exact object comparison for replacement
and tombstones inside that namespace. On failure, retain the diagnostic and remove
only the dedicated namespace manually; never flush the host ruleset.

## Staging Matrix

Each test records timestamp, source, interface/family, expected/observed status and
independent frontend HTTP/upgrade and API/WebSocket counters before and after.
Observer reads are calibration paths, not app requests. Separate authorized NetBird,
unauthorized NetBird and non-overlay machines are mandatory.

| Check | Expected |
|---|---|
| Authorized HTTPS, API, HMR | Valid certificate; allowed, with counted upstream activity |
| Unauthorized peer, public-IP Host/SNI | Terminal denial; zero upstream delta |
| Spoofed forwarded headers, every path, upgrades | No change in connection-source authorization |
| Host/SNI mismatch, aliases, case/trailing dots | Defined tested fail-closed behavior |
| HTTP redirects, HTTP/2, HTTP/3 if enabled | No alternative upstream access |
| Native INPUT and Docker FORWARD direct backend | Only explicitly intended callers can connect |
| IPv6 and direct routed containers | No alternate path; absence must be proved |
| Other edge containers | Denied unless explicitly within documented trust boundary |
| Boot, Docker/UFW/network/NetBird events | No exposure window; public/SSH/overlay remain reachable |
| Failed update/removal, corruption, concurrent update | Prior protection remains; visible error/drift |
| Established WebSocket revocation | Residual lifetime measured; no immediate-revocation claim |

## Teardown and Recovery

Make the private route terminal-deny first; confirm counters remain unchanged from
all denied vantages. Stop/unpublish backend and any bridge. Prove direct access is
gone in both families before retiring protection. ACL/DNS cleanup follows exposure
removal. Retain a deny tombstone if retirement cannot be proved; do not remove the
last rule from a listening service. Recovery must restore a gated generation, never
an older public upstream. Already upgraded sockets can persist until terminated;
immediate revocation needs a separately approved operator mechanism.

No live mutation has occurred in this execution, so its rollback is to leave the
host unchanged. On staging, capture an operator-approved gated backup and exact
service-specific stop/restore commands before startup. Current public registration
is not an acceptable private backup or teardown mechanism. Do not flush firewall
tables, restore a historical whole-host ruleset or blindly restart shared Caddy.

## Troubleshooting

| Symptom | Safe diagnosis |
|---|---|
| Host blocked | Check explicit Vite allowed hostname; never disable host checks |
| HMR fails | Check app consumes `wss`/443/hostname and upgrade gate; count upstream upgrades |
| Upstream unreachable | Verify transport/mount/caller identity; do not widen bridge allowlist |
| DNS stale | Compare overlay address and split DNS from each approved vantage |
| Gate permits both peers | Inspect actual remote source; stop for collapsed NAT identity |
| Firewall drift | Inspect both hook attachments and rule bodies; quarantine before backend activation |
| Hash unchanged but live differs | Compare effective Admin API state; hash is not evidence |

## Remaining Acceptance

The operator installed the updated step 62 executor, verified source equality,
reserved Caddy's address and registered a native test policy. Manual reconciliation
produced a protected authoritative check at 05:16 UTC; recurring NetBird wt0 accepts
caused drift and refusal again by 05:21. At 05:25 the operator accepted that
recurrence and relies on NetBird ACLs. Current inspection tolerates only those
exact known external-chain rules with variable counters; other foreign drift
still refuses. The broad wt0 INPUT accept bypasses app denial by design of this
accepted trust model, not as independently test-verified Caddy-only isolation.
Latest recorded offline integration passed 149 tests, including 77 firewall tests.
See the acceptance record's operator compatibility follow-up; earlier unchanged-host
statements describe the source finishing pass, not later manual operator work.

Offline integration and independent correction review are complete.
The current acceptance record consolidates all security requirements, deliverables
and criteria with explicit evidence boundaries. Bounded native-TCP source-ready
is reported; full original transport coverage and deployment are not complete.
Actual Caddy adapter, dependency lock and clean install are verified. The operator-run
isolated nft parser/object replacement passed on 2026-12-14; it does not prove
live packet paths or lifecycle safety. Installed
context, remote both-family negative counters, public/SSH/NetBird preservation, boot/restart/reload/reconnect,
revocation and rollback checks remain operator deployment gates. Publication and
socket transports are unsupported deviations, not tests silently skipped as passed.

At 05:29 UTC the user approved disposable staging setup, recovery access and
public/SSH/NetBird baseline collection, selecting the current host for baseline-only
work. Approval does not prove recovery access or permit bypassing drift. Keep
private backends stopped; verify baselines and recovery before further setup.
