# Bootstrap: Private Dev Routing and Firewall Registration

## Execution Status: December 14, 2026

This section records current execution evidence and supersedes historical discovery
or blocker statements below. The original requirements remain the acceptance
baseline; implemented source and offline checks do not prove live protection.
Detailed evidence and historical milestones are in
[`docs/private-dev-routing-acceptance.md`](docs/private-dev-routing-acceptance.md).
The current workflow is [`docs/private-dev-routing.md`](docs/private-dev-routing.md).

### Approved Delivery Scope

The user approved native-host TCP delivery with `overlay_host_service` and
`caddy_host_backend` policy purposes. Docker-published/direct-routing backend
enforcement and managed socket bridges are explicitly deferred and must refuse;
their original-plan requirements are not silently counted as passed. Generic
private dev startup is frontend-only; the disposable fixture has separately
protected frontend/API endpoints. Shared-edge transport does not itself establish
caller isolation. Inspection remains point-in-time, not a continuous-protection lease.

### Operator Acceptance Decision: 05:25 UTC

The operator explicitly accepts NetBird's broad `wt0` ACCEPT insertions and relies
on NetBird ACLs for that overlay access boundary. This recurrence is no longer a
blocker to further plan execution under the operator's accepted scope. Stop further
reconciliation/redesign work for this issue unless separately requested.

Record backend isolation as **operator-accepted, not independently test-verified**.
This is an acceptance decision/deviation from the original exclusive Caddy-caller
enforcement criterion, not evidence that the criterion passed. The earlier
check-live success was point-in-time; current CLI still reports drift and refuses
after the insertions recur. No inspection/preflight bypass has been implemented.
Private Caddy gating and the other staging/remote/lifecycle checks remain separate.

### Completed Source Work and Resolved Blockers

Later operator installation/compatibility follow-up: step 62 installed, Caddy now
has an explicit reserved caller identity, and a native TCP test policy registered
with converged owned rules. Initial check-live refused opaque iptables-nft xt
expressions. Current source adds narrow audited compatibility/port exclusion and
root diagnostic support and NetBird mark/MSS compatibility; 149 offline tests pass
and targeted independent review findings are resolved. Updated executor installation
passed; manual reconciliation produced generation 2 and a protected authoritative
check-live at 05:16 UTC. By 05:21 UTC, broad wt0 accepts had returned and inspection
reported drift again. The operator subsequently accepted that recurrence as described
above; continuous exclusive table ownership was not demonstrated.
This supersedes earlier unchanged-host descriptions for operator
work only; no agent privileged mutation or deployment was performed.

| Item | Current artifact / observed result |
|---|---|
| S1 source ownership/topology audits | Three independent source audits completed; operator-supplied Docker/NetBird/bridge diagnostics resolved initial static topology uncertainty, not live isolation |
| S2 native TCP firewall tooling | `init.d/62-firewall-rule`: strict schema/examples, owned inet table, sealed registry/recovery, deny tombstones, inspection, units and tests |
| S3 private Caddy registry | Constrained private policy, exact hostname/private intent, terminal source-IP gate, sealed recovery and read-only effective inspection |
| S4 dev/fixture source | Strict private frontend preflight/port handling and disposable Vite/API/WebSocket fixture; incomplete/stale inspection contract finding repaired |
| S5 provisioning/context/docs | Source-owned discovery/skills/docs generation integrated; offline generated-context equivalence tests pass |
| Independent source review | Prior journal integrity, inspection consistency, missing-manifest and pending-transaction findings repaired; final preflight correction readback found no remaining code issue within those corrections |
| Offline execution permission | Earlier Bash denial is historical; current-session integration execution is permitted and completed |
| Offline integration | Latest `bash tests/private-dev-routing.sh`: syntax/lint plus 77 firewall, 50 Caddy/context and 22 dev/fixture tests pass; 149 tests total |
| Fixture dependency reproducibility | Shipped npm lockfile; clean scratch `npm ci --ignore-scripts --no-audit --no-fund` and Vite 8.4.2/ws 8.23.2 imports pass; no server started |
| Actual nft parser/object check | Operator-run local empty namespace test passes initial policy and deny-tombstone replacement; namespace cleanup confirmed; redundant TCP protocol generation corrected without weakening drift checks |
| Actual Caddy adapter | Existing container Caddy 2.11.4 with acmedns/CrowdSec: `uv run --no-project --offline python user/init.d/60-caddy/tests/operator_caddy_adapter.py --container caddy` passes one production compile test; no standalone binary/build needed |
| Final coverage consolidation | Current acceptance record maps all 10 security requirements, deliverables and criteria 213-225 to exact evidence and scope exclusions; independent read-only coverage audit completed; offline integration passed again |

