# Private Dev Routing Execution Record

## Current Status: 2026-12-14 Follow-up

**Clean redeployment source update:** Caddy now belongs to root-tier
`init.d/60-caddy`, host project `/opt/infra/compose.yaml` (`infra`), CLI
`/usr/local/bin/caddy-route`, discovery `/opt/infra/caddy/central.json`.
User-only context is `user/init.d/60-caddy-context`. Old paths and previously
recorded live results below remain historical evidence, not validation of this
redeployment. Current offline checks are in `tests/private-dev-routing.sh`;
operator restore/cutover is in [central-caddy.md](central-caddy.md#clean-redeployment).

Current source references and repeatable verification commands, from the bootstrap
checkout as an ordinary user:

```bash
bash tests/private-dev-routing.sh
```

The current adapter harness is
`init.d/60-caddy/tests/operator_caddy_adapter.py`. Only with separate operator
authorization for read-only Docker access, repeat its compile check using:

```bash
uv run --no-project --offline python init.d/60-caddy/tests/operator_caddy_adapter.py --container caddy
```

The source registry engine is `init.d/60-caddy/stack/bin/caddy_route.py`.
The old adapter command quoted in the dated evidence below is preserved as the
command actually recorded, not a current runnable path. No adapter, live health,
CrowdSec or private packet-path result is inferred for the redeployed stack.

This section supersedes the historical notes below. Current authority permits
source fixes and non-privileged offline checks, not deployment, privileged actions,
live route/firewall changes, commits or pushes.

### Operator Installation and Compatibility Follow-up

**Staging approval, 05:29 UTC:** the user approved disposable staging setup,
recovery access and public/SSH/NetBird baseline collection, then selected the
current host for baseline-only work. Recovery availability and baseline behavior
are not yet verified. Private backends remain stopped while inspection refuses;
no bypass, privileged agent action or renewed drift reconciliation is authorized.

Baseline collection at 05:29:44 UTC used only `date -u`, `ip -brief address show`,
`ss -ltn` and `systemctl is-active ssh netbird docker bootstrap-firewall-status.socket
bootstrap-firewall-rule.timer`. SSH, NetBird and Docker were active; the firewall
status socket and timer were inactive (the combined is-active command returned
nonzero for those inactive units). SSH listened on IPv4/IPv6; TCP80/443 listeners
were IPv4 only. The overlay had IPv4/IPv6 addresses and the reserved edge bridge
was UP. No listener appeared on the existing test policy's TCP18444 port.
Addresses and unrelated listeners are omitted from this record. These observations
do not prove public-route health, remote SSH/overlay access, IPv6 unreachability,
recovery-console access or effective firewall protection. No service was changed.

The continuation reran `bash tests/private-dev-routing.sh`: syntax/ShellCheck,
77 firewall, 50 Caddy/context and 22 Node tests passed (149 total). `git diff --check`
passed before this evidence update. Remote baseline needs operator-selected public
URLs and independent SSH/NetBird vantages; recovery requires an actual operator
console check. Do not enable reconciliation units merely to collect a baseline.

At 05:32 UTC the user confirmed there are no existing websites: existing public
website regression checks are NOT APPLICABLE, not a missing prerequisite. Do not
request arbitrary public URLs or self-SSH checks for this setup. Local SSH/NetBird
service observations above remain the collected access baseline.
The installed non-root command `/usr/bin/python3 -I /usr/local/sbin/firewall-rule
inspect fixture-caddy-backend --json` returned version 1, `status:unavailable`,
`authoritative:false`, with null policy/caller/journal fields. This does not certify
protection and cannot authorize native private fixture startup. The inactive
observer and previously recorded drift remain distinct activation obstacles.
No backend, route, service or firewall mutation was performed by the agent.

**Latest decision, 05:25 UTC:** the operator explicitly accepts recurring NetBird
wt0 ACCEPT insertions and relies on NetBird ACLs for overlay access. This issue is
not a blocker to further work under that accepted scope; stop further reconciliation
or enforcement-placement redesign for it unless separately requested. Backend
isolation is recorded as **operator-accepted, not independently test-verified**.
This supersedes earlier instructions below to treat recurrence as a blocker.

Observed history is unchanged: updated executor equality passed; manual reconcile
at 05:16 produced generation 2, drift false and authoritative protected check-live.
At 05:21 the check failed; subsequent list/inspection showed the same three
unmanaged accepts had returned, including wt0 INPUT acceptance before app denial.
Official NetBird upstream contains matching external-chain insertion behavior;
the installed version and precise recurrence trigger were not independently
established. There is no claim of continuous Caddy-only enforcement or measured
ACL isolation. Current source tolerates only the three exact observed NetBird
rules, ignoring traffic counters, and does not reapply the table merely because
they recur; every other foreign object still causes drift and refusal. The broad
wt0 INPUT bypass is operator-accepted under NetBird ACLs, not a passing isolation
test. Private Caddy gating and other remote/lifecycle acceptance remain separate.

This follow-up supersedes earlier statements that the host is unchanged; those
describe the bounded source pass, not subsequent manual operator work. The agent
has not run root commands, deployed an executor or mutated firewall/services.

- Operator confirmed step 62 installed and executor source equality/root:root 0755.
- Read-only explicitly requested Caddy network inspection confirmed a static
  `172.24.0.2` reservation matching the current address, one edge bridge attachment
  and current bridge `br-a93566851fef`, independently checked UP. The operator
  recreated the network; the old bridge identity is obsolete.
- Operator created root:root 0600 caller config and initialized the sealed empty
  registry. Validation/preview passed for native TCP 18444, app
  `fixture-caddy-backend`. Registration produced generation 1, converged owned
  objects, drift false and no pending journal. Subsequent `check-live` refused;
  convergence alone did not certify authoritative topology protection.
- Operator diagnostics identified opaque xt expressions from UFW/Docker/libvirt/
  CrowdSec. Distinct objects contain exactly `type`/`name`. Three opaque DNAT
  targets have preceding exact native TCP dport predicates 80, 443 and 8082.
  The existing classifier rejects all xt expressions, explaining this refusal.
- Source follow-up implements an explicit extension/family allowlist and per-target
  earlier-port exclusion without trusting table/chain names or opaque destination
  payloads. Unknown extensions, ambiguous predicates, unsupported mutation and
  interception remain refusals. Root `check-live` now explains topology errors;
  public root/socket inspection retains its redacted schema.

Compatibility validation: `bash tests/private-dev-routing.sh` passed 73 firewall,
50 Caddy/context and 22 Node tests (145 total), plus syntax/ShellCheck. Focused
`uv run --no-project --offline python3 -m unittest discover -s init.d/62-firewall-rule/tests -v`
also passed before final review corrections (71 tests then). New regressions cover
the exact observed serializer shapes, all listed extensions, opaque ports
80/443/8082, renamed tables/chains, malformed/unknown/family mismatches, conflicting
ports, target ordering, mutation/control flow, and ordinary inspection privacy.
Independent review found two medium defensive gaps (unknown native operations and
malformed predicates bypassed by UDP); both were fixed, regression-tested and
confirmed resolved by read-only correction readback with no additional finding in
those corrections. Native statements now have an explicit supported vocabulary;
unsupported native actions, including destination-changing assignments and
transparent interception, refuse.
These checks inject ruleset data; they do not claim the full actual host passes.

For the next manual root-operator verification, run the installer only:

```bash
/home/luke/bootstrap/init.sh 62-firewall-rule
cmp /home/luke/bootstrap/init.d/62-firewall-rule/firewall-rule /usr/local/sbin/firewall-rule
/usr/local/sbin/firewall-rule check-live fixture-caddy-backend
```

This updates the installed executor without initializing again, changing desired
state, applying rules or starting/enabling units. Successful check-live should
report protected, authoritative true, pending false and the reserved caller.
Any remaining unsupported operation must still refuse and now reports a topology
reason. Preserve policy and stop the backend on failure; do not weaken inspection.

Updated executor installation and actual `check-live` remain pending operator
execution. Existing policy stays installed and backend stays stopped. Do not
initialize again, delete journal/registry, remove foreign rules or deregister to
work around a refusal. This is still not remote isolation/lifecycle acceptance.

Subsequent operator check: updated executor equality passed, but owned-table
inspection reported drift. An unmanaged INPUT accept for all `wt0` traffic precedes
the app gate, and unmanaged FORWARD accepts were inserted into `bootstrap_apps`.
The writer is not established. External ip/ip6 filter tables retain equivalent
overlay allowances. These are not permission to accept drift: the early owned
INPUT accept bypasses app denial and backend activation remains refused.

Additional host evidence showed native NetBird assignments to packet/conntrack
marks and TCP maxseg size. Source now validates only those exact literal forms
with bounded values, and still refuses destination/protocol/port rewrites, dynamic
assignments and assignments inside a translation prefix. This is direct
destination-field classification, not proof that marks cannot affect routing.

After reinstalling the corrected executor, only a recovery-capable root operator
may run `firewall-rule reconcile` to replace the owned table and remove unmanaged
insertions, followed by `check-live fixture-caddy-backend` and `list`. Foreign
tables are not restored or flushed. Keep backend stopped. If unmanaged rules
reappear, stop repetition and investigate the writer; timer repair is not lifecycle
protection and cannot justify backend activation. No agent reconciliation occurred.
Assignment follow-up validation: `bash tests/private-dev-routing.sh` passed
77 firewall, 50 Caddy/context and 22 Node tests (149 total), plus syntax/lint.
Four new tests cover actual NetBird forms, bounds/schema/family mismatches,
destination/port/protocol rewrites and translation-prefix refusal. Independent
read-only review found no finding in this patch and explicitly retained the
separate owned-table drift/lifecycle blocker.

### Frozen Delivery Contract

Native TCP purposes `overlay_host_service` and `caddy_host_backend` are implemented
with both-family owned-table policy and permanent deny tombstones. Private Caddy
registration implements explicit ingress sources, including the entire overlay,
terminal source-IP denial, exact hostname
intent, sealed recovery state and read-only inspection. Generic private dev startup
is frontend-only; the disposable fixture has separately protected frontend/API.

Docker publication/direct-routing and managed socket bridges remain unsupported
and must refuse. Shared-edge transport does not prove caller isolation. These are
explicit deviations from full transport coverage in the original plan, not passed
acceptance items. Inspection is point-in-time, not a continuous-protection lease.

### Milestones

| Stage | Current evidence | Status |
|---|---|---|
| S1 | Three source audits and operator-supplied topology/version diagnostics | Source audit complete; no agent-run live test |
| S2 | `init.d/62-firewall-rule` executor/schema/examples/units/tests | Native TCP source implemented; 62 injected tests pass |
| S3 | Caddy Python registry, policies/templates and tests | Actual existing-container adapter check passes |
| S4 | Generic preflight and disposable Vite/API/WS fixture | 22 dev/fixture tests pass; dependency lock/install verified; live recipe pending |
| S5 | Provisioning, context generator, docs/skills/discovery | Generated-context equivalence passes within 50 Caddy/context tests |
| S6 | Independent integrated static review and bounded corrections | Final correction readback complete; no remaining code finding within corrections |
| S7 | Workflow matrix and firewall operations guide | Not run; operator approval/recovery/remote vantage points required |

### Reconciled Findings

Independent static review found prior firewall journal integrity, root/socket
inspection consistency, Caddy recovery integrity, missing-manifest fallback and
read-only pending-transaction inspection repaired in source. Their regression
coverage now passes offline. Checksums address accidental corruption, not a root
actor deliberately resealing data.

The remaining medium finding was generic preflight accepting incomplete/stale
inspection contracts. Follow-up now requires exact false pending flags, version 1,
bounded timestamps, one matching route and freshness after Caddy inspection.
Regression tests pass. Vite readiness SC2015 was fixed with an explicit conditional.
Independent readback confirmed the medium finding resolved, with no remaining code
finding in these corrections. Its low documentation finding (completed checks still
listed as pending) was corrected in the workflow and this record.

### Exact Offline Result

`bash tests/private-dev-routing.sh`, ordinary user in bootstrap, completed on
2026-12-14. First invocation stopped at ShellCheck SC2015 before unit tests; after
correction the second invocation passed:

- Bash syntax/ShellCheck: entrypoint's five listed scripts pass.
- Firewall unittest suite: 62 pass.
- Caddy/context unittest suite: 50 pass, including generated-context equivalence.
- Node dev/preflight/fixture suite: 22 pass, zero failed or skipped.
- Printed versions: Node v24.5.0, uv 0.13.1, ShellCheck 0.10.0.
- Non-fatal uv warning: `--no-sync` has no effect with `--no-project`.

Current-session offline execution is permitted; the old denial is not a current
blocker. Injected tests do not prove actual Caddy/nft behavior or live packet paths.

### Bounded Finish Criteria

Operator evidence at 03:09 UTC on 2026-12-14: the local-host isolated namespace
harness passed actual nft parser/object replacement, including deny tombstones.
The operator then deleted `bootstrap-fw-parser` successfully. nft readback reported
version 1.1.3. Initial readback had removed redundant explicit TCP protocol matching;
the generator now relies on the TCP payload match, with strict drift comparison
unchanged. All 134 offline tests passed again after this correction. This closes
the isolated parser/object check only, not live packet paths or lifecycle behavior.

Do not add transport support in this finishing pass. Actual Caddy adapter checking
is now complete as recorded below. Independent readback
of the final generic preflight correction is complete. Actual nft parser testing
passed in the operator-owned disposable namespace. Missing prerequisites remain
pending; do not replace them with mock evidence or repeat open-ended implementation.

The bounded native-TCP source acceptance is consolidated below. This is not full
original-plan transport acceptance or operator-validated deployment. Host services
are unchanged; do not activate private backends on offline evidence alone.

### Dependency and Adapter Follow-up

The user approved native-TCP-only delivery scope, official npm registry access and
dependency installation, plus the local-host operator namespace test. Deferred
publication/direct-routing/socket transports are no longer an undecided delivery
scope blocker, but remain unsupported and cannot be activated.

Generated fixture `package-lock.json` using npm 11.5.1 and official registry access.
A clean install in `$HOME/.tmpdir/bootstrap-fixture-install-skhnGgIu` used
`npm ci --ignore-scripts --no-audit --no-fund` with an explicit scratch cache.
It installed 43 packages; `npm ls --depth=0` confirmed Vite 8.4.2 and ws 8.23.2.
Both module imports passed without starting any server. Lifecycle scripts were
disabled; this verifies installation/imports, not the live fixture recipe.

No Caddy executable is on PATH. User-authorized filename/directory inspection of
`$HOME/infra` found Caddy stack assets and `bin/caddy-route`, but no standalone
custom Caddy binary. No secrets/config contents or Docker access were inspected.
Actual adapter remains pending a standalone Caddy 2.11.4 with acmedns/CrowdSec
modules. No download/build or stock-binary substitution was authorized or attempted.

The standalone-only limitation above was subsequently removed with explicit user
authorization to use the existing container without sudo. The adapter harness now
supports `--container caddy` and runs only version/list-modules/adapt, with sanitized
container environment and generated stdin config. It does not load live config,
query the Admin API, restart services, copy container files or create containers.
Historical command (pre-redeployment source path):
`uv run --no-project --offline python user/init.d/60-caddy/tests/operator_caddy_adapter.py --container caddy`
passed one actual-adapter test on 2026-12-14. Existing binary: Caddy 2.11.4 with
`dns.providers.acmedns` and `crowdsec`/`http.handlers.crowdsec`. Production compile
covered public/private/wildcard TLS merge and terminal-deny recovery validation.
The actual-adapter prerequisite is closed; remote/lifecycle acceptance remains open.

### Trust-Model Guidance Correction: 2026-12-22

The current trust decision is that Caddy private ingress always allows the entire
overlay, including `100.64.0.0/10`; NetBird ACLs own peer authorization. Narrower
overlay client CIDRs and per-peer Caddy allowlists are not required. On an open
LAN, source-CIDR restrictions are optional. Terminal denial still applies to
non-overlay and otherwise unauthorized connection sources, and forwarded headers
remain untrusted. Full-overlay Caddy ingress does not broaden native backend
caller policy, which remains restricted to the separately verified Caddy caller.

The workflow, original security contract, source skills, discovery generation,
private-policy example and acceptance wording now reflect that decision. The
native `overlay_host_service` executable schema still rejects whole-overlay CIDRs
in `init.d/62-firewall-rule/firewall-rule`, and
`test_empty_broad_overlay_and_overlapping` explicitly asserts that old behavior.
A future authorized runtime-policy change must revise both, the JSON schema and
native-policy examples/operations text as applicable, then rerun focused and
integrated offline tests. This correction pass deliberately changes no runtime
enforcement. Its offline `bash tests/private-dev-routing.sh` run passed 81
firewall, 79 Caddy/context and 24 dev/fixture tests (184 total), plus
syntax/ShellCheck; these are mock/configuration results, not actual adapter or
network qualification. Live route/firewall qualification remains separately
pending.

## Current Requirement Coverage

This matrix supersedes the historical matrix below. PASS means only the stated
source/offline or parser/adapter check passed, never an inferred network result.
PENDING means applicable evidence has not been collected. NOT APPLICABLE means
excluded from the approved native-TCP delivery, with mandatory refusal retained.
The current executor is `azure/gpt-6.1-sol`; reasoning variant is inherited and
not exposed. No model switch, deployment, privilege escalation, commit or push.

### Evidence Index

| ID | Exact check / boundary | Observed result |
|---|---|---|
| E1 | `bash tests/private-dev-routing.sh`, ordinary bootstrap shell, 2026-12-14 consolidation | PASS: five scripts syntax/lint, 62 firewall tests, 50 Caddy/context tests, 22 Node tests; zero failed/skipped |
| E2 | Operator `/usr/bin/python3 tests/operator_nft_parser.py --namespace bootstrap-fw-parser`, after manual namespace creation | Previously recorded PASS: actual nft 1.1.3 objects, replacement and tombstones; operator confirmed namespace deletion; not re-run in consolidation |
| E3 | Historical command: `uv run --no-project --offline python user/init.d/60-caddy/tests/operator_caddy_adapter.py --container caddy`; current harness path is listed above | Previously recorded PASS: one actual Caddy 2.11.4 custom-adapter production compile; not re-run in consolidation or after clean redeployment |
| E4 | Clean scratch `npm ci --ignore-scripts --no-audit --no-fund`, `npm ls --depth=0`, Vite/ws imports | Previously recorded PASS: 43 packages, Vite 8.4.2/ws 8.23.2; lockfile shipped; no server started |
| E5 | Independent source reviews and final correction readback recorded above | PASS within reviewed source/corrections; not a fresh full security audit or live check |
| E6 | Staging/remote/browser/systemd/lifecycle probes | PENDING: no execution evidence, installed consistency, recovery approval or required remote vantage results |

A separate read-only coverage audit during consolidation mapped plan lines
124-133 and 213-225 to current tests/artifacts. It found no new code blocker
within that audit and confirmed that remote/lifecycle criteria remain pending.
It did not execute tests or constitute a fresh full security review.
Follow-up read-only documentation review found three low issues: ambiguous public
registration wording, a fragile operator-guide line range and abbreviated teardown
without explicit both-family direct-access verification. All three were corrected.
E1 passed again after those corrections; `git diff --check` also passed for tracked
changes. The review found no material gate/scope contradiction or unsafe removal
of the last protection; it did not independently run live checks.

The consolidation's first E1 attempt through the tracked-process runner stopped
before testing with `Missing existing dependency: node`. Ordinary-shell
`command -v bash uv node shellcheck` resolved all dependencies, including installed
Node under the user nvm tree; the ordinary-shell E1 invocation then passed.
No dependency was installed or permission denial bypassed. Versions were Node
v24.5.0, uv 0.13.1 and ShellCheck 0.10.0. The uv `--no-sync`/`--no-project`
warning was non-fatal. E1 uses injected firewall/storage/API boundaries; E2/E3
are real parser/adapter checks, not actual ingress or continuity evidence.

### Security Requirements

| Plan requirement | Source artifact and observed check | Current classification |
|---|---|---|
| 1 Preserve shared public ingress | Dedicated owned table in `init.d/62-firewall-rule/firewall-rule`; public/provision compensation in `init.d/60-caddy/stack/bin/caddy_route.py`; E1/E3 | PASS source/configuration; PENDING public/SSH/NetBird baseline comparison |
| 2 Deny every unauthorized private path/upgrade before upstream | Constrained private template/semantic gate in Caddy engine; E1 `test_generated_all_paths_gate`, `test_semantic_gate_rejects_ungated_proxy`; E3 | PASS generated gate; PENDING remote path/upgrade counters |
| 3 Connection-source authorization, not forwarded headers | Generated `remote_ip` gate and workflow; E1 generated/semantic gate tests; E3 | PASS source/adapter; PENDING header-spoofing ingress probes |
| 4 Explicit overlay-wide or selected source policy | Caddy private policy accepts the entire overlay, including `100.64.0.0/10`; E1 `test_broad_overlay_sources_preserve_gate`, `test_strict_schema` | PASS Caddy schema/gate only: full-overlay allowance is supported and NetBird owns peer ACLs; open-LAN source restrictions are optional; PENDING deployed source/ACL correctness. Native `overlay_host_service` still rejects whole-overlay CIDRs, so its schema and `test_empty_broad_overlay_and_overlapping` need a separately authorized policy update |
| 5 Distinct Caddy-observed peer identity | Workflow onboarding step 4; root-reserved backend caller tests in E1 are a different identity boundary | PENDING actual authorized/unauthorized ingress IP evidence; stop on NAT collapse |
| 6 DNS is naming, not authorization | Workflow split DNS/ACL separation and terminal Caddy gate; E1/E3 | PASS source contract; PENDING public-IP Host/SNI and split-DNS probes |
| 7 No direct unauthorized backend access | Native INPUT policy, strict fixture/generic preflight, E1/E2 | PASS native source/parser; PENDING native remote isolation; NOT APPLICABLE published/socket transports, which refuse |
| 8 Both families and access preservation | Single inet transaction, exact hook/body inspection, E1/E2 | PASS generated both-family objects; PENDING actual IPv4/IPv6 paths and public/SSH/overlay preservation |
| 9 Local caller trust boundary | Fixed reserved Caddy address/interface validation, loopback exception, shared-edge warning; E1 identity/loopback tests | PASS source checks; PENDING installed reservation and non-Caddy caller isolation; host users remain trusted |
| 10 Established-session revocation | No inbound backend conntrack exemption; route deny retains intent; workflow residual WebSocket lifetime | PASS documented bounded behavior; PENDING measured sessions and operator-approved termination if immediate revocation required |

### Deliverables and Acceptance Criteria

| Plan item | Artifact / exact evidence | Current classification |
|---|---|---|
| Firewall CLI, schema, examples, persistence | `init.d/62-firewall-rule/`, E1 62 tests and E2 | PASS native source/parser; PENDING installed units and continuous enforcement |
| Enforced private Caddy registration/public compatibility | `caddy_route.py`, `private-policy.example.json`, `private.caddy.tmpl`, E1 47 route/provision tests and E3 | PASS source/adapter; PENDING actual traffic and restart/autosave behavior |
| Discovery/provisioning/agent context/docs | `context.py`, source skills, AGENTS/README/codemap/workflow; E1 three context tests | PASS offline reproducible generation; PENDING installed-context consistency |
| Disposable fixture/adoption recipe | `user/init.d/30-scripts/tests/private-dev-fixture/`, generic frontend-only preflight, E1 22 Node tests and E4 | PASS source/dependencies; PENDING browser/HMR and live fixture |
| Staging evidence and rollback | Workflow matrix/teardown and firewall `OPERATIONS.md` | PASS documented ordering; PENDING demonstrated staging and recovery |
| 213 Malformed/conflicting/unbounded-non-overlay/unsupported inputs unchanged | E1 firewall PolicyTests/TransactionTests and Caddy SchemaTests | PASS injected validation; explicit full-overlay Caddy ingress remains valid; publication/socket refuse |
| 214 Idempotency, failure, concurrency, unrelated-state retention | E1 `test_repeat_idempotent`, atomic apply/crash/tombstone tests; Caddy lock/compensation tests | PASS injected state and Caddy thread-lock checks; PENDING real firewall multiprocess lock/power-loss behavior |
| 215 Boot/replacement/reconnect, unavailable dependencies/interfaces | E1 missing interface, hook loss, stale/unavailable inspection and recovery tests; units/guide | PASS refusal/recovery source; PENDING real lifecycle continuity |
| 216 Public/SSH/NetBird preservation | No host mutation; dedicated-table contract and E1 public/provision tests | PENDING live baseline and lifecycle comparison |
| 217 Authorized HTTPS/API/HMR with valid TLS | Fixture host/HMR config and E1/E4 | PASS config/dependency checks; PENDING remote HTTPS/API and browser HMR |
| 218 Unauthorized/non-overlay/public-IP, spoofing, all paths/upgrades | E1 semantic gate and independent-counter/probe validation; E3 | PASS gate/probe source; PENDING remote zero-upstream-delta evidence |
| 219 Direct backend only intended callers | E1 native policy/static caller tests; E2 objects | PENDING native packet-path isolation; NOT APPLICABLE Docker-published forwarding, explicitly refused |
| 220 IPv6 cannot bypass | E1/E2 both-family objects | PENDING actual remote IPv6 or demonstrated unreachability, never silently skipped |
| 221 Observed Caddy ingress source identity | Workflow requires distinct redacted connection IPs | PENDING; backend reservation tests do not satisfy ingress identity |
| 222 Desired/effective drift/intent and valid examples | E1 firewall inspection, Caddy unchanged-hash drift, schema/example/context tests; E3 | PASS source/adapter; PENDING installed observer/Admin API consistency |
| 223 Failure injection, sessions and interrupted teardown | E1 corruption/journals/commit/compensation/hook tests; permanent tombstones | PASS injected supported transactions; PENDING real interruption/session measurements; NOT APPLICABLE second-family partial restore (single inet transaction) |
| 224 Host/listener/fallback/headers/upgrades/transport regression | E1 Caddy conflict/strict-SNI/gate tests and E3; fixture probe excludes browser HMR/SNI mismatch/HTTP3 | PASS supported source/configuration checks; PENDING actual Host/SNI, header, upgrade and family traffic; excluded Docker/socket transport coverage is NOT APPLICABLE |
| 225 No exposure window across startup/network/manager events | Pre-start checks, units and lifecycle refusal contract | PENDING real continuity; point-in-time inspection/timer repair is not a lease |

### Gate Decision and Residual Risks

**Bounded source-ready: PASS for the approved native-TCP source delivery**, based
on E1, recorded E2-E5 and this explicit coverage consolidation. This is a source
readiness report, not proof of every original-plan criterion. Full original
transport coverage is not delivered. **Operator-validated deployment: PENDING**,
because E6 and every applicable live gate above remain unexecuted.

Remaining limitations include point-in-time inspection/startup races, uncontrolled
table/hook deletion, systemd/boot behavior, real lock/power-loss durability,
opaque host DNAT compatibility objects that may force refusal, IPv4-only static
Caddy caller reservation, shared-edge caller trust, and residual upgraded client
WebSockets. Permanent tombstones intentionally prevent unproved port retirement.
Do not weaken validation, substitute unbounded non-overlay sources for the explicit full-overlay allowance, or activate unsupported topologies to
make staging pass. A lifecycle that cannot demonstrate continuity requires backend
quarantine/refusal, not a claim of eventual-repair safety.

### Operator Handoff and Rollback

1. Obtain explicit disposable-host/staging approval and recovery console. Capture
   public/SSH/NetBird and both-family baselines before any mutation; choose exact
   staging hostnames, ports, explicit full-overlay ingress sources and stopped backend processes.
2. Review root installation/initialization/status-unit commands in the
   [Proposed Operator Commands](../init.d/62-firewall-rule/OPERATIONS.md#proposed-operator-commands-not-executed)
   section. Run them only as the operator,
   from the reviewed bootstrap checkout. Do not use `--from 62` as an inert test.
3. Reserve and verify the exact Caddy bridge caller identity, compare installed
   CLI/context/discovery with source, and prove distinct Caddy-observed ingress
   identities before route registration. Stop on collapsed identity or opaque
   unsupported host rulesets. Agents do not perform Docker network inspection.
4. Follow the workflow's [Source Contracts](private-dev-routing.md#source-contracts)
   and [Disposable Vite Recipe](private-dev-routing.md#disposable-vite-recipe), plus the fixture's env/probe
   examples: protect both native ports, register both gated routes before startup,
   require fresh authoritative inspection, then run authorized/unauthorized/
   non-overlay probes with independent frontend/API counters in both families.
5. Run the workflow's staging matrix, including separate browser HMR, Host/SNI,
   spoofed headers and HTTP protocol tests not supplied by the fixture probe.
   Exercise boot/restart/reload/reconnect/hook-loss only within the approved
   recovery window; stop/quarantine where continuous protection is unsupported.
6. Demonstrate recovery with exact backend-specific stop/restore commands recorded
   before startup. These depend on the chosen staging process/unit; no generic
   service restart or fabricated backup path is an authorized substitute.

For an approved staging teardown, the deploy operator runs
`caddy-route deny fixture-web` and `caddy-route deny fixture-api`, verifies denial
and zero counter deltas, then stops both fixture processes using the recorded
process/unit commands. The root operator retains existing protection and runs
`/usr/bin/python3 -I /usr/local/sbin/firewall-rule deregister fixture-web` and
the equivalent `fixture-api` command only for those actual registered policy IDs;
both become permanent deny tombstones. Prove direct access is gone in both
families before ACL/DNS cleanup. For recovery, keep routes gated, stop backends,
preserve suspect state, restore only a reviewed owned registry backup, then run
`/usr/bin/python3 -I /usr/local/sbin/firewall-rule reconcile` and per-app
`check-live` before considering restart. Never flush tables, erase the last
protection, restore a historical whole-host ruleset or restore a public upstream.

**Safest current state:** leave the host unchanged and private backends stopped.
No live changes in this execution require rollback. Operator setup, remote
acceptance and demonstrated recovery are pending, not implicitly authorized.

## Historical Execution Notes

The following earlier pending/absent claims and execution permission observations
are historical and superseded by the current status above.

## Kickoff

- Date: 2026-12-14.
- Authority: explicit user request to execute `07-bootstrap-private-dev-routing.md`; bootstrap source edits and non-privileged offline checks only.
- Model/provider: `azure/gpt-6.1-sol`. Reasoning variant: inherited, not exposed by the harness; unchanged.
- Available tools: filesystem read/search/patch, Bash, internal Task subagents, shared board, goal/task tracking, web fetch and browser tools. No assumption of privileged execution or remote staging authorization.
- Loaded instructions: bootstrap `AGENTS.md`; global config hygiene, session economy, temporary-file and image-build rules; runtime system/developer instructions; `init-d` and `central-caddy` skills. Source plan takes precedence over historical skill advice where they differ.
- Existing untracked files were observed with `git status --short` and are preserved. The supplied plan is itself untracked and is not modified.
- No host deployment, Docker access, service changes, live route/firewall mutation, DNS/ACL changes, commits or pushes authorized or performed.

## Milestones

### S1: Source Audits Complete

Three independent read-only internal tasks covered firewall/privilege topology, Caddy registry/security, and dev/context ownership. Findings were combined through the shared board. No host state was inspected.

Source findings:

- `user/init.d/60-caddy/stack/bin/caddy-route:175-213`: failed replacement/removal loses prior desired state. Shared container temporary paths and missing locks permit races; hash equality does not prove effective configuration convergence.
- `init.d/50-docker/run.sh:147-159,242`: source enables both iptables families but preserves unknown daemon settings and starts Docker before any proposed app protection. Actual backend is unknown.
- `init.d/52-ufw/run.sh:89-100`: INPUT defaults do not establish Docker forwarding protection or lifecycle continuity.
- `user/init.d/30-scripts/scripts/dev:62-87` and `dev.d/50-vite.sh:23-73`: broad legacy binding, no strict frontend port or app-side private hostname/HMR contract. No supported socket bridge exists.

Topology/interface decision: do not invent a compatible live firewall topology. Published-backend and native non-loopback private startup remain unsupported until operator evidence establishes both families, hook continuity, original-DNAT matching and Caddy-only identity. Safe source validation/documentation work may proceed; no executor may treat a policy or operator assertion alone as effective protection. Shared 80/443 remain Caddy-owned. NetBird ACL/DNS management is manual and outside agent authority.

Check limitation: the firewall auditor attempted a read-only syntax/lint command and received a global Bash denial before execution. No check result exists. Do not retry this denied action using another tool. Execution-based offline acceptance remains pending permitted operator execution.

### Acceptance Gates

- Source-ready: pending source implementation, offline integration checks, independent review and reproducible context generation.
- Operator-validated deployment: pending separate operator approval, recovery access, installed-state inspection and authorized/unauthorized/non-overlay remote and lifecycle checks.

### Partial Safe Source Work

- Dev startup now rejects explicit private opt-in before startup hooks, step dispatch and port cleanup. Legacy behavior remains unchanged. Adjacent Node test source covers the refusal; it has not been executed.
- Caddy CLI mutation repairs are written: shared CLI lock, no shared container
  scratch paths, regular-file input snapshots, prior-byte restoration on failed
  replacement/removal, always-load reconcile and explicit unavailable inspection.
  These do not constitute constrained private registration or durable crash recovery.
- Authoritative docs, README, codemap and source-owned Caddy skill now describe pending private support and remove the unsafe universal DOCKER-USER recipe. Installed context has not been changed.
- No firewall implementation is deployed or claimed. S2's enforcement work is stopped at the unsupported topology/continuity boundary; later source work must not pretend this decision supplies protection.

## Requirement Coverage

Status is observed, not inferred. Static review is not an adapter/network check.

| Security requirement | Artifact / observed result | Gate |
|---|---|---|
| 1: Preserve public ingress | No live mutation; workflow forbids global shared-port restriction | Live baseline pending |
| 2: Gate all private paths/upgrades | Workflow requires constrained terminal denial; implementation absent | Pending |
| 3: Connection source, not headers | AGENTS, source skill and workflow explicitly require `remote_ip` | Enforcement pending |
| 4: Explicit overlay-wide or selected source policy | Docs support whole-overlay Caddy ingress with NetBird-owned peer ACLs; native host schema retains a conflicting whole-overlay restriction | Caddy schema/enforcement pending; native schema correction requires separate authorization |
| 5: Observed source identity | Operator matrix requires distinct Caddy-observed peer addresses | Remote evidence pending |
| 6: DNS is not authorization | Workflow separates split DNS/ACLs from Caddy gate | Remote public-IP test pending |
| 7: No direct backend exposure | Dev private opt-in refusal source reviewed; no backend started | Runtime and transport pending |
| 8: Both families, preserve access | Workflow covers INPUT/FORWARD/IPv6 and unchanged public/SSH/NetBird | Packet/lifecycle evidence pending |
| 9: Local caller boundary | Workflow states shared-edge trust and rejects bridge-wide identity | Isolation implementation pending |
| 10: Established-session revocation | Workflow documents residual sockets and operator-only termination | Measurement pending |

| Deliverable | Observed artifact / check | Result |
|---|---|---|
| Root firewall CLI/schema/persistence/tests | S1 static audit only; unsupported continuity/topology | Pending, not implemented |
| Enforced private Caddy template/registry | Safety repairs only; no private registration contract | Pending |
| Discovery/provisioning/context/docs | Source docs/context updated; no live/generated installation | Partial, generated equivalence pending |
| Disposable fixture and Vite recipe | Required app-side settings documented; no verified fixture | Pending |
| Staging evidence/rollback | Operator checklist and safe teardown in workflow; host unchanged | Pending |
| Generic adoption checklist | `docs/private-dev-routing.md` required onboarding sequence | Static source artifact only |
| Independent security/test review | Stable dev/docs reviewed; Caddy review requested | Partial, integration pending |
| Offline integration entrypoint | No complete integrated implementation to test | Pending |

## Checks and Approvals

- `git status --short`: observed existing unrelated untracked files at kickoff; no staging or commit occurred.
- Read-only source audits: three completed with file/line evidence; no adapter or live packet checks.
- Syntax/lint attempt: denied before execution in S1; no pass/fail result and no alternate-tool retry.
- `node --test user/init.d/30-scripts/tests/dev-private-mode.test.cjs`: NOT RUN; executes Bash internally and must not bypass the denied action.
- `uv run --no-project python user/init.d/60-caddy/tests/test_caddy_route.py`: NOT RUN; stub suite executes Bash internally. Dependency availability and this invocation remain unverified.
- Actual Caddy adapter version: source Dockerfile declares Caddy 2.11.4; installed binary/version and adapter acceptance are unverified. No Docker call made.
- Approval received: bootstrap source work only. Operator deployment, recovery context, NetBird/DNS, staging checks and remote vantage points remain unapproved/unavailable.

Independent dev/docs review identified stale gateway authorization advice,
incomplete template rendering, an unqualified rollback claim and missing inherited/
legacy-mode test cases. The source advice was removed/qualified and test source
extended. Static coordinator readback checked the changed runner and test source;
execution and integrated review remain pending. Project `.env` is still trusted
executable configuration before the guard; this is not a malicious-user sandbox.

Caddy independent review found cross-filesystem installation/restoration and mode
loss. Coordinator changed replacement/restoration staging to destination-local
`.stage` files, made new installed mode explicitly 0644, preserved old modes and
added mode assertions to test source. The capture comment now states the captured-
bytes guarantee, not coherent capture during concurrent in-place writes. A second
static review confirmed those findings resolved, then identified inactive stages
accumulating in `routes.d`. Coordinator added diagnostic-only archival to managed
scratch after local rename/failed staging. This final adjustment is source-reviewed
by the coordinator only, not independently re-reviewed or executed.

Caddy limitations still include unverified Python/flock dependencies, provisioner
not participating in the CLI lock, missing hostname/private-intent enforcement,
no durable crash journal/fsync, interrupted/failed-archive staging artifacts, incomplete metadata
preservation and uncertain effective state after failed compensation. Do not roll
these untested repairs onto the host or describe them as the complete S3 contract.

Inactive staging normally moves to the unique user scratch directory for tmpfiles
expiry. A crash or archival failure can leave hidden `.stage` files in `routes.d`;
they are excluded from adaptation. Operator retention cleanup must inspect these
under the shared lock after proving no active operation owns them. No automatic
crash cleanup is claimed, and no agent deletion command is authorized.

## Recovery and Safest State

No live changes require rollback. Leave existing host services/routes/firewall
unchanged and do not start a private backend. Before any future approved staging
change, the operator must capture a gated recovery generation and service-specific
stop/unpublish commands using a recovery console. Teardown order is terminal deny,
backend stop/unpublish, both-family direct-access proof, then protection retirement.
Do not run ordinary deregistration as an unverified private teardown, restore an
older public upstream, flush tables or restore a whole historical host ruleset.

## Current Safe State

Existing host state is unchanged. No private backend should be started or published on the strength of this record. Certificates, DNS and offline configuration validation do not establish private access enforcement.

## Prior Execution Outcome

Goal blocked, not complete. S1 and safe partial source repairs/documentation are
finished. The plan's unsupported-topology stop condition prevents claiming or
activating backend protection; the denied execution boundary prevents completing
offline validation. Neither blocker is a time-based wait. Full S2-S6 and all S7
acceptance remain pending. Both source-ready and operator-validated deployment are
not achieved. No privilege escalation, live mutation, commit or push occurred.

## Source Execution Resumed

The user explicitly requested continuation of source-side work at 02:24 UTC on
2026-12-14. Earlier unsupported-topology conclusions are historical, not a reason
to stop all source implementation after the following operator evidence arrived.
The Bash execution denial remains a verification boundary; no bypass is authorized.

### Supplied Operator Evidence

- Docker Engine 29.9.2; effective Docker chains use iptables-nft compatibility,
  not Docker's native nftables backend. Both families have DOCKER-USER before
  DOCKER-FORWARD/established-connection accepts; DOCKER-USER was empty.
- INPUT runs CrowdSec, then a broad NetBird-interface acceptance, before UFW.
  Native NetBird nftables ACL chains also exist for both families. A UFW-only app
  rule is therefore not an adequate app-scoped host gate.
- Caddy and another service share the external IPv4 edge bridge. The current
  Caddy address is diagnostic, not durable caller identity; whole-bridge access
  is not Caddy-only access. Edge IPv6 was disabled, while host, overlay and
  default Docker bridge IPv6 and host forwarding were enabled.
- Published Caddy TCP ingress was configured for both families, but the supplied
  effective rules/listeners showed IPv4 publication only. UDP 443 was not
  host-published. This is not proof of permanent IPv6/HTTP3 unreachability.
- Running Caddy version was 2.11.4, matching source. Bridge netfilter settings
  were 1 for both iptables and ip6tables. Userland proxy was configured false.
- Diagnostics were supplied by the operator, not executed by agents. They do not
  prove Caddy-observed peer identity, backend isolation or lifecycle continuity.

### Revised Source Design

Use one dedicated `inet` nftables app table, atomically replaced for both families
ahead of the existing filter hooks, while preserving Docker/UFW/CrowdSec/NetBird
owned tables. This is integration with the observed nft kernel backend, not a
replacement firewall manager. Allowed packets continue through other owners;
unauthorized app traffic receives terminal denial. Native INPUT and published
FORWARD paths have separate schemas. Unsupported publication/direct-routing
topologies must reject before activation.

Caddy private intent is a strict declarative policy rendered into a fixed gate,
not regex approval of arbitrary snippets. Transactions share the provisioning
lock and retain durable recovery state. Dev startup must not rely on cached
effective-state claims; absent live protection/transport support remains a refusal.
Ordinary dev startup must never mutate routes or firewall policy.

Three source owners cover firewall, Caddy and disposable-fixture preparation.
Coordinator owns provisioning/discovery/shared docs and runtime integration after
interfaces stabilize. Exact checks remain NOT RUN until permitted execution.
