# NetBird Host IPv6 Prerequisites: Bootstrap Handoff

Disposition: **historical**. The operator retired edge migration and rollback
on 2026-12-01; future bootstrap networks are dual-stack from creation. Retained
commands below are dated context, not current execution instructions.
Recorded 2026-11-30. It is self-contained: do not read files, plans, Git history,
conversation history, configuration, or secrets from `/home/stack/netbird-docker`.
The app contracts needed for this work are included below. Bootstrap-local source
and appropriately filtered, read-only Docker/network observations are sufficient.

## Objective And Authority

Prepare the smallest safe bootstrap-owned implementation for durable public IPv6
HTTPS ingress and migration of the existing shared Docker `edge` bridge to the
already-defined dual-stack network. Preserve the existing NetBird standalone
relay, Caddy, Management, Dashboard, secrets, volumes, aliases and IPv4 service.

The user selected public IPv6 HTTPS, STUN UDP 3478, and pfSense as the external
test executor. The user requested this handoff after discovering that firewall
and shared-network provisioning belong in bootstrap. The earlier suggestion to
add an app `40-firewall` step is paused; do not create a second firewall owner.

This handoff is context, not additional implementation or deployment authority.
First confirm the bootstrap-local approach and obtain explicit authorization
before editing host-affecting `init.d` scripts. Live firewall application,
network migration, downtime, relay activation, commits and pushes are separate
gates. Never perform privilege escalation from an agent. Provide root-tier
commands for the operator; do not execute them directly or indirectly.

Follow bootstrap's `AGENTS.md`, supported configuration interface, active-plan
lifecycle and strict root/user separation. Check statuses of relevant current
bootstrap plans; do not reconstruct historical programmes. Reuse an applicable
current queue or create one only if the user authorizes plan writing. This
handoff is evidence/context, not a competing execution queue.

## Confirmed Host And External Evidence

These are dated observations and operator-supplied receipts, not guarantees of
unchanged live state. Recheck only facts material to the next admitted operation.

- Host: `gs-birdnet1`; public interface `eth0`.
- Public IPv4: `178.128.225.92`.
- Public IPv6: `2604:a880:cad:d0:0:1:91f2:1/64`.
- IPv6 default gateway: `2604:a880:cad:d0::1`, via `eth0`.
- `birb.gsit.ca` A/AAAA matched those addresses. It is the shared Management and
  relay hostname on TCP 443. No separate direct hostname is configured.
- Host outbound IPv6 HTTPS returned HTTP 200. IPv6 is enabled; global IPv6
  forwarding is 1. Reply route to the test source uses `eth0`.
- Caddy was running, with actual TCP 80/443 publications on both `0.0.0.0` and
  `::`; TCP 9443 was IPv4-only. Its inspected Docker bindings had no UDP mapping.
  HTTP responses advertised HTTP/3, but that is not public UDP reachability or
  proof that QUIC UDP 443 can safely be allocated.
- A live host TCP listener existed on `[::]:443`. Local public-address IPv6
  HTTPS `/api/instance` returned 200; `/relay` returned a valid WebSocket 101.
- Live `edge` was IPv4-only: `EnableIPv6=false`, subnet `172.24.0.0/16`, gateway
  `172.24.0.1`. It had no IPv6 allocation.
- Operator firewall receipt: UFW active; deny incoming, allow outgoing, deny
  routed. IPv6 INPUT policy DROP. Allowed SSH TCP 22, denied LLMNR TCP/UDP 5355,
  allowed CrowdSec LAPI TCP 8080 only on `docker0` and `br-dc4bc56d596e`.
  `ufw6-user-input` had no TCP 443 allowance. CrowdSec preceded UFW in INPUT.
- External executor: pfSense 2.9.0-RELEASE, source WAN IPv6
  `2605:59c8:500:c2e2:a716:a17d:692b:4992`. It received 5/5 IPv6 ping replies.
  Its initial HTTPS attempts timed out before TCP connected. A paired capture
  at 20:47 UTC showed three SYNs arriving on `eth0`, no SYN-ACK there.
