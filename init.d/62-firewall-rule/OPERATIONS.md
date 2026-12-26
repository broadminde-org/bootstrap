# Firewall Rule S2 Source Contract

Status: native-TCP source implemented, not deployed. On 2026-12-14 the offline
integration passed syntax/lint and 62 injected firewall tests. The operator-run
isolated namespace passed actual nft parser/object replacement and tombstones;
this is not host packet-path, lifecycle or systemd acceptance. See the current
coverage and exact evidence in `docs/private-dev-routing-acceptance.md` in bootstrap.
Source is owned by step 62; publication/direct-routing remain unsupported.
The later xt compatibility follow-up passed 73 injected firewall tests within
145 integration tests, including real host-supplied serializer/port shapes.
Updated installed check-live and full host compatibility remain pending.

## Scope and Backend

The standalone stdlib executor requires Python 3.10+ at `/usr/bin/python3`,
uses isolated `-I` execution and fixed
`/usr/sbin/nft`, an explicit controlled subprocess environment, and no helper
imports, environment command overrides, user sudo wrapper or default sudo
grant. Commands are root operator only except live read-only `inspect APP --json`.
`owner` is a registry identity, not OS authorization or a delegation grant.

This is integrated nft kernel enforcement, **not replacement of managers**.
Only the `inet bootstrap_apps` table is replaced in one nft JSON transaction,
including both families. INPUT and FORWARD filter base chains have priority
-10, ahead of supplied iptables-nft filter-priority Docker/UFW/CrowdSec accepts.
NetBird native nft tables and all other tables remain untouched. Allowed host
traffic returns from this chain; unauthorized port traffic drops terminally.
NetBird inserts three known `wt0` compatibility ACCEPTs into these external
chains: INPUT `iifname wt0`, FORWARD `iifname wt0`, and FORWARD `oifname wt0`
plus established/related state. Under the recorded operator trust decision,
exact copies of those rules (with variable traffic counters) are compatible
rather than drift; their broad wt0 INPUT accept precedes and bypasses app
denials, with peer authorization delegated to NetBird ACLs. This is an accepted
trust-model exception, not independently verified isolation. Other foreign
rules, hooks, chains and table changes still refuse convergence.
An allowed return still encounters later managers and is not a broad ACCEPT
bypass. There is no established-connection exemption, so policy revocation
drops subsequent inbound backend packets, including existing TCP sessions;
this does not terminate Caddy's already upgraded client-side WebSockets.

Supplied topology is evidence, not an executed compatibility check: Docker
29.9.2 iptables-nft both families, empty DOCKER-USER before DOCKER-FORWARD
conntrack accepts; INPUT CrowdSec and broad wt0 accept before UFW; native
NetBird nft ACLs; IPv4 edge bridge shared by Caddy/Woodpecker with IPv6
disabled; host/default Docker/NetBird IPv6 enabled; bridge netfilter both 1;
Caddy 2.11.4. Isolated parser/object compatibility passed; actual host ruleset
classification and packet-path compatibility remain pending.
Exact expression/hook comparison intentionally refuses startup if nft output
differs from the generated semantic objects; do not weaken comparison to
comments or hashes to make an unverified platform pass.

Supported source purposes are native TCP host listeners only:
`overlay_host_service` and `caddy_host_backend`. Host port ownership is global,
independent of destination address, interface and IP family. No OUTPUT hook is
installed: local host users/processes are trusted; this is not sandboxing.
An INPUT `iifname lo return` precedes every app rule. Native host-to-host
connections (including Vite proxying to the API over a host address) retain
this local-trust exception, even for tombstones. This is not a bridge/subnet
exception or ACCEPT bypass of later managers.
The empty FORWARD chain is installed/inspected for the frozen table interface,
but **does not protect publications or routed containers**.

Docker publication is deliberately unsupported. The version-1 publication
shape adds `destination` (IP) and `translated_port` (TCP port), but validation
always refuses it. No direct-routing proof or fail-closed translated-destination
guard exists. Original host port matching alone is insufficient; future support
requires `ct original proto-dst`, original direction, DNAT status and an
operator-configured stable backend bridge/direct-destination guard. Never use
a host-purpose policy for a Docker-published or routed backend. Root operators
must still prove packet paths before deployment. Live activation scans bounded
full nft JSON for DNAT conflicts without modifying foreign tables. Native and
recognized opaque `target DNAT` statements require one exact earlier TCP dport
equality, or an earlier explicit native UDP predicate. The protected port
conflicts; missing/dynamic/set/range ports, predicates after the target and
unsafe intervening operations refuse. Each translation is checked separately.
Unrelated static TCP80/443 translations are not port ownership conflicts.
Oversize/truncation/unavailable rulesets refuse.