The Caddy check used explicitly authorized version/list-modules/adapt commands
only, with sanitized environment and generated configuration over stdin. It did
not reload Caddy, change routes, query the live Admin API or restart services.
The nft namespace check was executed by the operator, not by an agent. Neither
check constitutes remote packet-path or lifecycle acceptance.

### Remaining Acceptance Gates

- At 05:29 UTC the user approved disposable staging setup, recovery access and
  public/SSH/NetBird baseline collection, then selected the current host for
  baseline-only work. Recovery readiness and baseline results still require
  verification; approval is not evidence. Keep private backends stopped while
  inspection refuses, with no drift bypass or renewed reconciliation/redesign.
- At 05:32 UTC the user confirmed there are no existing websites. Existing public
  website regression baselines are not applicable; do not require arbitrary URL
  probes. Installed non-root fixture inspection returned unavailable and
  non-authoritative, so private backend startup remains refused.
- Remaining installed tooling/context consistency; static Caddy reservation and
  firewall executor source equality have been checked.
- Distinct Caddy-observed authorized/unauthorized peer source identities through
  actual ingress; stop on NAT identity collapse rather than widening allowlists.
- Remote HTTPS/API/WebSocket/HMR, spoofed-header, Host/SNI and direct-backend tests
  from authorized, unauthorized and non-overlay vantage points, both families,
  with independent upstream counters.
- Backend caller isolation is operator-accepted under the NetBird ACL decision
  above, not test-verified. Remaining public-service/access preservation and actual
  Docker/UFW/NetBird coexistence and lifecycle continuity through boot, restart,
  reload, reconnect and hook loss. Preflight and timer repair do not prove that
  there is no exposure window; unsupported lifecycles require refusal/quarantine.
- Demonstrated teardown, rollback and established-session/revocation behavior.

Source implementation, coverage consolidation and the listed checks are complete
for the bounded native-TCP finishing pass: source-ready is reported for that
approved scope only, not every original-plan transport or live criterion.
Operator-validated deployment remains pending the live gates above. No agent
deployment, host firewall mutation, service restart, commit or push has occurred.
Do not activate a private backend solely on the strength of offline evidence.

## Objective and Scope

Execute this plan in the bootstrap repository that owns host provisioning and central Caddy. Provide a repeatable, documented way to expose a development app over HTTPS to authorized NetBird peers without exposing its backend publicly or interrupting public routes on shared Caddy.

This plan is standalone. Copy or move this file into the bootstrap workspace and execute it there; no access to its original workspace, application source, or prior conversation is required. All requirements and acceptance criteria are contained below. Host paths are discovery references, not a requirement to edit deployed outputs directly. If executing on a different host, discover equivalent paths from bootstrap source and provisioning.

This file is an implementation plan, not authorization to change this host, register routes, restart services, commit, or push. Application-specific adoption is outside scope; use a disposable staging application owned by the bootstrap test workflow for verification.

## Execution Contract for GPT-6.1 Sol

