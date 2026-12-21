# NetBird Dual-Stack Edge Execution Plan

Disposition: **historical**. Superseded by the operator's 2026-12-01 decision:
future bootstrap edge networks are dual-stack from creation; no migration or
rollback is supported. This file retains dated context and reported receipts,
not an executable queue or independently verified live acceptance.
Written 2026-12-01. Workspace: `/home/stack/bootstrap`.

## Objective

Migrate the existing shared Docker `edge` bridge to its already-defined dual-stack
configuration. Let the owning Compose stacks publish their intended IPv4/IPv6
ports. Verify CrowdSec and fail2ban protection on the actual traffic paths in both
families, changing their configuration only where evidence identifies a gap.
Preserve containers, volumes, secrets, aliases, configured endpoint requests,
prior running/stopped state, IPv4 service, private-site authorization and LAPI access.

This is the current execution queue for this workstream. It supersedes the
firewall-first direction in `NETBIRD_IPV6_HANDOFF.md`; that file retains dated
evidence and app contracts, not current execution instructions. Reuse this plan
and update its state in place rather than creating another queue.

## Authority And Boundaries

- The user confirmed direct connection outside birdnet on 2026-12-01. This
  satisfies the readiness assertion. **Do not validate SSH connectivity, client routing,
  or `SSH_CONNECTION`, and do not ask them to repeat that validation.**
- This document authorizes no live operation by itself. A new execution request
  admits source preparation/read-only preflight; obtain explicit operator approval
  before shared-ingress downtime, network replacement/recovery or relay activation.
- On 2026-12-01 at 08:20:53Z, the operator explicitly authorized bypassing
  disposable-host testing and applying live dual-stack. Current `AGENTS.md:226-230`
  explicitly permits an operator-authorized bypass; the waiver is admitted.
  It covers disposable-host root-policy, migration/failure/recovery and relay
  opt-in/reversion qualification, not live acceptance or the safe-ingress prerequisite.
  No waived test is recorded as passed, and no live fault injection is authorized.
  Root-operator execution boundaries remain unchanged.
- On 2026-12-01 at 16:19:34Z the operator adopted the researched recommendation:
  retain UFW and use one DOCKER-USER action per HTTP jail, restricted to TCP on
  the jail's configured port (bootstrap default 443, matching current Caddy's
  post-DNAT HTTPS port). No additional Fail2ban FORWARD-wide or UDP/STUN action.
  This intentionally scopes Fail2ban to direct Docker HTTPS ingress, not traffic
  accepted earlier on `wt0` or a proxy-reported client address differing from the
  packet source. CrowdSec's already-applied three-hook source-ban policy is unchanged.
- On 2026-12-01 at 18:11:48Z the operator explicitly revised sequencing: skip
  the pending pre-migration CrowdSec hydration test, configure dual-stack now,
  and configure/confirm CrowdSec IPv6 functionality afterwards. The confirmed
  CrowdSec ordering, scoped Fail2ban activation and approved public exposure are
  retained as admission evidence. No additional ban-inventory test is imposed
  before the network command. Outstanding ban restoration, hydration and actual
  enforcement remain unverified follow-up/acceptance, not passed or abandoned.
  This changes the timing of live security qualification, not firewall ownership,
  privilege boundaries, network recovery or the separate relay activation gate.
- After the 18:32:57Z network-checkpoint receipt, the operator selected
  **Approve relay activation**: preserve a private baseline and the exact relay
  secret, enable native IPv6 UDP 3478 on the existing `::` binding, render with
  step 20 and reconcile only relay with `50 --relay-only`. Separate recovery
  restores prior relay inputs and reconciles only relay on accepted dual-stack
  `edge`. Management, Caddy, volumes and shared networking remain unchanged;
  deferred enforcement/STUN/peer acceptance is not waived.
- Chat agents must never escalate privileges. Root-tier inspection/application is
  performed by the operator using supplied commands. Live migration and app
  lifecycle commands below are also operator-run, not automatic agent actions.
- Read `AGENTS.md` in bootstrap and, before app exploration, `~/netbird-docker/AGENTS.md`
  and its current `codemap.md`. The user now permits bounded app-workspace inspection;
  the old handoff's blanket no-app-read boundary is superseded by that permission.
- Do not print secret values, raw environment arrays, effective Compose config,
  credentials or keys. Use selected non-secret config/network/ownership fields.
- No commits, pushes, blanket Git rollback, full init pipelines, `--from`,
  stack-wide restart, container/volume removal, secret rotation or datastore work.
  App steps 65/70 and QUIC are excluded. Preserve changes made by other participants.

## Current State

- Operator receipt at 2026-12-01 18:23:04Z: `Migration verified: pinned dual-stack
  edge and original bridge interface, all original containers/configured endpoints
  and prior running states restored.` The applied helper source remains
  `c033d4320840b8358c285174111b2111706590e3f41804421903c99842a91f1a`.
  Read-only follow-up verifies network ID
  `053a5e19bc17341a63a8d847f9d063f592b7bce774178196eee7c1feff5a1f5b`,
  `EnableIPv6=true`, both pinned subnet/gateway pairs and bridge option
  `com.docker.network.bridge.name=br-dc4bc56d596e`.
- Exact current network recovery identity:
  `/home/stack/.local/state/bootstrap/edge-ipv6/migration.UJt1DipI/recovery.json`,
  SHA-256 `4a74904694fb28058f9a783fe8f7c0552ab80b354e1fee7096f00ea4c9c37ebc`.
  Local inspection verifies schema 1, original IPv4-only network ID and bridge,
  original four container IDs/owners and prior running states; recovery directories
   are 0700 and snapshot 0600, owned by `stack:stack`. Retain it as historical:
   operator relay recreation at 20:14:43Z invalidated its original relay identity.
   Do not replay this container-bound recovery against the recreated relay.
