# Omnigent Central Caddy Integration

**Disposition:** completed
**Outcome:** Source and offline-tested support for loopback-only standalone
Omnigent or a verified private central-Caddy native-TCP backend. All findings
from the complete uncommitted review and remediation readbacks are resolved.
Deployment and live qualification remain separate operator milestones.

## Completed Implementation And Remediation

- `caddy-route topology --json` freshly verifies Caddy's running edge-only static
  IPv4 identity, separately derived default-bridge gateway/interface and Caddy
  edge-bridge interface, plus the exact `host.docker.internal` mapping. Sanitized
  versioned output excludes Admin API, environment and unrelated network data.
  Inspection uses three host Docker calls plus the bounded hosts-file read.
- Omnigent binds only `127.0.0.1` standalone or the discovered default-bridge
  gateway integrated. Firewall ingress and caller identity are checked against
  Caddy's edge interface, never the default bridge.
- Discovery, mode, FQDN, listener and migration failures are fail-closed. Existing
  and activated sockets must match the selected numeric endpoint; wildcard,
  additional, IPv6, foreign and mismatched listeners are refused. Post-start
  checks allow bounded startup delay without accepting a fallback listener.
- Fresh topology/firewall/route validation runs before provisioning and again
  immediately before every integrated start/restart. The integrated unit repeats
  it in read-only `ExecStartPre`; standalone loopback has no Caddy requirement.
- `OMNIGENT_CADDY_PREPARE=1` writes only the atomic 0600 non-secret route policy.
  It performs no tool/provider/unit/service/route/firewall mutation.
- Provider rendering uses the runner-pinned config and adjacent `.env`, preserves
  first-match duplicate keys, and retains paired optional admin-seed variables
  in the 0600 env file across no-provider/provider/unchanged rerenders.
- Private frontend and fixture Caddy route validators require the full
  `100.64.0.0/10` entry and permit additional LAN ingress CIDRs; native backend protection remains caller-only `/32` on the
  Caddy edge interface. Numeric IP route hostnames are rejected.
- Bubblewrap moved to root step `08-omnigent-deps`, gated by `omnigent`; disabling
  the capability does not uninstall existing packages. Tool change detection
  uses inventory/tree metadata plus a receipt hash instead of full-tree hashing.
- Superseded plans, provider/admin behavior, capability maps/step counts,
  activation guidance and the unsafe full-overlay backend example are reconciled.

Current contracts and operator commands: `AGENTS.md`, `README.md`,
`docs/codemap.md`, `docs/central-caddy.md`, `docs/private-dev-routing.md`,
`omnigent/linux-deployment.md`, `omnigent/provider-provisioning.md`, and
`init.d/62-firewall-rule/OPERATIONS.md`.

## Fresh Offline Evidence — 2026-12-24

Run as the ordinary user from the repository root:

- `bash user/init.d/45-omnigent/tests/test-provisioning.sh` — **PASS: 97 isolated
  scenarios**. Includes distinct bridge identities, exact listeners before/after
  activation, early/final protection failures, `ExecStartPre`, pinned config,
  duplicate dotenv keys, admin-only/provider/unchanged rerenders, numeric
  hostnames, migration/no-op behavior and capability gating. Real-interpreter
  renderer scenarios ran; none were skipped. Final receipt:
  `/home/luke/.tmpdir/omnigent-tests.jBLOnt/`.
- `bash tests/private-dev-routing.sh` — **PASS**: 81 firewall tests, 89
  Caddy/context tests and 25 private-dev/fixture tests, plus syntax/lint checks.
  Offline only; no adapter, packet path, service or lifecycle acceptance.
- ShellCheck for the changed Omnigent scripts, `init.d/lib/conf.sh` and
  `init.d/08-omnigent-deps/run.sh`; Bash `bash -n`; Python `ast.parse` for the
  changed Python entrypoints; and `git diff --check` — **PASS**.
- Rendered standalone and integrated fixtures pass real
  `systemd-analyze --user verify`; no service was started.
- Final independent security/logic readback: **NO_FINDINGS**. Documentation
  readback findings were corrected, including capability and step counts.
- Final diff review found no secrets or unintended privileged/live mutations;
  unrelated pre-existing worktree changes were preserved and are not claimed.

No Docker, live probes/provisioners, nftables, service operations, firewall
mutations, commits or pushes were executed by the agent.

## Commit Review Validation — 2026-12-24

The subsequent worktree review corrected absent-parent Caddy autodiscovery,
unchanged credential-file permissions, merged provider default conflicts,
inline key/gateway credentials, overlay-plus-LAN preflight acceptance and
operator command quoting. The installer suite passed 97 scenarios, seven new
native regressions passed, and the private preflight suites passed 27 tests.
ShellCheck and diff whitespace checks passed. This is offline evidence only.

## Operator Qualification Remains Separate

Before claiming deployed integration, an authorized operator supplies the real
FQDN, verifies recovery access and NetBird ACLs, registers root-owned protection
and the private route, and stages activation per `omnigent/linux-deployment.md`.
Required live evidence includes:

- Caddy reachability/reserved caller identity and direct-backend denial on all
  relevant interfaces/families, non-Caddy edge callers and alternate host IPs.
- HTTPS UI/assets, `/v1/info`, authenticated APIs, login/logout/cookies, browser
  streaming and worker WebSocket tunnels using explicit HTTPS login.
- Authorized/unauthorized overlay behavior, public-IP Host/SNI denial,
  forwarded-header spoofing with zero backend invocation; stop on NAT collapse.
  Review redirects/external URLs, proxy trust and query-token logging.
- Staged endpoint migration, Caddy/network recreation, protection loss and
  reconciliation using deny-before-stop ordering with retained tombstones.
- Intentional loss of previous non-loopback access in loopback mode, plus linger,
  logout and reboot behavior where always-on operation is required.

## Authority And Non-Goals

Agents may change repository source/docs and run non-privileged offline tests
only. No sudo, Docker escalation, shared inspection/mutation, deployment,
DNS/ACL changes, commits or pushes. No dedicated bridge, host networking,
relay/socket transport, containerized Omnigent, public mode, watcher or worker
enrollment. Runtime permissions govern; this record grants no authority.