Compatibility `xt` objects must have exactly string `type` and `name`, as observed
on nft 1.1.3. The explicit IPv4/IPv6 allowance covers matches `addrtype`, `comment`,
`conntrack`, `set`, plus IPv4 `icmp` and IPv6 `icmp6`, `hl`, `rt`; targets `LOG`,
`NFLOG`, `REJECT`, `MASQUERADE`, plus IPv4 `CHECKSUM`. It never trusts table/chain
names. Unknown names/types/families/shapes and opaque REDIRECT/TPROXY refuse.
Native `tproxy` refuses. Native `mangle` supports only exact literal assignments
to packet/conntrack marks (unsigned 32-bit) and TCP maxseg size (1..65535), in
ip/ip6/inet families; these do not rewrite destination fields. All other assignment
keys/shapes/dynamic values refuse. No assignment is permitted in a translation
prefix used for port exclusion. Marks can affect routing, and MSS can affect
connectivity; neither allowance certifies packet paths. Matches may have stateful
effects; MASQUERADE is source NAT in the original direction, not a claim about
reverse conntrack translation. Allowances are only for this destination-port
interception check, not general purity, routing, reachability or isolation.

An earlier mandatory port predicate proves that a DNAT callback cannot run for
the protected port; it does not decode its opaque destination or rule out traffic
translated from another port into this listener. Existing conntrack mappings and
later ruleset changes are not certified. Native INPUT protection and remote/lifecycle
acceptance are still required. Linux upstream v6.12 callback/registration evidence:
[nft expression ordering](https://github.com/torvalds/linux/blob/v6.12/net/netfilter/nf_tables_core.c),
[xt compatibility](https://github.com/torvalds/linux/blob/v6.12/net/netfilter/nft_compat.c),
[DNAT/SNAT](https://github.com/torvalds/linux/blob/v6.12/net/netfilter/xt_nat.c),
and the corresponding `xt_*`, `ipt_REJECT.c`, `ip6t_REJECT.c`, `ip6t_rt.c` modules.
Host JSON evidence establishes the serializer shape, not the running kernel's
complete callback behavior or downstream modifications. Do not generalize this
allowlist to arbitrary extensions.
Publication, host-to-container socket bridges, Unix sockets,
ephemeral Caddy IPs, direct routed IPv6 and unsupported proxy/NAT transports
remain refused rather than inferred from the supplied topology.

## Strict Version 1 Schema

Exact required keys: `version`, `app`, `owner`, `purpose`, `protocol`, `port`,
`ingress_interface`, `allowed_sources`. No optional/unknown keys or raw nft
fragments. `version` is integer 1, not boolean. App/owner use
`[a-z][a-z0-9_-]{0,47}`. Protocol is exactly `tcp`. Port is integer 1..65535,
excluding shared public 80/443. Interface is a bounded Linux-style name.
Allowlist has 1..64 canonical IP/CIDRs, no overlapping/duplicate entries,
IPv4 prefixes shorter than /24 and IPv6 prefixes shorter than /64 (including the
whole NetBird CGNAT /10) are rejected for native policies; multicast and
unspecified source ranges are also rejected. Bare single IPs normalize to /32 or
/128. The `overlay_host_service` restriction conflicts with the full-overlay
Caddy ingress policy and requires a separately authorized schema/executor and
regression-test update. Do not mistake
this native schema restriction for a requirement to narrow Caddy overlay ingress.
Native Caddy-backend policies remain restricted to the exact reserved caller.
These gates supplement application authentication and NetBird ACLs.

Caddy policy must exactly match the root operator configuration's single
static reserved Caddy IP and bridge interface. Root owns
`/etc/bootstrap-firewall-rule/operator.json` mode 0600 in directory 0700;
shape is exactly `version`, `caddy_address`, `caddy_interface`. No configuration
means Caddy policy refusal. Reserve and verify that IP at the real Docker
network before choosing it; never use gateway/subnet allowance, automatic
ephemeral discovery, or a caller-supplied identity. Examples use documentation
addresses, not this host's identity. Edit examples for the real host.
The registry stores the operator configuration verbatim and refuses later
identity changes: stop backends and plan a controlled migration first.

Policy reads use component-by-component nofollow dirfds, a regular-file check,
O_NONBLOCK and a 256 KiB bound. Duplicate JSON keys, non-finite numbers,
unknown fields and invalid types fail before mutation. Registry has a maximum
128 apps, 256 KiB bound, root ownership, file0600/directory0700. Lock is a
root-owned0600 regular file opened with nofollow and held on a file descriptor.

## Transactions and Inspection

`add APP /absolute/policy.json` registers the policy, then runs the authoritative
live protection check. Success returns the live app status. If the live check
fails, the command exits nonzero and the policy remains registered; backend
activation is refused. It does not initialize the registry or start the backend.
Use this as the routine registration-and-check command; existing commands remain
available for separate preflight, inspection and recovery.

`register APP /absolute/policy.json` is idempotent. It never abandons an old
endpoint: owner/port/purpose changes are refused. A tombstoned app can be
explicitly re-registered by root on its same owner/port/purpose. Other apps
cannot take that port, including another family or address.

`deregister APP` **always retains a deny tombstone**. There is no `retire`
command and no caller assertion can erase protection. This can exhaust ports;
that is intentional until a separately implemented, independently proved
retirement procedure exists. Never manually remove registry entries while a
backend remains exposed.
Tombstones deny non-local inbound traffic; trusted `lo` traffic continues
through the leading local return. They are not local-process isolation.

`validate APP /absolute/policy.json` and `preview APP /absolute/policy.json`
are nonmutating schema/global ownership checks (preview prints owned objects).
They do not contact nft or certify live protection. Installed initial lock
must exist; these commands do not create it. Only `initialize` creates a new
sealed empty registry and its lock. `list`, root `inspect APP --json`
and `check-live APP` inspect live nft JSON without applying rules. `check-live`
requires exact table body, both hook attachments, non-tombstoned app and no
pending journal. It returns nonzero for absent protection, drift, corruption
or unavailable nft. Root and non-root inspection use the same flattened
per-app schema. Root `list` alone returns full registry metadata with
converged/drift/unavailable (never protected), `effective_drift` and pending
journal state. Pending journal prevents convergence. Per-app inspection also
requires a present ingress interface, no unsupported/conflicting DNAT and
proved Caddy reservation/bridge identity. End-to-end paths remain unproved.
Root-only `check-live` exposes the topology refusal reason on stderr. Ordinary
root/socket `inspect` retains its fixed redacted schema and reports unavailable;
it does not disclose raw ruleset or extension diagnostics to status clients.

State and journal require `integrity` with integer version1 and SHA256 over
canonical JSON payload excluding integrity. Missing/unknown integrity or
valid-JSON bit changes fail closed. This detects corruption, not malicious
root who can recompute checksums. No unsealed state/journal fallback exists.
Journal includes previous/candidate generations and action/app. Before nft,
recovery requires all prior app IDs and unchanged owner/port/purpose. Register
affects only its named app and explicitly clears its tombstone; deregister
preserves policy and sets a tombstone; reconcile changes no app entry. Even
resealed invalid ownership/transitions are refused. Generation increases once
and current state must equal prior or already committed candidate.
Candidate is checked with nft -c; nft -f replaces only owned table atomically.
Post-apply live comparison precedes fsync/rename registry commit. Journal is
removed only after registry and snapshot commit. Crash recovery rolls forward
durable candidate intent, reapplies only owned state, and then commits registry.
Validation failure leaves desired/effective unchanged. Atomic apply failure
leaves prior protection with pending intent; registry-write failure can leave
new effective protection with old desired state. Do not start backends while
pending. Corrupt/missing registry, corrupt journal or changed root identity
refuses recovery; existing protection is never cleared as a fallback.

Root mutations generate atomic root-owned0644 status snapshots under
`/var/cache/bootstrap-firewall-rule` root-owned0755, explicitly marked
`authoritative:false`, `status:cached-not-authoritative`, `drift:null` with a
staleness warning. **A dev runner must never authorize startup from a snapshot.**
No CLI inspection falls back to that cache. Root `list` and root inspection
directly query nft and report desired/effective/drift/unavailable and pending
journal distinctly. Root inspection does not update snapshots.

Ordinary `inspect APP --json` queries the root read-only observer at fixed
`/run/bootstrap-firewall/status.sock`. The parent directory is root-owned0755,
the socket root-owned0666; no user-supplied socket location or environment
override is accepted. Component nofollow/ownership checks and root peer
credentials prevent an ordinary user from substituting a fake observer.
Systemd socket activation supplies fixed descriptor3; `serve-status` validates
that it is a root-owned AF_UNIX listening socket at that exact name. It never
creates/unlinks sockets itself or accepts commands over this interface.

Exactly one bounded newline-delimited request `{"app":"fixture-api"}` is
accepted per connection. Unknown/duplicate keys, mutation verbs, invalid app,
oversized/incomplete frames and timeouts return unavailable or disconnect.
Local peer credentials are read; all local users may inspect public metadata
for one app. There is no mutation RPC, registry recovery/write or cached read.
Only the requested policy, its tombstone and Caddy caller identity (when
applicable) are returned, not other apps, raw registry/nft tables or errors.
The operator configuration is reread for every request, so changed/missing
Caddy identity cannot silently keep authorizing an old registry identity.

Response keys are exactly `version`, `app`, `status`, `authoritative`,
`observed_at`, `policy`, `tombstone`, `caller_identity`, `pending_journal`.
`status` is protected/drift/unavailable. Protected requires exact live table,
both hook attachments and full rules, no journal and a live non-tombstoned app.
`caller_identity` is null for overlay, or root-derived address/interface for
Caddy only after live reservation/bridge proof. Unknown requests and corrupt state return no policy/error
details. Client verifies root peer and response consistency with no cache
fallback. The service uses backlog16 and a total five-second monotonic request
deadline per connection (not a fresh timeout per recv), with concurrent connection
handling and bounded 1 KiB requests/256 KiB responses. Registry shared locks are nonblocking;
busy registry is unavailable. Reads/sends and nft/Docker subprocess timeouts
consume remaining request time; late observations close without delivery.
Read-only full-ruleset/Docker stdout/stderr use bounded draining and terminate
only the observer's query child on overflow/deadline. This is not high availability.

Native Caddy activation uses fixed `/usr/bin/docker --host
unix:///var/run/docker.sock --config /etc/bootstrap-firewall-rule/docker-empty`.
This dedicated root-owned0700 directory must be empty; no user Docker config,
credentials, environment or labels are read. `inspect caddy --format
'{{json .NetworkSettings.Networks}}'` must show exactly one bridge attachment.
Both explicit `IPAMConfig.IPv4Address` reservation and actual `IPAddress` must
match root identity. A second fixed `network inspect NETWORK_ID --format`
requests only Id/Driver/Options. Driver must be bridge; its explicit bridge-name
option or default `br-<first12networkID>` must match the root interface. IDs
are bounded lowercase hex. IPv6 Caddy identity, extra networks, missing
reservation, matching ephemeral-only IP, mismatched bridge/network or missing
interface refuse activation. This never automatically selects caller sources.
Registration/reconciliation may stage protection before Caddy is running.

**Live status is a point-in-time observation, not a lifecycle lease.** A caller
must require authoritative true, protected, no journal/tombstone and exact
policy purpose/port/interface/sources/caller identity. It still must refuse
unsupported transport/lifecycle. Table deletion after inspection can race
backend activation; no cached or live status response eliminates that risk.

## Proposed Operator Commands (Not Executed)

Run only from a recovery-capable root operator shell after source review,
offline tests and independent review. No chat agent may execute
these. Provision `/usr/bin/python3` and `/usr/sbin/nft` through the approved
host package procedure first. No dependency installation is attempted here.
Native Caddy activation also requires fixed `/usr/bin/docker`; the source
agent must not execute these privileged diagnostics. The separately authorized
Caddy adapter check used only container version/list-modules/adapt, not firewall
activation or Docker network inspection.

```bash
./init.sh 62-firewall-rule
```

Also review `./init.sh --from 62`; a resume runs later provisioning steps and
is not an inert test. Step 62 installs the executor/five units and directories.
With running central Caddy, it validates fresh sanitized topology and creates or
compare-checks the root-owned 0600 caller identity. It initializes only a fresh
registry with no state, lock, journal or live owned table, then reconciles the
owned table, reloads systemd, enables the reconciler/timer/status socket, starts
the reconciler/timer/socket, restarts changed active observer/socket units, and
requires an authoritative converged inspection plus a successful root-peer status
observer request. Timer and socket activity are checked independently.
An existing registry is reconciled even if central discovery is temporarily absent.
When an existing sealed null-configuration registry first gains central Caddy, the
executor adopts the current operator identity only if no journal is pending; apps
and tombstones are preserved and non-null identity changes still refuse.
A fresh host without central Caddy defers registry activation rather than sealing
an absent caller identity. Existing caller-identity changes, incomplete registry
state, initialization/reconciliation failures and non-converged inspection refuse;
no applications or tombstones are reset.

Initialization uses only the exact version-1 empty-apps template and captures the
root caller config in sealed state. The executor checks absence before writes,
claims the lock with O_EXCL/nofollow, rechecks under lock and fsync/atomically
commits the initial state without applying nft. A crash may leave a lock but no
state: investigate as operator; step 62 does not reinitialize it or clear
protection as a missing-state fallback.

After step 62 converges, application policies can be registered and checked:

```bash
/usr/bin/python3 -I /usr/local/sbin/firewall-rule validate fixture-api /absolute/overlay-policy.json
/usr/bin/python3 -I /usr/local/sbin/firewall-rule preview fixture-api /absolute/overlay-policy.json
/usr/bin/python3 -I /usr/local/sbin/firewall-rule register fixture-api /absolute/overlay-policy.json
/usr/bin/python3 -I /usr/local/sbin/firewall-rule check-live fixture-api
```

Never manually install unsealed state or rewrite active registry/config to migrate.
Expected check-live: `status:protected`, authoritative true, pending false and
correct port/purpose. This remains a point-in-time check.

The reconciler is ordered before network-pre/Docker but cannot guard
already-running services or arbitrary
manager hooks. Optional backend units may require/order after
`bootstrap-firewall-check@APP.service` and use the narrow root-owned pre-start:

```ini
[Service]
ExecStartPre=+/usr/bin/python3 -I /usr/local/sbin/firewall-rule check-live APP
```

This is an explicit operator-reviewed unit change, not a sudo grant. Replace
APP with the owned identifier. Never place this into an app-writable unit.
Do not enable a backend unless its topology and lifecycle are operator-proved.
Normal per-table Docker/UFW/NetBird updates should leave this dedicated table,
but live continuity is **pending**. Global ruleset flush/table deletion or
hook loss can create an exposure window; timer repair/pre-start checks do
not close it. Uncontrolled lifecycle requires stopping/quarantining backends
and refusing activation. No promise of arbitrary hook-deletion protection.

Recovery: stop/unpublish affected backends first; keep gated Caddy routes.
Read root `list`, preserve corrupt registry/journal for investigation, restore
reviewed correct owned registry from an operator backup only while backends
are stopped, then `reconcile` and `check-live`. Never flush the host ruleset,
restore a whole historical nft ruleset over other managers, or erase the owned
table as rollback. Teardown: terminal-deny route, stop backend, deregister to
deny tombstone, prove direct access gone in both families, then remove ACL/DNS
as appropriate. Tombstone remains indefinitely.

## Offline and Live Acceptance

Focused offline command from repository root (ordinary user):

```bash
/usr/bin/python3 -I -B -m unittest discover -s init.d/62-firewall-rule/tests -p 'test_*.py' -v
bash init.d/62-firewall-rule/tests/test-provisioning.sh
```

Test boundaries inject Controller storage/nft Python objects and mocked OS
calls. No privileged environment bypass, live commands or real root registry.
Tests cover schema/examples, Caddy identity, both-family single transaction,
global endpoint conflicts, tombstones/idempotency, check failure, atomic apply
failure, crashes before/after registry commit, corruption, missing state,
hook/body drift/unavailable, lock boundary and nofollow/regular-file reads.
Injected socket tests cover read-only live observation, request privacy,
unknown/mutation/duplicate/oversize requests, frames/timeouts, Caddy identity,
hook loss/tombstone/journal refusal, root peer/path verification and no cache.
Added cases cover valid-shaped integrity bit changes, missing integrity,
resealed deletion/migration/invalid tombstone transitions, sealed initialization,
existing state/lock/live-table refusal, root/socket formatter equality, local
trust, DNAT conflicts/dynamic/opaque shapes, missing interfaces, reserved versus
ephemeral Caddy IPs, bridge/network identity and injected monotonic trickle,
late processing and remaining subprocess budget.
The integration entrypoint executed these 62 tests successfully. Concurrency uses
a mock lock boundary, not real multiprocess flock. The operator isolated namespace
also passed kernel parser/object replacement, but real directory ownership,
fsync power-loss, host table continuity and systemd behavior remain acceptance gaps.

Before live activation test disposable native host listeners over authorized,
unauthorized and non-overlay sources in both families; verify alternate host
addresses cannot bypass, existing TCP revocation, no-DNAT host ownership,
Caddy static caller identity and non-Caddy bridge callers. Capture public
80/443/SSH/NetBird baselines. Exercise boot, Docker restart, UFW reload,
NetBird reconnect, interface/network recreation and hook loss while a backend
is stopped/quarantined where continuity cannot be proved. No remote/live
packet-path or lifecycle checks were executed. Isolated parser and offline evidence
must not be substituted for these live gates.