- Local checkpoint receipts through 18:24:02Z: all four original consumers are
  running; Caddy is healthy. Edge IPv6 allocations are Dashboard `::2`, Management
  `::3`, relay `::4`, Caddy `::5` within `fd42:1724:0:1::/64`. Aliases and explicit
  endpoint request objects are present; Dashboard/Management retain the internal
  `netbird-docker_netbird` memberships. Operator helper success establishes
  restoration; automatic addresses changed as permitted.
- Local HTTPS receipts: IPv4 Management `/api/instance` 200; host-local IPv6
  Management 200; approved public Dashboard over IPv4 200. IPv4 and host-local
  IPv6 `/relay` return HTTP 101 with Upgrade/Connection headers and exact
  `Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=` for the documented key.
  Both curl calls then timed out after eight seconds on the open unauthenticated
  socket, as expected; this is not a failed upgrade. Post-migration Caddy LAPI
  ping returned `success`. These host-local checks do not replace external proof.
- External pfSense 2.9.0-RELEASE receipt supplied at 18:29:20Z: IPv4 and IPv6
  Management `/api/instance` both return HTTP 200 with hostname/SNI/certificate
  verification preserved. IPv6 `/relay` returns HTTP 101, Upgrade/Connection
  headers and exact `Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=`;
  response Date is 2026-12-01 18:28:22 GMT. Curl subsequently returns 28 after
  8029 ms with no payload, the expected open unauthenticated WebSocket timeout.
  This proves the external HTTPS/upgrade checks, not authenticated relay payload
  or native IPv6 STUN. No relay refresh/restart is required for that timeout.
  `Alt-Svc: h3=":443"` is not proof of exposed UDP 443 or NetBird QUIC.
- Root-operator native-path receipt supplied at 18:31:02Z: IPv6 Docker NAT has
  TCP 80/443 DNAT to Caddy `fd42:1724:0:1::5`; TCP 443 counts 22 packets/1772
  bytes. IPv6 FORWARD policy remains DROP, with `CROWDSEC_CHAIN` first (46133
  packets), before `wt0` accepts, DOCKER-USER and DOCKER-FORWARD. This establishes
  the configured native DNAT/FORWARD path and cumulative traffic after migration,
  alongside the external HTTPS success. It is one counter snapshot, not a paired
  per-request delta or controlled-ban proof. No INPUT workaround was introduced;
  no privileged command was run by the agent.
- Private-backend structural receipt: running installer has no host publication
  and only internal-network membership; MCP has only that internal membership
  and `127.0.0.1:8003` publication. No private-tools service is in the current app
  inventory. Selected live Caddy Admin API upstreams are only `dashboard:80`,
  `netbird-relay:8080` and `netbird-server:80`, with no private-backend proxy.
  External pfSense receipt at 18:32:57Z: public MCP IPv4/IPv6 probes both time out
  before connection (5032/5043 ms), returning HTTP 000 as required. This proves
  rejection from that external executor, not the firewall mechanism itself.
  Relay still publishes only
  IPv4 UDP 3478; allocated edge IPv6 alone is not native STUN activation.
- **Network checkpoint passed:** restoration, IPv4 regression, external IPv6
  Management/WebSocket, private-backend rejection, LAPI access and native-path
  receipts are supplied. No paired counter delta or controlled-ban pass is claimed.
- Read-only relay procedure review after this checkpoint: current validated
  inputs are `ipv6Enabled=false`, IPv4 STUN bind `0.0.0.0`, IPv6 bind `::`,
  container/host STUN port 3478, shared relay domain `birb.gsit.ca`, public port
  443. The adapter's `compose-files` returns only
  `/home/stack/netbird-docker/docker-compose.yml` while IPv6 is disabled.
  Existing `upsert_env_var` can update the nonsecret opt-in; step
  `20 --render-only` renders, and `50 --relay-only` reconciles only relay using
  validated base/optional override selection. No Caddy/Management change is needed.
  The app IPv6/QUIC plan still retains pre-migration blocked facts; it is not the
  current queue and does not override this bootstrap plan or authorize QUIC.
- Operator activation receipt supplied at 2026-12-01 20:14:43Z: saved script
   completed step 20 render and step 50 relay-only recreation successfully;
   validated selection included base Compose and `relay-ipv6.compose.yml`.
   Actual protected baseline is `/home/stack/netbird-backups/relay-ipv6.yqhZZa43`;
   read-only verification confirms directory 0700 and baseline `.env` 0600,
   owned by `stack`. Current opt-in is `true`; recreated relay `2b85b8a90f64`
   is running with `0.0.0.0:3478` and `[::]:3478` UDP publications. Accepted
   edge network ID remains unchanged and retains allocated IPv6 endpoints.
   Management and Dashboard remain running. These prove local publication,
   not external native IPv6 STUN or authenticated relay payload. No lifecycle
   command was executed by the agent. Next operation is affected-path acceptance;
   deferred ban-state, CrowdSec IPv6 enforcement, native STUN and enrolled-peer
   acceptance remain open. Do not rerun activation or migration to repeat receipts.
- Post-activation external pfSense 2.9.0-RELEASE receipt supplied at 20:18:29Z:
   Management HTTP 200 in IPv4 and IPv6; relay WebSocket HTTP 101 in both
   families with exact `Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=`.
   Response dates are 20:17:54Z and 20:18:05Z; subsequent curl 28 timeouts
   after 8006/8003 ms are expected open unauthenticated sockets, not upgrade
   failures. This satisfies affected external HTTPS/WebSocket regression checks,
   not UDP STUN, authenticated relayed payload or controlled-ban acceptance.
   pfSense interactive shell rejected pasted `#` comments; use comment-free
   commands and explicit `sh` for any POSIX shell loops in subsequent instructions.