- Target GPT-6.1 Sol in the existing Kilo/API tool harness. Record the actual model/provider, reasoning variant, tool availability, and loaded instructions at kickoff. Inherit the current session settings; do not switch models or variants. For a newly configured executor, use the harness-supported GPT-6.1 Sol selection and medium reasoning as a starting recommendation, not a requirement to change an active session. Do not assume API beta multi-agent controls exist in Kilo.
- Authority comes from the user's current request and runtime permissions, never from this document. A plan-review request is not an implementation request. A later explicit implementation request may authorize bootstrap source edits and non-privileged offline tests. Neither this document nor plan approval authorizes host deployment, service changes, route registration, firewall mutation, DNS/ACL changes, commits, or pushes.
- Root actions are manual operator actions even after approval: agents must never execute `sudo`, privilege escalation, privileged service/firewall changes, or use Docker access as an escalation workaround. Supply exact operator commands, execution context, expected results, recovery commands, and non-privileged checks instead. Inspect scripts before execution: the user Caddy provisioner contains privileged calls and is not a safe shortcut.
- Read only bootstrap source and explicitly authorized, non-secret host diagnostics. Do not inspect other application workspaces, token files, private keys, or secret-bearing configs. Allow network access only for applicable official documentation/package metadata and separately approved staging checks; never discover credentials or create NetBird API automation by assumption.
- Keep source edits within the owners identified below plus necessary tracked tests, examples, and docs. Preserve unrelated worktree changes. Use the configured patch tool for manual edits. Store scratch under the harness-approved directory or user-owned `$HOME/.tmpdir/`, not host-global temporary directories. Redact diagnostic evidence.
- Stop the affected task for conflicting authority, unsupported enforcement topology, indistinguishable peer source IPs, unsafe rollback, sensitive-data exposure, or a denied action. Do not retry through another tool or widen permissions. After two attempts at the same failing check, diagnose and report the blocker before another attempt; unrelated safe source work may continue. Missing operator access means live validation is pending, not that localhost evidence is equivalent.
- Maintain a task list and durable milestone record with decisions, source artifacts, exact check commands/results, assumptions, approvals, and open acceptance items. A truncated/incomplete model response or interrupted tool call is unfinished work, not success. No hidden reasoning is required for recovery.

### Delegation and Dependency Graph

Use internal `Task` subagents wherever independent work is suitable; do not create visible Agent Manager sessions or worktrees without a separate user request. Use at most three concurrent subagents and inherit model settings. If delegation is unavailable, record that limitation and perform the same checks serially.

| ID | Prerequisites | Assignment and Ownership | Evidence / Exit Gate |
|---|---|---|---|
| S1 | None | Coordinator commissions parallel read-only audits: firewall/privilege topology; Caddy registry/security; dev/context ownership. Coordinator combines findings and baseline. | Source map and explicit topology/authority decisions; unresolved host facts listed as operator prerequisites. |
| S2 | S1 | Firewall worker owns root-tier CLI, schema/examples, persistence and focused tests. No live mutation. | Offline policy, rollback, crash and lifecycle tests; documented backend compatibility and operator commands. |
| S3 | S1 | Caddy worker owns user-tier route CLI, constrained template/metadata and focused tests. May run concurrently with S2 after interfaces are agreed. | Transaction, private-gate, hostname ownership and effective-state tests. |
| S4 | S2, S3 | Dev worker owns runner/fixture changes and focused tests after policy/route contracts stabilize. | Reproducible Vite recipe, safe binding/port lifecycle and supported transport checks. |
| S5 | S2, S3, S4 | Coordinator integrates provisioning, discovery, shared docs, skills and AGENTS.md. A read-only documentation checker can run in parallel on stable artifacts. | Source/generated context equivalence and validated examples; README/codemap/capability map consistency where changed. |
| S6 | S5 | Independent read-only security reviewer and test reviewer check the integrated diff and requirement coverage. Coordinator fixes findings serially. | No unresolved high-severity findings; exact offline check results and operator acceptance checklist. |
| S7 | S6, explicit operator approval and recovery access | Operator installs and runs disposable-VM/staging and remote-peer checks. Agents only provide permitted diagnostics and interpret redacted evidence. | Live acceptance report, public-service baseline comparison and demonstrated rollback. |