- A temporary operator-applied UFW rule admitted only that source /128, on
  `eth0`, to host IPv6 TCP 443. Under that rule the external API returned HTTP 200
  at 20:52:59 UTC with `{"setup_required":false}`. `/relay` returned HTTP 101 at
  20:53:06 UTC with `Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=` for
  request key `dGhlIHNhbXBsZSBub25jZQ==`. Curl then timed out after eight seconds
  with zero payload bytes, as expected for an open unauthenticated WebSocket.
- The operator successfully removed the temporary rule. Durable public IPv6
  HTTPS availability is NOT established. CrowdSec was not bypassed.
- These receipts confirm the missing INPUT allowance as the HTTPS blocker.
  They do not prove native IPv6 STUN, authenticated relay payload, QUIC, or
  MacBook IPv6 functionality. MacBook repair is not required; pfSense suffices.

## Bootstrap Source Owners And Existing Capabilities

Read these bootstrap-local sources rather than assuming the handoff is current:

- Root `init.d/52-ufw/run.sh`: lines 72-82 enable UFW IPv6 rule generation and
  install defaults, SSH and LLMNR rules; lines 104-112 activate/verify UFW.
  Lines 22-27 and 84-89 explicitly exclude 80, 443 and 3478 on the blanket claim
  that Docker DNAT bypasses UFW INPUT. That claim omits the IPv6 host listener /
  userland-proxy path demonstrated above. Correct the existing owner rather than
  adding a competing app firewall writer or treating INPUT as all Docker policy.
- Root `init.d/54-crowdsec/run.sh`: manages CrowdSec and bridge-interface-specific
  TCP 8080 LAPI access. Keep CrowdSec ordering, bans and unrelated policy intact.
- Root `init.d/50-docker/run.sh`: already has Docker IPv6/iptables/ip6tables and
  userland-proxy settings, default-bridge `DOCKER_IPV6_FIXED_CIDR`, and kernel
  forwarding/bindv6only provisioning. Source support is not proof of applied
  daemon state. Avoid unnecessary Docker daemon restarts.
- User `user/init.d/60-caddy/run.sh:198-228`: creates/validates pinned dual-stack
  `edge`. IPv4 remains `172.24.0.0/16`, gateway `172.24.0.1`; IPv6 is ULA
  `fd42:1724:0:1::/64`, gateway `fd42:1724:0:1::1`. These are current script-local
  constants, not operator override keys. No new subnet design is necessary unless
  bounded inspection identifies a conflict. ULA addressing is not public routing.
- Step 60 rejects incompatible existing networks; it does NOT automatically
  replace an attached IPv4-only network. It references
  `user/init.d/60-caddy/migrate-edge-ipv6.sh`, then a rerun of user step 60.
- User `user/init.d/60-caddy/stack/compose.yaml`: publishes Caddy TCP 80/443 on
  IPv4 and IPv6. Do not add relay TCP 443 or a competing Caddy site.
- Relevant supported capabilities: `docker`, `caddy`, `public`. Use bootstrap's
  actual config/example interfaces; do not invent an incompatible parser or
  silently activate new capabilities across hosts.

The normal Caddy step is user-tier `./user/init.sh 60-caddy`, not root-tier step
60. Running that step now would reject the live incompatible `edge`. Do not
present it as sufficient migration or run the full bootstrap pipeline.

## Migration Helper Blocker

The inspected helper is outdated for this stack. It requires the deploy user
with Docker access, but hardcodes an attachment allowlist and generated names:
`caddy`, `netbird-docker-dashboard-1`, `netbird-docker-netbird-server-1`.
It stops/removes only those containers, removes/recreates `edge`, and recreates
only Dashboard, Management and Caddy. It uses raw base-only app Compose commands.

At the latest observation, `edge` also contains standalone service `relay` in
Compose project `netbird-docker`. Therefore the helper refuses migration on the
relay attachment before its destructive section. Do not merely add the relay's
generated name to its allowlist: ownership, complete restoration and app file
selection must be correct. Do not execute the existing helper yet.

Required correction, after source-edit authorization:

- Inventory attached consumers through network membership and Compose
  project/service labels, not generated names. Names/IDs discovered at runtime
  may target Docker operations, but never become hardcoded expected identities.
- Account for every attachment, including relay and foreign applications. Refuse
  unresolved ownership; do not stop/remove foreign services automatically.
- Preserve aliases, service connectivity, endpoint configuration and prior
  running/stopped state. Preserve pinned IPv4 gateway and all persistent volumes.
- Prefer a migration design that preserves existing containers and their
  configuration where safe. If recreation is required, restoration must use each
  project's supported lifecycle/file-selection contract, not guessed Compose
  files. Do not read app files to reconstruct that contract; see below.
- Complete preflight before stopping anything. Define partial-failure recovery
  and rollback, include every affected service, and prove no successful migration
  result is reported while an affected consumer is left disconnected or down.
- Require explicit operator downtime/recovery approval. Independent public SSH
  access exists, but must be checked before disruptive operations.
- Use focused offline tests with isolated Docker/command fixtures for ownership,
  alias/state preservation, unexpected attachments, failure/recovery and reruns.
  Run applicable bootstrap-required disposable-host qualification at its proper
  milestone; no offline test or source review substitutes for live migration.

## App Contracts: No App Workspace Reads Needed

- Default services: `dashboard`, `netbird-server` (Management/Signal/auth), and
  standalone `relay`. Relay joins only host-owned `edge`; Dashboard and Management
  also join app-internal `netbird`. Relay is not a NetBird overlay peer.
- Other running app services may exist without `edge` membership (installer and
  MCP were observed). Do not restart unrelated/private services to migrate edge.
- Relay public WebSocket/TLS shares `birb.gsit.ca:443` through Caddy's `/relay`
  handler; its internal HTTP listener defaults to 8080, alias `netbird-relay`.
  Management/auth/Signal remain separate handlers. No relay TCP host publication.
- Relay currently publishes IPv4 UDP `0.0.0.0:3478 -> 3478/udp`; native IPv6 is
  disabled by `NETBIRD_RELAY_IPV6_ENABLED=false`. STUN will remain UDP 3478.
- App Compose source is a single `docker-compose.yml`, optionally merged with
  snapshot-generated ports-only `relay-ipv6.compose.yml` when enabled. The app's
  validated `netbird_compose` helper asks its relay adapter for an explicit JSON
  list of Compose files, then passes explicit project directory and `-f` paths.
  Raw base-only Compose recreation can bypass this contract. Ambient COMPOSE_FILE
  and auto-discovered overrides are not an acceptable substitute.
- App `./init.sh 50 --relay-only` is the targeted relay lifecycle entry. It must
  not affect Management. Ordinary step 50 has broader app/private lifecycle
  effects; do not invoke it casually for migration. Shared-ingress route changes
  use ordinary step 55; `55 --relay-only` does not modify the shared main route.
- App steps 65/70, full init, `--from`, stack-wide restart, `down -v`, secret
  rotation and datastore changes are excluded from this host prerequisite work.
- App's relay readiness requires `edge.EnableIPv6=true`, an allocated relay IPv6
  endpoint and exact UDP publications. Native IPv6 STUN needs real IPv6 mapped
  addresses; UDP6-to-IPv4 userland proxy responses are not acceptance.
- App step 80 only displays host-owned firewall status; it does not install rules
  or prove firewall correctness. Central-route steps require the deploy user and
  reject root. Keep root firewall work in bootstrap, not the app's deploy runner.
- Do not print Docker environment arrays or effective app Compose configuration:
  these can expose secrets. Inspect only selected networking/ownership fields.
- Later operator-approved app activation can use existing app entry points; the
  receiving agent must not inspect app source/configuration to implement this
  bootstrap work. If a genuinely missing app contract blocks a chosen approach,
  report that precise input rather than violating the no-app-read boundary.

## Firewall Outcome And Acceptance