- Operator executor inventory at 20:19:54Z: this external pfSense has no STUN
   client; its installed NetBird client is not connected to this birdnet. It can
   supply HTTPS/WebSocket receipts but cannot currently supply STUN or enrolled
   relay-payload acceptance. Required inputs are an external dual-stack supported
   STUN executor and an existing enrolled peer with an authorized relayed flow;
   operator supplies these or separately authorizes tool installation/enrollment.
   No installation, enrollment or client configuration change was performed by
   the agent. This pfSense executor gap is superseded for STUN by the receipt below.
- External Debian `brmde-packlar` receipt supplied at 20:26:08Z: operator installed
   coturn and ran `turnutils_stunclient -p 3478` against separately resolved public
   IPv4/IPv6 server destinations. Both route lookups select `eth0`, not `wt0`.
   IPv4 returns an IPv4 UDP reflexive address; IPv6 returns a real IPv6 UDP
   reflexive address matching the executor's public source, not IPv4-mapped.
   External IPv4 STUN regression and native IPv6 STUN acceptance passed.
   NetBird 0.81.4 profile `gsit` reports Management/Signal connected and configured
   STUN/relay available via ws, but the connected-Relayed filtered listing contains
   no peers (`Peers count: 0/0 Connected`). This is not proof that the unfiltered
   network map has zero peers and is not authenticated payload proof. Next input:
   unfiltered peer inventory and an existing ACL-authorized destination/flow;
   no forced-relay, enrollment, ACL or firewall change is admitted by this receipt.
- Enrolled-peer receipt supplied at 20:27:41Z: `brmde-packlar` exercised ICMP
   to `gs-birdnet1` overlay IPv4 `10.137.119.20`. Idle connection became Connected
   P2P with public IPv6 ICE endpoints, a four-second-old WireGuard handshake and
   received/sent counters 604 B/788 B. Four of five pings replied; the initial
   loss coincided with lazy connection establishment, but its cause is unproven.
   This demonstrates overlay IPv4 request/reply traffic over an IPv6 P2P transport,
   not authenticated relay payload or overlay IPv6 traffic. Current sampled paths
   are P2P; relay-payload acceptance needs an existing relayed path or a separately
   authorized, version-supported controlled relay-only experiment on a development
   peer. Do not change production firewall/client settings to force a pass.
- At the operator's 19:26:35Z request, the approved command is saved as executable
  `/home/stack/netbird-docker/activate-relay-ipv6.sh`, SHA-256
  `ffdd01ee96271fe9c64d2deaf25bd656179410acf6bebe5cf2e794f433235099`.
  It changes into its own workspace, rejects root, and preserves the approved
  backup/render/relay-only sequence. `bash -n`, `shellcheck -x` and whitespace
  checks passed. At the 19:59:00Z handoff request, read-only checks still show the
  original running relay ID, IPv4-only UDP publication and opt-in false; no
  matching protected relay baseline was found. No successful operator activation
  receipt is recorded and the agent has not executed the script. Continuation
  prompt is `/home/stack/netbird-docker/HANDOFF_RELAY_IPV6.md`. Continue in the app
   workspace using this plan; do not treat that prompt or stale app prerequisites
   as another execution queue. Its disabled/no-baseline state is superseded by
   the 20:14:43Z operator activation receipt above.
- Continuation receipt 2026-12-01 at 17:39:39Z: write-free migration preflight
  passed for the same four label-owned attachments. The network ID, IPv4 subnet,
  gateway and IPv4-only state below are unchanged; all four consumers remain
  running. Filtered configured publications still show Caddy TCP 80/443 on both
  families, TCP 9443 on IPv4 only, relay UDP 3478 on IPv4 only, and no Management/
  Dashboard host ports. Migration/helper-test and combined root-policy hashes
  match the retained identities; no offline rerun is required.
- Continuation live Caddy receipt: selected Admin API HTTP-server fields show
  `srv0` listening on `:443`, with `birb.gsit.ca`, `dash.birb.gsit.ca` and
  `*.birb.gsit.ca`. The registered `netbird.caddy` has no dashboard source gate;
  the wildcard placeholder returns 200. Live selected source matchers contain
  only the CDN ranges used with `none.example.invalid`, not an overlay dashboard
  restriction. This is observed configuration, **not owner authorization or a
  private-site acceptance pass**. `caddy-route list` lists disk snippets and the
  live server key only; it is not itself a live hostname/policy proof.
- Continuation Caddy bouncer `health` succeeded (exit 0, no output), and `ping`
  returned `success` over the existing Unix Admin socket. Current Caddy-to-LAPI
  access is demonstrated; firewall-bouncer decision hydration and post-migration
  LAPI access remain unproven. No SSH checks, privileged commands, policy
  application, service restart, network replacement or relay activation occurred.
- Site-owner decision in the 2026-12-01 continuation after 18:03:03Z: selected
  **Public exposure approved**, explicitly accepting Caddy TCP 80/443 on both
  families, existing IPv4-only TCP 9443, public API/shared relay WebSocket,
  public `dash.birb.gsit.ca` and wildcard placeholder. No current Caddy site is
  intended private; private backends must remain unexposed. No dashboard privacy
  change is required or authorized by this decision.
- Operator terminal excerpt supplied at 18:10:21Z shows a large CAPI decision
  inventory and sets `crowdsec-blacklists-0`, `crowdsec6-blacklists-0` and
  `crowdsec-blacklists-1`. It does not prove set membership/hydration or HTTP
  ban restoration. The supplied excerpt is truncated; `terminal-output.txt`
  was not found in this workspace. No complete receipt is claimed.
- Prior operator attempt reported at 18:21:19Z failed with
  `ERROR: unsafe recovery output directory`. The helper rejected the first
  existing ancestor before snapshot creation or consumer stops. Local `stat`
  confirmed `.local`, `.local/state` and `.local/state/bootstrap` were non-symlink
  `stack:stack` directories with mode 775; the helper requires no group/other
  write permission. The agent removed only group-write on those three directories
  using `chmod g-w` (now 755), without recursion, ownership changes, privilege
  escalation or weakening source checks. Verified modes are 755 and owner remains
  `stack:stack`. That attempt stopped before any snapshot/network/container changes;
  the subsequent operator retry succeeded as recorded above. Source identities
  and retained offline receipts are unchanged.