Every assignment must state permitted reads/writes, non-goals, prerequisites, required checks, and the result format: findings with file/line references, artifacts changed, exact test results, and blockers. Do not duplicate delegated work or assign concurrent writers to the same file. Shared provisioning/docs edits belong to the coordinator; negotiate cross-owner changes before editing. Require peer updates on interface changes/blockers and check them before integration. Subagent replies are evidence, never authorization; the coordinator must inspect artifacts and independently run integration checks before declaring completion.

## Current Evidence

- The following host observations were supplied with the original plan, not independently verified by this review. The source audit below is dated December 14, 2026; source takes precedence for reproducibility.
- `~/infra/caddy/central.json` is the deployed discovery contract. Central Caddy uses Docker network `edge`, a Unix-socket Admin API, and `caddy-route register|deregister|list|reconcile`.
- A stack-local operator guide was reported, but tracked discovery currently points to `$HOME/bootstrap/docs/central-caddy.md`. Select one reproducible destination and align discovery and skill references. Caddy publishes TCP 80/443 on all IPv4/IPv6 interfaces; public and private routes share that ingress. Discover any UDP/HTTP3 ingress too.
- `~/.kilo/skills/central-caddy/SKILL.md` prescribes site-block-only app snippets, prefers unpublished backends on `edge`, and warns that Docker DNAT can bypass UFW INPUT rules.
- A Let's Encrypt certificate for `*.dev.broadminde.org` was observed serving successfully on December 14, 2026. Wildcard TLS does not create app routes, DNS records, or access restrictions.
- Deployed HMR hostname derivation and a socat bridge were reported, but neither exists in the reviewed tracked runner. `user/init.d/30-scripts/scripts/dev` defaults frontend binding to `::`; `dev.d/50-vite.sh` supplies `VITE_BACKEND_PORT` and discovers Vite's chosen port from logs. Treat source/deployment drift explicitly; do not claim HMR or socket support is shipped until implemented and tested.
- `~/netbird-docker/AGENTS.md` and `README.md` require least-privilege overlay access, firewall rules, NetBird ACLs, and authorized/unauthorized/non-overlay verification. Pending files under `_plans/` are not deployed policy.
- No app-scoped firewall-registration CLI or complete private-dev onboarding workflow was found. Application-side Vite hostname and HMR configuration must be documented and verified using a bootstrap-owned staging fixture, not assumed to be supplied by runner environment variables alone.

Reconfirm these facts against bootstrap source and the target host before implementation. Discover actual paths and provisioning owners; do not treat deployed generated files as editable source.

### Authoritative Source Owners

- Caddy: `user/init.d/60-caddy/run.sh`, `stack/bin/caddy-route`, `stack/compose.yaml`, `stack/Caddyfile.tmpl`, `stack/wildcard.caddy.tmpl`, and `kilo/skills/central-caddy/` under that step.
- Dev runner: `user/init.d/30-scripts/run.sh` and `scripts/dev{,.d/50-vite.sh}` under that step.
- Host networking: `init.d/52-ufw/`, `init.d/50-docker/`, `init.d/54-crowdsec/`; privileged installation precedent: `init.d/30-passwordless-sudo/`. Add the firewall executor in the root tier, not the user-owned Caddy tree.
- Shared context: `AGENTS.md`, `README.md`, `docs/codemap.md`, `docs/central-caddy.md`, configuration examples and capability declarations where changed. Existing source-owned test precedent: `user/init.d/37-kilo-settings/tests/`; do not assume there are no automated tests.

## Security Contract