First deliverable: durable public IPv6 TCP 443 ingress under the existing root
firewall owner, with configured interface/destination scope where appropriate.
Use bootstrap-supported deployment inputs and tracked examples for new keys;
never hardcode observed live addresses or import app `.env` secrets. Preserve
SSH, defaults, ICMPv6, CrowdSec, LAPI restrictions and unrelated rules. Avoid
table flushes, firewall reset/disable and blanket INPUT/FORWARD accepts.

The rule reaches a shared Caddy socket, not one hostname. Preserve per-site
authorization, including any private Dashboard restrictions. Public HTTPS source
scope is selected, but no unrelated listener or service exposure is authorized.
Define idempotence, ownership, changed-input reconciliation and rollback without
claiming ownership of an existing unowned matching rule. Keep root/user runners
separate. Prefer a targeted operation; do not use full bootstrap to get a smoke.

Subsequent native STUN outcome: qualify Docker IPv6 forwarding/NAT and the
configured UDP 3478 publication after edge migration and explicit app activation.
Prepare necessary policy before activation, but test actual packet flow after
the IPv6 listener exists. INPUT allowance alone is not proof for native Docker
ingress. Check provider policy only where needed; temporary HTTPS success does
not prove UDP 3478 is permitted. Keep app IPv6 disabled until its prerequisites
and activation authority are satisfied.

## Operator External Checks: Run On pfSense

Run after durable HTTPS policy is applied. No credentials are needed. Do not use
`-k`; preserve hostname/SNI and certificate verification.

Management: require HTTP 200.

```sh
curl -6 --noproxy '*' -i --connect-timeout 5 --max-time 10 https://birb.gsit.ca/api/instance
```

Relay WebSocket: require HTTP 101, Upgrade/Connection headers, and the exact
accept value shown above. A subsequent eight-second curl timeout is expected;
timeout without a valid upgrade is failure.

```sh
curl -6 --noproxy '*' --http1.1 --connect-timeout 5 --max-time 8 -sS -D - -o /dev/null -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' https://birb.gsit.ca/relay
```

IPv4 regression check: require HTTP 200.

```sh
curl -4 --noproxy '*' -i --connect-timeout 5 --max-time 10 https://birb.gsit.ca/api/instance
```

Curl cannot test STUN UDP or authenticated NetBird relay payload. Select a
version-supported external STUN executor and enrolled-peer diagnostics before
claiming full native IPv6 acceptance. Do not invent force-relay/force-QUIC flags.
Report unavailable executors as missing acceptance, not a pass. Verify installed
rules, relevant counters, repeat execution and rollback independently of HTTP.

## QUIC Is Deferred

No QUIC implementation or activation is authorized here. Existing relay image
was recorded as NetBird 0.81.3. Dated upstream inspection says TLS on the relay
enables QUIC and makes its WebSocket backend HTTPS; revalidate pinned source if
QUIC work is later admitted. That work requires certificate issuance/renewal,
protected cert/key delivery, restart/reload semantics, verified HTTPS upstream,
a nonconflicting direct UDP endpoint, actual NetBird QUIC traffic and blocked-UDP
WebSocket fallback. Caddy HTTP/3 is not NetBird QUIC relay proxying. Do not mount
Caddy's whole certificate store, publish relay TCP 443 or alter Caddy ownership.

## Expected Continuation Result

Report the chosen bootstrap-owned approach, bounded source changes/tests if
authorized, exact operator commands with working directory and privilege tier,
remaining live gates and recovery procedure. Distinguish implemented/offline
tested from operator-applied and externally qualified. Keep host procedures in
bootstrap; no app-workspace edits or reads, no commits/pushes without request.

## Suggested Skills

- `init-d`: root/user numbered-step conventions and operator-only provisioning.
- `central-caddy`: current host contract, central ingress and network ownership.
- `package-version-lookup`: installed CLI/version truth before selecting flags.
- `debug-with-logs`: bounded real evidence for failures and secret-safe diagnosis.
- Language-specific skills only if actual implementation uses those languages.

The user explicitly requested this document in bootstrap, so it intentionally
contains the necessary app facts and receipts instead of linking to the app's
plan. Do not follow a generic handoff convention that moves it into host temp or
requires the receiving agent to open another workspace.