- Direct-connection readiness is satisfied by the user's assertion, not an agent
  connectivity test. Live dual-stack application is explicitly requested and the
  disposable-host testing waiver is authorized. CrowdSec ordering is verified by
  operator evidence and both scoped Fail2ban actions are active. Do not repeat
  jail activation merely to compensate for the corrected output-format check.
- On 2026-12-01 at 08:25:50Z the operator reported `done` after the two targeted
  root ban-policy commands. No command output was supplied: application is reported,
  not independently verified. The agent performed no privileged command, network
  migration or app activation. No live recovery snapshot/app baseline was created.
- Fresh write-free migration preflight after that report passed for four owned
  attachments. No Docker/network/startup changes were made by this check.
- Read-only recheck on 2026-12-01: `edge.EnableIPv6=false`, network ID
  `dc4bc56d596eace147ebdd804658d205a01cad58cad41a15eb555e2a03c827ba`, effective
  bridge `br-dc4bc56d596e`. Recheck material live facts before application.
- Pinned design: IPv4 `172.24.0.0/16`, gateway `172.24.0.1`; IPv6
  `fd42:1724:0:1::/64`, gateway `fd42:1724:0:1::1`. These are existing bootstrap
  constants, not a request for a new subnet design or a public host-address pin.
- All four expected label-owned edge consumers are running. Central Caddy owns
  TCP 80/443 publications on both families and an additional IPv4-only TCP 9443
  publication. Management and Dashboard have no host publications. Standalone
  `relay` publishes only IPv4 UDP 3478; selected app input remains
  `NETBIRD_RELAY_IPV6_ENABLED=false`. No unexpected IPv6 publication was observed;
  intended exposure and private-site contracts still require owner confirmation.
- Docker client/server `29.9.2`; persisted daemon networking keys are
  `ipv6=true`, `iptables=true`, `ip6tables=true`, `userland-proxy=true`,
  `fixed-cidr-v6=fd00:db8::/64`; no explicit `firewall-backend` key. Active unit
  starts `/usr/bin/dockerd` without command-line overrides. Persisted settings
  alone do not establish applied chain policy. Applied kernel values are
  `net.ipv6.bindv6only=0`, `net.ipv6.conf.all.forwarding=1`, `net.ipv4.ip_forward=1`.
- Installed packages: UFW `0.36.2-9`, fail2ban `1.1.0-8`, CrowdSec `1.8.1`,
  firewall bouncer `0.0.36`, distro PyYAML `6.0.2-1+b2`.
- Operator receipt supplied in this conversation 2026-12-01 at 04:46:59Z:
  UFW is active, deny incoming/routed, allow outgoing; SSH and interface-scoped
  Docker LAPI allowances exist in both families. Both filter tables have an
  INPUT-only CrowdSec jump, early `wt0` accepts and an empty DOCKER-USER chain.
  Docker's FORWARD accepts precede UFW forwarding chains; native IPv4 DNAT is
  present, native edge IPv6 DNAT is not yet present. Bouncer primary config is
  `mode: iptables`, `disable_ipv6: false`, `iptables_chains: [INPUT]`.
  This establishes an applied forwarding-enforcement gap, not security readiness.
- Operator receipt supplied 2026-12-01 at 08:30:13Z: CrowdSec is first in INPUT
  and FORWARD and present in DOCKER-USER in both families, preceding overlay/
  Docker accepts. Both HTTP jails still expose only `ufw`. The earlier two-hook
  Fail2ban actions did not become active; migration has not started.
- Corrected policy is operator-applied: each HTTP jail keeps UFW and
  adds one DOCKER-USER TCP/port-scoped DROP action. SSH and CrowdSec are unchanged.
  Targeted `--ban-policy-only` validates installed config, restarts only HTTP jails
  when changed or required actions are absent, and asserts `ufw`/`docker` without
  the obsolete `forward` action. An unchanged, active policy does not restart jails.
  The installer accepts only a new file, identical current file, or the exact
  previous bootstrap template SHA-256
  `4731e22fe5be63f03e00cd4b7881cb3d346f39630ad91da1f7c64655b7258bf3`.
  Other local values/extras and primary bouncer credentials remain preserved.
- Operator receipt supplied in this conversation 2026-12-01 at 05:10:07Z:
  `/etc/fail2ban/jail.d/bootstrap-forward-bans.local` and
  `/etc/crowdsec/bouncers/crowdsec-firewall-bouncer.yaml.local` are both absent;
  `caddy-auth` and `netbird-installer` both have only `ufw` actions. This establishes
  the original-absence recovery baseline for these destinations. Recheck absence
  immediately before approved application; it does not authorize applying policy.
- Docker's native published-port DNAT normally uses FORWARD, not UFW INPUT.
  The old IPv6-to-IPv4 userland-proxy path hit INPUT. Do not retain the additional
  INPUT allowance merely to duplicate native Docker publications.
- Operator receipt in this conversation, supplied 2026-12-01 at 04:25:23Z:
  `sudo ufw show added` filtered for `bootstrap:52-ufw:https-ipv6` returned
  `NO_OWNED_HTTPS_IPV6_RULE`. No rule deletion was necessary or performed.
- Source reconciliation complete: removed the standalone HTTPS INPUT hook,
  `UFW_HTTPS_IPV6_*` example/procedure inputs and obsolete helper/tests. Preserved
  unrelated local `.env` values, firewall rules and migration safety work; retained
  the corrected INPUT-versus-FORWARD explanation in step 52/README/codemap.
  Bootstrap changes remain uncommitted against base
  `8b2faf1966ebc36346d804e5e4d50a3b9b16a428`.