1. Keep shared Caddy ingress available to existing public services. Do not globally restrict 80/443 merely to make one hostname private.
2. Every private site must deny unauthorized requests at Caddy, including all paths, API requests, and WebSocket upgrades. Default to deny before invoking any upstream handler.
3. Base authorization on the connection source (`remote_ip`), not arbitrary forwarded headers. If an intentional upstream proxy exists, document its trust boundary and prove client-IP handling before enabling access. Do not globally trust a CDN or forwarded headers as a shortcut.
4. Require explicit ingress source CIDRs. Always authorize the entire overlay at Caddy ingress; NetBird enforces its own peer ACLs, so narrower overlay client CIDRs and per-peer allowlists are not required. On an open LAN, source-CIDR restrictions are optional. IP gates supplement, rather than replace, application authentication and NetBird ACLs.
5. Validate the source IP Caddy actually observes over NetBird through Docker's published port. If NAT collapses authorized and unauthorized traffic to the same address, stop: redesign ingress rather than allowing the shared gateway address.
6. DNS is naming, not authorization. Split DNS should resolve the private hostname to the host's current overlay address; public-IP requests with the same Host/SNI must still be denied.
7. Backends must not be directly reachable from unauthorized clients. Prefer an unpublished `edge` service or a Caddy-visible Unix socket. Use TCP publication only with verified backend firewall protection.
8. Cover IPv4 and IPv6 explicitly. An absent IPv6 policy must not permit an alternate access path. Preserve existing SSH, NetBird connectivity, and public services.
9. Define the local trust boundary. An unpublished service on shared `edge` may be reachable by other containers; if those are not trusted callers, use a dedicated Caddy/backend network or verified isolation. Deploy-user ownership and Docker access do not protect against a malicious deploy user; this contract prevents unauthorized network access and accidental/constrained CLI misuse.
10. Define revocation for established HTTP/WebSocket/backend connections. Request-time IP matching does not terminate already upgraded WebSockets. If immediate revocation is required, specify an operator-approved connection-termination mechanism; otherwise document the residual session lifetime without promising immediate revocation.

## Implementation Steps

### 1. Establish Bootstrap Ownership and Baseline

- Locate the source provisioning steps/templates for central Caddy, `caddy-route`, host firewall persistence, dev runner, installed agent skills, and generated operator docs/discovery.
- Inspect existing firewall manager and INPUT/FORWARD/DOCKER-USER behavior, Docker network mappings, NetBird interface lifecycle, and IPv6 policy. Select one compatible enforcement backend; do not introduce a competing firewall manager.
- Capture a non-secret baseline of public-route behavior, connectivity, registered routes, and effective firewall policy. Establish rollback and a recovery path before live mutation.
- Determine whether NetBird policy management is manual or automated. Do not assume API credentials or permission to create ACLs; document operator-managed ACL steps if necessary.
- Before S2/S3, record the topology decision: actual Docker firewall backend, UFW/CrowdSec compatibility, INPUT versus forwarding paths, original published versus post-DNAT port matching, IPv6 routing/publication, bridge and host-originated traffic, Caddy caller identity and rule placement relative to early accepts/conntrack. Default Docker bridge configuration does not establish `edge` topology. If host evidence is unavailable, implement only explicitly supported topologies and defer live compatibility claims.

### 2. Add an App-Scoped Firewall CLI

Use a command such as `firewall-rule`, with subcommand conventions similar to `caddy-route` but root-owned installation, dependencies, registry and persistence:

```sh
firewall-rule register <app> <policy-file>
firewall-rule deregister <app>
firewall-rule list
firewall-rule reconcile
```

- Use the existing bootstrap CLI implementation style and naming conventions. Prefer a small implementation over a generic firewall framework.
- Define one strict, versioned, declarative policy schema and publish a tracked example. Include the app owner/name, supported purpose, protocol/port, ingress scope, allowed source CIDRs, and the destination/backend identity needed to enforce it. Decide exact fields after inspecting existing networking.
- Support the concrete needs: overlay-only host services and protection of a host-published backend while permitting Caddy. Make clear that a shared-port hostname gate is a Caddy policy, not a firewall rule.
- Validate types, IP families, CIDRs, port ranges, app identifiers, overlapping/conflicting policies, and unsupported combinations before mutation. Reject arbitrary shell commands and raw firewall fragments.
- Store normalized desired state in a bootstrap-owned registry. Make `register` an idempotent update, `deregister` remove only that app's owned policy, and `reconcile` restore desired state without touching unrelated rules.
- Use dedicated owned chains/tables and stable rule ownership markers appropriate to the existing backend. Never flush the host firewall or replace policies owned by Docker, NetBird, UFW, or other apps.
- Serialize mutations, validate the complete candidate state, apply using the backend's safe transaction mechanism, and restore the prior registry/policy on failure. Surface actionable errors and nonzero exit codes.
- `list` must distinguish desired state from effective state and expose drift without revealing secrets. Provide a non-mutating validation/preview mechanism using the existing CLI's conventions if possible.
- Persist and reconcile after boot and relevant Docker/network lifecycle events. Avoid rules pinned to ephemeral container IPs; account for NetBird address changes and unavailable interfaces with fail-closed behavior.
- Restrict registry writes and privilege escalation to the intended operator. Define narrowly scoped installation/sudo behavior rather than broadly granting arbitrary firewall commands.
- Freeze the schema before delegation crosses interfaces: reject unknown keys and unsupported versions; canonicalize addresses/host identities; reject empty/unbounded allowlists, shared 80/443 ownership, traversal/symlink inputs, shell interpolation and unsafe identity resolution. A full-overlay Caddy ingress range is explicit and bounded, not an unbounded allow-all. Define Caddy-only native backend caller identity without authorizing every bridge container. Registry corruption must retain protection, never become an empty allow-all policy.
- Install a root-owned executor with fixed dependency paths, controlled environment and safe policy-file reads; never execute imports/helpers from a deploy-user-writable location. Specify permitted operators, policy ownership and narrowly scoped manual sudo usage. A user-owned wrapper may provide preview/help but cannot own privileged logic.
- State transaction scope honestly: separate IPv4/IPv6 restore calls are not cross-family atomic. Use a proved compatible atomic mechanism or staged deny guards plus compensation and durable crash recovery. Restore only owned state, never a whole historical host ruleset over concurrent Docker/UFW/NetBird changes. Cover failures between effective-rule application and registry commit.
- Ensure continuous protection before backend start/publication and during boot, Docker restart, UFW reload, hook loss, network recreation and NetBird reconnect, not merely eventual repair. Inspect hook attachments as well as rule bodies. If the selected backend cannot guarantee continuity, prevent backend activation or quarantine it and report the unsupported lifecycle.
- `deregister` must reject removal while the protected backend is still exposed, or retain a deny tombstone until retirement is confirmed. Specify port reuse and interrupted teardown; do not remove the last protection from a listening service. Keep unrelated policies unchanged.

### 3. Standardize Private Caddy Routes

- Define a tracked private-route template using a source-IP matcher with explicit ingress sources, including the entire overlay, and a terminal denial handler. Keep backend handlers entirely inside the authorized branch.
- Implement the smallest reliable registration enforcement so a route declared private cannot omit or bypass its gate. Prefer reusing `caddy-route` and generating a constrained template over accepting arbitrary private snippets with a superficial regex check.
- Keep the existing public registration workflow intact. Record private/public intent in managed metadata or an equivalent explicit contract, and show it in route inspection output.
- Validate generated Caddy configuration with the actual installed Caddy adapter. Confirm matcher and handler ordering, wildcard/specific-route precedence, duplicate-host rejection, and WebSocket behavior.
- Do not trust source headers, require narrower overlay client CIDRs at Caddy ingress, or widen access to a Docker gateway to compensate for NAT. Always allow the entire overlay and leave peer authorization to NetBird ACLs.
- Treat removal of a private route carefully: the wildcard placeholder must not expose a different upstream, and certificate warming must remain independent of app authorization.
- Repair existing mutation safety before adding private mode: serialize register/update/deregister/reconcile and provisioning; stage a complete candidate, preserve prior snippets and metadata, validate then atomically load, and recover disk/live state after any failure or interruption. Failed replacement or removal must preserve the old gate. Avoid shared temporary filenames outside the lock.
- Reconcile against effective Admin API state, not only `.last-pushed.sha256`. Detect stale autosave after restart and live gate/upstream changes; `list` distinguishes desired/effective/drift/unavailable and reports canonical hostnames, intent and authorization policy rather than server names alone.
- Reserve canonical private hostnames across the complete registry, including public snippets. Reject duplicate/overlapping claims, catch-all or wildcard shadowing, alternate listeners and redirects that could bypass a gate; validate adapted JSON semantics, not regex alone. Preserve compatible public registrations, but reject unsafe ones with migration diagnostics. Private-to-public conversion requires a separate explicit operator action; ordinary public registration cannot downgrade private intent.
- Test both HTTP Host and TLS SNI, including mismatches, aliases/case/trailing dots, HTTP redirects and HTTP/2 or HTTP/3 where enabled. Denial must not invoke an upstream. Reject ambiguous unsupported host/listener forms instead of inventing ordering guarantees.