- Fresh tool receipts in this execution: 18 isolated migration tests passed
  (`Ran 18 tests in 207.649s`, `OK`); ShellCheck passed for steps 52/53/54,
  user step 60 and its migration helper; `git diff --check` passed. Write-free
  migration preflight passed for four owned attachments, including Docker subnet/
  bridge conflict and reconnect-CLI checks. These are not live qualification.
- Root-policy offline receipts after the scoped-action correction: 16 tests passed, including
  installed `fail2ban-regex` matching synthetic IPv4/IPv6 Caddy JSON for both HTTP
  filters, exact previous-template upgrade/no-op/local-extra refusal, inherited
  HTTPS-port action parsing, targeted restart commands and postcondition failure
  for missing/obsolete actions; ShellCheck passed. An inert-action reproduction
  using installed Fail2ban 1.1.0 confirms ordinary reload discards a newly added
  action whereas initial load keeps it. No firewall/daemon calls occur in that test.
  Optional `ruff check` could not run because `ruff` is absent; none was installed.
  No agent privileged config test, daemon/jail restart or ban injection was performed;
  the targeted entry has now been operator-exercised as recorded below.
- Operator receipt supplied 2026-12-01 at 17:25:07Z: targeted application returned
  two `OK` results, followed by a false postcondition error. Both independent jail
  queries returned `ufw, docker`. Activation succeeded; the defect was the agent's
  newline-only output parser. Source now tokenizes comma/whitespace separators,
  and all 16 tests pass including both exact operator-output fixtures, reversed
  ordering and rejection of obsolete/partial action names. ShellCheck passed.
  No additional jail restart or policy reapplication is needed for this parser fix.
- Combined root-policy source identity is
  `6e00b579973fc29d7352981c6fc6f158186b79732346ba0292ac8397d5f0e4da`, computed by
  piping `sha256sum` of these ordered paths into `sha256sum`: `init.d/lib/ban-policy.sh`,
  `init.d/53-fail2ban/run.sh`, `init.d/53-fail2ban/forward-bans.local`,
  `init.d/54-crowdsec/run.sh`, `init.d/54-crowdsec/firewall-bouncer.yaml.local`,
  `init.d/lib/test_ban_policy.py`. Disposable-host tests of this source are waived;
  live application/acceptance must still identify the applied source.
- SHA-256 of the unchanged migration helper:
  `c033d4320840b8358c285174111b2111706590e3f41804421903c99842a91f1a`.
  SHA-256 of its fixture test source:
  `b51c0b876f4a82d622df68db51889eaadb1bae669eda46142e79d67eb9d8119a`.
  Reuse these offline results while source is unchanged; qualification must cover
  this exact helper or rerun affected checks after a source change.
- Bounded app source review confirmed that the existing `netbird_compose` helper
  selects explicit base/optional override files from the app's relay snapshot,
  and `50 --relay-only` validates, reconciles only relay and checks local readiness.
  No lifecycle rewrite is admitted unless focused qualification identifies a defect.
- Snapshot roles are distinct: bootstrap `recovery.json` records network/container
  recovery state, not Compose-file provenance. App `relay.yaml` records rendered
  relay configuration/freshness and drives validated Compose-file selection; it
  is not a backup of prior inputs or a network recovery record.

## Ordered Execution

### 1. Reconcile Source And Remove The Workaround

**Completed.** Operator confirmed no stored owned rule before source retirement;
see Current State for the receipt and changes. No replacement host-address pins
or NetBird-specific port-opening rules were added. Current execution is step 5.

### 2. Establish Native Ingress And Security Readiness

Selected Docker settings, kernel values, network configuration and publications
have been inspected; see Current State. Do not restart the daemon just to reapply
existing settings. Confirm the intended IPv6 exposure matrix before migration: Caddy already
publishes TCP 80/443, and native DNAT may make those reachable through FORWARD.
Unexpected exposure or a subnet conflict blocks migration pending an operator decision.

Initial sanitized root evidence and source fixes are complete; see Current State.
Bootstrap provisions **CrowdSec**, not CrowdStrike. HTTP detection is not STUN
detection, and template coverage is not enforcement proof. Preserve SSH, ICMPv6,
defaults, LAPI restrictions and primary credentials. The bouncer's version 0.0.36
`-t` initializes and cleans up firewall state: do not run it against live policy.
Required host-policy changes must be operator-applied before unsafe native ingress
is exposed. No blanket INPUT/FORWARD accepts, reset/disable or competing firewall owner.