### 4. Finish Dev Onboarding and Discovery

- Publish an explicit workflow: choose hostname and full-overlay ingress sources, configure split DNS and NetBird peer ACLs, select backend transport, register any required firewall policy, register the gated Caddy route, then verify end-to-end access. On an open LAN, source-CIDR restrictions are optional.
- For the dev runner, document hostname derivation, pinned/discovered frontend ports, HMR settings, and optional socket lifecycle. If adding automation, make it explicit opt-in; ordinary `dev up` must not silently create public exposure or privileged firewall changes.
- Verify socket mount visibility, permissions, connection target, and teardown before recommending the socket bridge. Verify Docker-to-host reachability before recommending the TCP fallback.
- Document Vite's app-side requirements: explicit allowed hostname, `wss` HMR through port 443, and consumption of the runner's configuration variables. Do not recommend `allowedHosts: true` or disabling host checks.
- Extend discovery with firewall CLI/schema locations and the private-route contract where useful. Deployment values belong in environment/config and tracked templates, not hardcoded application source.
- Define teardown and recovery ordering. Removing a Caddy gate must never temporarily leave an upstream public; removing a firewall policy must not leave its backend exposed.
- Ship a bootstrap-owned disposable Vite/API/WebSocket fixture with explicit allowed host and consumed HMR settings. Define pinned port/strict-port behavior or fail-closed rediscovery before routing a changed port. Existing broad binding is not a safe default: private opt-in must choose a proven safe bind/transport and refuse startup if protection is absent. Ordinary `dev up` must not create routes or firewall mutations; document any retained legacy bind behavior honestly.
- Recommend socket transport only after source-owned mount, permissions, target, restart and teardown support is implemented/tested. Otherwise mark it unsupported rather than documenting a hypothetical bridge. TCP fallback must separately verify native host INPUT and Docker forwarding cases, differing published/container ports, Caddy reachability and non-Caddy caller isolation.
- Teardown order: make the route terminal-deny (or prove safe no-upstream fallback), stop/unpublish backend and bridge, verify direct access is gone, then remove firewall protection. Recovery must restore a gated state, never an older public upstream; ACL/DNS cleanup follows exposure removal.

### 5. Install LLM Context and Complete Documentation

- Update bootstrap's authoritative agent instructions with short links to the detailed workflow rather than duplicating it.
- Update the bootstrap-owned central-Caddy skill/reference and install them through provisioning. Add firewall CLI context covering command syntax, policy schema, privilege boundary, persistence, inspection, rollback, and verification.
- Finish operator docs with public versus private examples, each backend transport, split DNS, NetBird ACL coordination, IPv6, boot reconciliation, debugging source-IP/NAT issues, and safe teardown.
- Include an end-to-end private Vite recipe, tracked policy/template examples, and a troubleshooting table for blocked hosts, failed HMR, unreachable upstreams, stale DNS, and firewall drift.
- Clearly distinguish implemented workflows from pending plans. Keep generated docs and installed context reproducible from bootstrap source; update relevant environment examples for any new settings.
- Replace existing one-interface/IPv4-only DOCKER-USER fallback advice and claims that it universally protects host listeners. Explain actual backend-specific packet paths, translated destinations, persistent ownership, caller trust and operator-only commands. Generate installed docs/skills/discovery in an offline fixture and compare them with authoritative sources without running the live provisioner.

## Verification and Acceptance

Automate schema/CLI tests and config-generation tests without requiring live host mutation. Run live tests only on an approved staging route/backend, with recovery available.

- Add tracked focused tests adjacent to their source owners and one documented offline integration entrypoint. Inject filesystem, firewall executor and Caddy API boundaries; tests must not require root, Docker daemon access, live registries or services. Use the installed Caddy binary when safely available or a documented compatible local adapter; mock-only adapter tests do not satisfy actual-adapter acceptance. Record dependency versions and missing adapter checks as pending.
- Add an operator-run disposable-VM/staging harness with explicit setup/cleanup, recovery console and separate authorized peer, unauthorized peer and non-overlay vantage points. Do not reuse existing application workspaces. Record timestamps, source/interface/family, expected status, observed status and upstream request counters for negative tests; a denial status alone does not prove the upstream was never invoked.
- Malformed, conflicting, unbounded non-overlay, and unsupported policies fail before changing desired or effective state. Explicit full-overlay Caddy ingress remains valid.
- Repeated registration is idempotent; failed application rolls back; concurrent mutation is safe; deregistration leaves unrelated policies unchanged.
- Boot, Docker restart, backend replacement, and NetBird reconnect preserve or safely restore enforcement. Missing dependencies/interfaces fail closed and produce visible diagnostics.
- Existing public routes remain reachable, and SSH/NetBird access is preserved.
- An authorized remote NetBird peer resolves the private hostname to the overlay address and can load HTTPS, API requests, and Vite HMR with a valid certificate.
- An unauthorized NetBird peer, non-overlay client, and public-IP request using the private hostname are denied before reaching the app. Test forwarded-header spoofing, all paths, and WebSocket upgrades.
- Direct backend access is denied except for explicitly intended callers. Test both host-service INPUT and Docker-published forwarding paths as applicable.
- IPv6 cannot bypass the private gate or backend policy. Test actual remote paths, not just localhost probes.
- Caddy's observed source IPs support the intended authorization boundary; retain redacted evidence for allowed and denied requests.
- `list`/inspection outputs identify registry drift and private-route intent. Documentation examples validate against the shipped schema and Caddy adapter.
- Failure injection covers second-family application failure, registry-commit interruption, malformed/corrupt state, unavailable dependencies, missing hook attachments, failed Caddy replacement/deregistration, unchanged-hash live drift and concurrent mutations. Revocation/session behavior and interrupted teardown match the documented contract.
- Route regression tests cover public/private conflicts, wildcard/catch-all fallback, alternate listeners, Host/SNI mismatches, header spoofing, all paths, upgrades and IPv6. Transport tests cover non-Caddy edge callers, direct/routed container IPv6 and native host listeners. Disabled/unsupported IPv6 must be proved unreachable, not silently skipped.
- Lifecycle integration checks verify there is no exposure window during startup, policy replacement, Docker/UFW/network events or NetBird disconnect, and that public routes plus SSH/NetBird remain available. Offline simulation is necessary but not proof of real packet-path behavior.

Report two distinct gates: **source-ready** requires source changes, passing offline checks, independently reviewed integrated artifacts and reproducible generated context; **operator-validated deployment** additionally requires installed context consistency and every applicable live/remote/lifecycle check. Missing dependencies, permissions or vantage points leave that gate pending, with an exact operator checklist. Do not label the overall deployment complete solely because a certificate is issued or Caddy configuration validates.

The final acceptance report must map every security requirement and deliverable to an artifact and exact observed check result (pass/fail/pending/not applicable with justification), distinguish mocks from real adapter and network checks, list remaining risks/deviations and approvals, and provide rollback commands and the safest current state. Source-ready does not mean staging acceptance evidence exists.

## Deliverables

- Bootstrap-owned firewall registration CLI, declarative schema/examples, persistence hooks, and tests.
- Enforced private Caddy registration/template contract with public-route compatibility tests.
- Updated discovery, provisioning, agent instructions/skills, and complete operator/dev onboarding documentation.
- Staging acceptance evidence and rollback procedure.
- A generic application-adoption checklist covering route registration, Vite allowed host/HMR configuration, and end-to-end birdnet verification. Do not inspect or modify any existing application workspace to complete this plan.