CrowdSec's applied ordering is verified in both families; both HTTP jails now
expose `ufw` and `docker`, with no `forward` action. The operator's 17:25:07Z
output establishes activation despite the subsequently corrected parser error.
Do not restart/reapply these services merely to obtain another receipt. The
original-absence recovery baseline remains recorded. Verify restoration of
existing unexpired HTTP bans; this has not been independently demonstrated.
The original-absence recovery contract lives in
[README native ingress policy](README.md#native-ipv6-ingress-policy). Preserve SSH
without repeating readiness checks; verify LAPI access and bouncer hydration.
Final controlled source-ban acceptance
must prove Fail2ban on direct Docker HTTPS in IPv4/IPv6 and CrowdSec on HTTPS and
direct STUN UDP. Do not assert the narrowed Fail2ban action bans UDP or early-
accepted overlay traffic. Use a test source, never the operator's. No disposable
host testing is required.
Recheck ordering after Docker/overlay writers; no restart of those services is
admitted here. A reverted/missing policy blocks migration. Runtime jump presence
alone is not a pass. CrowdSec ordering and scoped Fail2ban activation are supplied;
ban restoration and live acceptance receipts are still outstanding;
waived disposable checks remain unperformed, not passed.

#### Deferred Ban-State Qualification

Under the operator's 18:11:48Z decision, this is post-migration follow-up, not a
blocker for step 4. Do not run another whole decision-list query before migration.
For later qualification, from `/home/stack/bootstrap`, the **operator**, not the
agent, can run the following read-only queries. Do not repeat application/restart
commands or SSH readiness checks:

```bash
for jail in caddy-auth netbird-installer; do
  printf '\n=== %s current unexpired bans ===\n' "$jail"
  sudo fail2ban-client get "$jail" banip --with-time
done
for binary in iptables ip6tables; do
  for chain in f2b-caddy-auth-docker f2b-netbird-installer-docker; do
    printf '\n=== %s %s ===\n' "$binary" "$chain"
    sudo "$binary" -w -S "$chain"
  done
done
sudo ipset list -name
```

Fail2ban syntax is verified against installed 1.1.0 `protocol.py`; Docker chain
names and on-demand creation against installed `action.d/iptables.conf` and the
tracked action template. A family chain may legitimately be absent when that
jail has had no bans in that family; absence is a failure when a corresponding
unexpired ban should be enforced. Do not create chains or inject bans to satisfy
this read-only qualification.

Compare each current ban with its family's Docker DROP rule and the retained UFW
action's existing rule. Compare pre-restart unexpired inventories/available
restoration evidence with the current state, accounting for actual expiry.
Report per-jail/per-family restored, expired and missing counts, with the private
receipt identity or operator attestation. An empty current list alone cannot
establish that no prior unexpired bans were lost. If no prior inventory exists,
identify that evidence gap instead of claiming restoration or restarting jails.

The installed `cscli decisions list --help` confirms
`--all --no-simu --type ban --limit 0`; the whole-list query already produced
the operator's large inventory and need not be replayed for admission. Inspect
applicable non-simulated IP/range bans locally against the bouncer's actual
IPv4/IPv6 sets. After selecting the actual set name and decision value from those
local outputs, `sudo ipset test "$SET_NAME" "$DECISION_VALUE"` is a read-only
membership query, not ban injection. Report missing entries, expiry exclusions
and coverage by family; counts alone do not prove matching membership. Keep raw
decision inventories/local records private and supply only sanitized results;
never share primary bouncer YAML, credentials or raw logs. Controlled bans remain
step 6 acceptance, not a substitute for restoration/hydration.

The owner has approved the observed exposure matrix and confirmed that no
current Caddy site is intended private, including the dashboard. Preserve the
public dashboard; do not toggle/render/apply its privacy setting. The checkpoint
must still prove that private installer/MCP/tools backends remain unexposed;
public dashboard success is not evidence for that rejection contract.

The root operator supplies outstanding restoration/hydration evidence after
migration. Owner exposure approval is already supplied. Network migration is
admitted under the revised sequence; no additional root application, ban-state
test or disposable-host gate is introduced before that command. Actual missing
policy or enforcement failures must still be addressed before final acceptance.

Version-matched source references used for configuration/CLI facts:
[bouncer config/overlay loader](https://github.com/crowdsecurity/cs-firewall-bouncer/blob/v0.0.36/pkg/cfg/config.go),
[bouncer CLI](https://github.com/crowdsecurity/cs-firewall-bouncer/blob/v0.0.36/cmd/root.go),
[bouncer rule insertion](https://github.com/crowdsecurity/cs-firewall-bouncer/blob/v0.0.36/pkg/iptables/iptables_context.go),
[fail2ban actions](https://github.com/fail2ban/fail2ban/blob/1.1.0/config/action.d/iptables.conf),
[Docker user-policy hook](https://docs.docker.com/engine/network/firewall-iptables/).
The full config/CLI source files were read, including unrelated logging/event-loop
sections; only overlay, family, insertion and test-mode behavior informed this work.

### 3. Qualify The Migration Entry Point

**Offline checks and write-free preflight passed** for the identities in Current
State. Rerun only if source/live facts invalidate the applicable receipt:

```bash
python3 user/init.d/60-caddy/tests/test_migrate_edge_ipv6.py
bash user/init.d/60-caddy/migrate-edge-ipv6.sh
```

The second command is write-free preflight. Inventory active and stopped consumers
through membership and Compose project/service labels. Account for Caddy, Dashboard,
Management and relay; refuse foreign/unresolved ownership before stopping anything.
Preserve explicit requests and private memberships; automatic IP/MAC/EndpointID
allocations may regenerate. Preserve the effective bridge name so existing LAPI
interface rules are not orphaned. Disposable-host apply, explicit rollback,
controlled failure/recovery and no-op qualification are explicitly waived and
remain unperformed. Do not replace them with deliberate failures on this live host.
On live apply, verify bridge identity, aliases, explicit endpoint requests, private
memberships, prior running/stopped states and original containers/volumes. Record
the applied source identity, Docker version, exact recovery path and outcomes.
The existing automatic/explicit recovery mechanism remains mandatory on real failure.

### 4. Perform The Approved Network Replacement

**Completed by the operator.** Exact snapshot identity, helper source identity,
restoration receipt and live dual-stack verification are in Current State. The
command below records the applied entry point, not another pending operation.

Operator prerequisites: their direct-connection assertion, explicit downtime/recovery
approval, authorized testing bypass and safe ingress policy. Live application is
requested; root-policy application/ordering receipts must precede this operation.
Those application/ordering receipts and owner exposure approval are supplied.
The 18:11:48Z operator instruction defers pending CrowdSec hydration/IPv6
qualification until after this migration; do not reinstate that pre-migration gate.
Freeze competing Docker/
Compose writers and daemon restarts. Stopping Caddy interrupts every shared-ingress
site, even if its application is not an edge consumer.

From `/home/stack/bootstrap`, as the non-root deploy user with Docker access:

```bash
bash user/init.d/60-caddy/migrate-edge-ipv6.sh --apply --approve-downtime --confirm-independent-ssh
```

The SSH flag records the operator assertion; the agent does not test the connection.
The helper saves a durable private snapshot, stops prior-running consumers,
disconnects them, removes only `edge`, recreates it, reconnects configured endpoints
and restores prior state. Record the exact printed snapshot path under
`$HOME/.local/state/bootstrap/edge-ipv6/migration.XXXXXXXX/recovery.json`.
Success requires verified restoration, not merely successful network creation.

### 5. Qualify The Network; Then Activate Relay IPv6

**Network checkpoint completed.** Current State records each supplied receipt.
The checks below document that checkpoint, not another pending test run. Current
execution starts with protected relay-baseline preparation and separate relay-only
   activation/recovery approval. Operator activation has now succeeded; the
   baseline and local publication receipt are in Current State. Continue at step 6,
   not by rerunning the activation commands below.

Keep `NETBIRD_RELAY_IPV6_ENABLED=false` and do not recreate app containers until
the network checkpoint passes. Verify IPv4 regression, native IPv6 TCP ingress,
Caddy/Management/Dashboard/relay availability, private-site rejection and LAPI
connectivity. Obtain site-owner
authorization contracts; do not infer private-site safety from public API success.
Check the actual DNAT/FORWARD path and relevant counters. The operator's step 1
receipt established no stored owned INPUT allowance; prove ingress without the
workaround. An observed necessary exception requires a new evidence-backed
decision, not automatic restoration of the superseded design.

Record network-checkpoint receipts before admitting relay activation: restored
services and prior states, IPv4 regression, external IPv6 Management HTTP 200 and
relay WebSocket 101 with correct accept header, private-site authorization and LAPI
connectivity, plus the verified ingress path without any retired owned INPUT rule.
Missing site-owner contracts or external executors leave this checkpoint incomplete.
This is a workstream checkpoint, not a new runtime acceptance marker in the app.

Current external checkpoint entry, on **pfSense** (not the migrated host), with
the verified current public hostname and certificate verification preserved:

```sh
curl -4 --noproxy '*' -sS --connect-timeout 5 --max-time 10 -o /dev/null -w 'IPv4 Management HTTP %{http_code}\n' https://birb.gsit.ca/api/instance
curl -6 --noproxy '*' -sS --connect-timeout 5 --max-time 10 -o /dev/null -w 'IPv6 Management HTTP %{http_code}\n' https://birb.gsit.ca/api/instance
curl -6 --noproxy '*' --http1.1 --connect-timeout 5 --max-time 8 -sS -D - -o /dev/null -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' https://birb.gsit.ca/relay
curl -4 --noproxy '*' -sS --connect-timeout 5 --max-time 8 -o /dev/null -w 'Private MCP public IPv4 HTTP %{http_code}\n' http://birb.gsit.ca:8003/health
curl -6 --noproxy '*' -sS --connect-timeout 5 --max-time 8 -o /dev/null -w 'Private MCP public IPv6 HTTP %{http_code}\n' http://birb.gsit.ca:8003/health
```

Require Management 200 in both families, relay 101 with the documented accept
header (the subsequent open-socket timeout is expected), and failed public MCP
connections/HTTP 000, not any service response. Installer has no published port
or live proxy route; retain that structural rejection evidence. No current Caddy
site is private under owner approval, so do not expect public Dashboard 403.

The native-path receipt is supplied at 18:31:02Z; no repeat query is needed merely
to duplicate it. The applied read-only operator entry, from
`/home/stack/bootstrap`, was:

```bash
sudo ip6tables -t nat -vnxL DOCKER
sudo ip6tables -vnxL FORWARD
```

Caddy TCP 443 DNAT to `fd42:1724:0:1::5`, cumulative nonzero counters and the
FORWARD ordering are recorded in Current State. No paired counter delta is
claimed. Do not add an INPUT allowance or restart a firewall writer. Deferred
controlled-ban tests still require actual enforcement evidence; this native-path
receipt does not substitute for them.

For native STUN, inspect `~/netbird-docker/docs/deployment.md#standalone-relay` and
actual supported flags before choosing rendering commands. Before activation,
establish a protected relay recovery baseline outside tracked files: preserve prior
relay inputs and the exact unchanged relay-secret text, without printing values or
overwriting unrelated `.env` entries. Record only the private backup identity and
the runbook's restore/rerender/relay-only reconciliation procedure in this plan.
Validate that reverting IPv6 to `false` selects the base without the IPv6 override
and removes the IPv6 publication on reconciliation while retaining IPv4 service.
Disposable-host opt-in/reversion testing is waived; preserve the recovery baseline
and verify the actual supported selection before separately approved live activation.

Under separate app activation approval after the network checkpoint and safe UDP
ingress readiness, enable `NETBIRD_RELAY_IPV6_ENABLED=true` and its supported IPv6
UDP binding, then rerender using the existing app procedure. Use `netbird_compose`
selection derived from the validated app `relay.yaml`, including the generated
ports-only override; never use bootstrap `recovery.json` as Compose provenance,
raw base-only Compose or ambient override discovery.
The known targeted lifecycle entry, from `~/netbird-docker` as deploy user, is:

```bash
./init.sh 50 --relay-only
```

The separately approved **operator-run** activation entry is saved in
`/home/stack/netbird-docker/activate-relay-ipv6.sh`; run as `stack`, without `sudo`.
It selects its own workspace, so it can be called from any working directory.
Freeze competing app
writers during this bounded operation. The baseline is durable recovery output,
not scratch. Only its path may be supplied to the agent; do not print its contents.

```bash
/home/stack/netbird-docker/activate-relay-ipv6.sh
```

The printed selection must include the base and generated
`relay-ipv6.compose.yml`. Stop on any error; retain the printed baseline path and
private runner logs. Record that actual path here before reporting a protected
baseline as established. Expected IPv4 UDP publication stays intact, with new
`[::]:3478` UDP publication and an allocated native relay edge IPv6 endpoint.
Do not register/reconcile Caddy or run ordinary step 50 for this change.

The approved relay-only recovery entry, from the same app directory, uses the
exact printed baseline path in `RELAY_BASELINE` (not the bootstrap recovery JSON):

```bash
(
  set -euo pipefail
  set +x
  source init.d/lib/helpers.sh
  load_env "$RELAY_BASELINE"
  prior_ipv6="${NETBIRD_RELAY_IPV6_ENABLED:-false}"
  prior_secret="$NETBIRD_RELAY_AUTH_SECRET"
  load_env "$PWD"
  [[ "$NETBIRD_RELAY_AUTH_SECRET" == "$prior_secret" ]]
  cmp -s -- docker-compose.yml "$RELAY_BASELINE/docker-compose.yml"
  upsert_env_var .env NETBIRD_RELAY_IPV6_ENABLED "$prior_ipv6"
  ./init.sh 20 --render-only
  python3 init.d/lib/relay.py compose-files --project-dir "$PWD"
  ./init.sh 50 --relay-only
)
```

Recovery restores the only changed relay input and rerenders from the supported
interface, leaving unrelated `.env` entries intact. If the secret or base Compose
differs, stop for operator correction from the protected baseline rather than
overwriting the whole current `.env` or guessing provenance. With prior opt-in
false, renderer removes the generated IPv6 override and adapter selects only base;
reconciliation must remove IPv6 publication and retain IPv4 service. Verify that
live result and IPv4 HTTPS/WebSocket/STUN rather than declaring recovery from a
rendered file. Once relay is recreated, do not replay the old container-bound
network recovery snapshot; preserve it as historical and use this separate baseline.

Rendering/readiness must be satisfied first. Do not invent `20 --relay-only` flags,
change shared Caddy routes unnecessarily, publish relay TCP 443 or expose UDP 443.
No Management recreation or Caddy route change is inherently required for this
UDP-publication change. Use the existing render/apply/test loop, not a new
transactional lifecycle framework.

### 6. Final Acceptance And Recovery

Require externally verified IPv6 Management HTTP 200, relay WebSocket 101 with
correct accept header, IPv4 regression and private-site authorization. Reuse the
pfSense HTTPS commands in the historical handoff after checking current endpoints;
preserve hostname/SNI/certificate verification, never `-k`.
Reuse still-valid network-checkpoint receipts for unchanged paths; recheck relay
WebSocket and IPv4 service after activation and any other checks invalidated by changes.
Native STUN requires a version-supported external executor and real IPv6 mapped
addresses, not UDP6-to-IPv4 proxy responses. Qualify required enrolled-peer behavior;
report missing executors as missing acceptance, not a pass. Prove controlled IPv4
and IPv6 bans on the intended paths using a test source, never the operator's source.

On migration failure before relay recreation, stop dependent activation. The helper
attempts rollback and returns nonzero even after successful compensation. If recovery is incomplete, the
operator corrects the reported Docker/ownership failure and runs from bootstrap:

```bash
bash user/init.d/60-caddy/migrate-edge-ipv6.sh --rollback "$RECOVERY_JSON" --approve-downtime --confirm-independent-ssh
```

`RECOVERY_JSON` is the exact printed snapshot path. Recovery is bound to the
inventoried containers/configuration; later recreation or foreign attachments can
invalidate admission. Relay activation may recreate relay and invalidate this
container-bound recovery path; retaining the snapshot does not preserve admission.
Never guess Compose files or remove volumes to force recovery.

On relay activation/acceptance failure after the network checkpoint, use the
separate approved app recovery procedure: restore the prior relay inputs, rerender
and reconcile only relay through the validated `netbird_compose` selection. Restore
IPv4-only relay operation on the accepted dual-stack `edge`, then verify IPv4 HTTPS,
WebSocket and STUN service. Do not automatically roll back shared networking.
If later network recovery is necessary, stop app activation and obtain a new
operator-approved recovery procedure based on current container ownership/state;
do not replay the stale bootstrap snapshot against recreated containers.

Retain the original snapshot and protected app baseline until operator qualification
is complete, marking any invalidated network recovery identity as historical.
Update this plan with source state, exact current recovery identities and receipt
links; distinguish source/offline completion from operator-applied and externally
qualified results.

## Remaining Gates

- **Network checkpoint completed:** migration/restoration, local HTTPS/WebSocket/
  LAPI, external pfSense IPv4/IPv6 Management 200, IPv6 WebSocket 101/correct-accept,
  public MCP rejection and native IPv6 DNAT/nonzero counters/CrowdSec-first
  FORWARD ordering are supplied. Reuse unchanged receipts; no per-request counter
  delta is claimed.
- **Root policy:** chain/settings and local-override/action evidence are supplied,
  original-absence baselines are recorded and CrowdSec ordering is verified. Root
  operator has activated the scoped Fail2ban policy; ban-restoration receipts are
  outstanding and controlled bans remain final acceptance. Disposable
  policy testing is waived. Current Caddy bouncer health/LAPI ping passed; firewall
  bouncer hydration is outstanding and explicitly deferred until after migration
  by the 18:11:48Z operator instruction. Ban-state qualification is not an additional
  migration admission gate under this revised sequence. Owner approval covers the public
  dashboard/wildcard behavior and exposure matrix; private backends must remain
  unexposed and their rejection remains a network-checkpoint requirement.
  Existing application/ordering evidence admits the operator network command;
  actual security qualification remains outstanding. The agent has performed
  no privileged operation.
- **App activation completed by operator:** checkpoint, approval, actual protected
   baseline identity and successful render/relay-only receipt are supplied. Local
   checks confirm IPv4/IPv6 UDP publication and opt-in true. Existing CrowdSec-first
   IPv6 FORWARD policy is retained for UDP; actual enforcement remains deferred.
   Use the separate relay baseline for recovery, not the invalidated network
   snapshot. Agent lifecycle/privilege boundaries remain unchanged.
- **Acceptance:** pfSense/public/private-site results, controlled ban results and
  supported STUN/peer executors; operators/site owners supply proof. Unlocks completion.
