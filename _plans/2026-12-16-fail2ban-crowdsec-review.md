# Fail2ban and CrowdSec Configuration Review

Date: 2026-12-16

## Scope and Evidence

Source review of bootstrap steps 53-fail2ban, 54-crowdsec, the shared Caddy log resolver, and central Caddy configuration/templates. No live services were changed, and runtime acquisition or enforcement was not independently verified.

The central log path is already updated to `/opt/infra/caddy/logs/access.log` in both security steps through `init.d/lib/caddy-log.sh`. `CADDY_LOG_PATH` remains an explicit environment override.

## Reported Caddy State

- Shared Compose stack runs at `/opt/infra`, project `infra`.
- Caddy container is healthy.
- Certificate/config volumes were restored from verified backups.
- Stale autosave was removed.
- CrowdSec connectivity passed; enforcement remains unverified.
- Active `admins` membership, documentation, and user context were updated.
- `caddy-route reconcile` and `list --json` fail with `migration required: redirect routes unsupported`.
- Route correctness and completeness remain unverified.
- Old volumes and backups must be retained until acceptance checks pass.

## Findings

### 1. Request Logging Is Not Established by the Global Log Block

`init.d/60-caddy/stack/Caddyfile.tmpl:7` configures global runtime logging to a file named `access.log`. HTTP request logging must also be enabled for the routes/sites. Neither `stack/wildcard.caddy.tmpl` nor `stack/private.caddy.tmpl` enables it.

Both security tools can therefore tail the correct path without receiving the HTTP request records they need. Individual application snippets may enable request logging, but complete coverage has not been established.

Required follow-up: inspect the adapted configuration and real request records; establish genuine JSON request logging for intended routes.

### 2. Fail2ban Assumes Missing Log Files Are Harmless

`init.d/53-fail2ban/run.sh:83-97` enables both Caddy jails unconditionally. Its comments claim that a missing log file only produces a warning. With file-based jails, no matching log file can prevent startup or reload.

Required follow-up: explicitly handle provisioning before Caddy logging exists, and validate fail2ban configuration before activation.

### 3. Fail2ban Filters Retain Old Application Assumptions

`init.d/53-fail2ban/run.sh:116-156` assumes a Cloudflare-fronted NetBird deployment. The filters use `client_ip` and match authentication failures on `/api/*` or traffic on `/install/*` without restricting the application hostname.

These are not general central-Caddy policies. They may affect unrelated applications sharing the access log, and the assumed client identity and JSON layout require evidence.

Required follow-up: scope policies to intended applications and test against actual JSON records, including timestamp recognition. Do not introduce trusted forwarded headers merely to satisfy the filters.

### 4. UFW Bans Do Not Prove Docker Ingress Protection

`init.d/53-fail2ban/run.sh:75` selects `banaction = ufw`. Docker-published ingress commonly traverses forwarding rules rather than the host INPUT path. A listed fail2ban ban does not establish that Caddy traffic is blocked.

CrowdSec's Caddy bouncer is a separate application-layer enforcement mechanism. Successful connectivity to its LAPI is not proof of enforcement.

Required follow-up: independently verify the actual packet path and application-layer rejection. Do not infer protection from service health or decision listings.

### 5. CrowdSec LAPI Exposure Is Broad and Not Fail-Safe

`init.d/54-crowdsec/run.sh:146-180` binds the LAPI to all interfaces and allows the entire `172.16.0.0/12` range without restricting the incoming interface. It only warns when UFW is inactive and proceeds when UFW is absent.

Required follow-up: use an explicitly configured and verified container-to-host path, constrain exposure, and fail safely when the expected firewall protection cannot be established.

### 6. Managed Configuration Reconciliation Is Incomplete

`init.d/53-fail2ban/run.sh:178` reloads fail2ban only when `jail.local` changes, not when the managed filters change.

`init.d/54-crowdsec/run.sh:242` checks its acquisition drop-in only for the desired path. Stale additional paths or incorrect labels can survive that check.

Required follow-up: compare complete managed content, include filter changes in reload decisions, and validate configuration before reload/restart.

### 7. CrowdSec Enrollment Uses the Wrong Account Resolver

`init.d/54-crowdsec/run.sh:276-279` enrolls raw `SUDO_USER` into the CrowdSec group. Repository conventions require deploy-account resolution through `require_deploy_user` from `init.d/lib/user.sh`.

Required follow-up: use the shared deploy-account resolver rather than assuming the invoking account is the intended deploy account.

## Recommended Execution Order

1. Establish the desired route inventory. Prefer a clean redeployment through updated init.d steps over repairing legacy route migration if that is simpler.
2. Enable and verify genuine JSON HTTP request logging for intended routes.
3. Update provisioning for safe startup, complete reconciliation, scoped application policies, constrained LAPI exposure, and pre-activation validation.
4. Apply root-tier changes manually as an operator; agent sessions must not execute privilege escalation or use Docker as escalation.
5. Verify acquisition, detection, and enforcement separately, including application access and private-routing rejection.
6. Retain old volumes and verified backups until acceptance checks pass.

## Non-Production Redeployment Policy

The operator clarified that this is not currently a production server. Service downtime is acceptable, and preserving or migrating existing configurations is not a requirement when teardown and redeployment through updated init.d steps is substantially simpler.

- Prefer the smallest correct provisioning implementation rather than adding legacy migration machinery solely for this host.
- A clean redeployment may replace the route-migration repair in the execution order above. The redirect error still matters if it exposes a limitation in handling desired routes, rather than merely obsolete configuration.
- Inventory desired routes and explicitly identify state to retain before teardown. Disposable configuration does not imply disposable application data, credentials, certificate state, or backups.
- Root-tier teardown and redeployment remain manual operator actions. This clarification does not authorize an agent to execute privilege escalation or destructive commands.
- Retain existing backups until the replacement passes acceptance checks; downtime tolerance does not waive logging, application-access, or private-routing verification.

## Acceptance Boundaries

- Rerunning steps 53 and 54 can migrate old log paths but does not resolve all findings above.
- Source inspection and offline tests do not prove effective firewall or packet-path protection.
- Caddy health and CrowdSec connectivity do not prove complete routes, request-log coverage, detection, or enforcement.
- This document records findings and follow-up work; it is not approval to modify live services.

## Item 1 Investigation: Route Inventory

Read-only subagent investigation completed on 2026-12-16. No service changes, privileged execution, Docker execution, or secret-file reads were performed. Existing configuration is evidence of prior use, not approval to retain a route.

| Route | Source | Purpose / Upstream | Intent and Status |
|---|---|---|---|
| `*.dev.broadminde.org` | `/opt/infra/caddy/routes.d/dev-wildcard.caddy:10-15` | Certificate placeholder; terminal 200 | Current bootstrap-owned disk snippet; no access gate |
| `*.broadminde1.broadminde.org` | `/opt/infra/caddy/routes.d/host-wildcard.caddy:10-15` | Certificate placeholder; terminal 200 | Current bootstrap-owned disk snippet; no access gate |
| `birb.broadminde.org` | `/home/luke/infra/caddy/routes.d/netbird.caddy:7-60` | NetBird server, installer, dashboard and static deployment assets | Legacy public-facing configuration; CrowdSec explicitly disabled; superseded by current app template |
| `http://:8082` | `/home/luke/infra/caddy/routes.d/netbird-api.caddy:1-3` | NetBird REST API | Legacy host-local MCP intent; old Compose override publishes loopback only; unsupported by current HTTPS registry contract |
| `ci.broadminde.org` | `/home/luke/infra/caddy/routes.d/ci-dashboard.caddy:8-34` | Woodpecker at `woodpecker-server:8000` | Legacy public webhook / mesh-only dashboard intent; bridge-gateway allowance conflicts with current private-routing guidance |
| `isogen.dev.broadminde.org` | `/home/luke/infra/caddy/routes.d/isogen.caddy:1-9` | Unix socket `/srv/edge/isogen-dev.sock` | Legacy, source ownership uncertain; broad private-style gate and gateway trust; socket transport incompatible with current private workflow |
| `portal.dev.broadminde.org` | `/home/luke/infra/caddy/routes.d/portal-dev.caddy:1-3` | Frontend at `172.24.0.1:5173` | Legacy development route; no access gate; desired public/private intent unresolved |
| `${NETBIRD_DASHBOARD_DOMAIN}`, `${SITE_NAMES}` | `/home/luke/netbird-docker/netbird.caddy.tmpl:1-64` | Separate dashboard, protocol endpoints and deployment assets | Current source candidate; concrete names and dashboard access rule not inspected from secrets/config |
| `${DASHBOARD_HOST}`, optional `${WEBHOOK_HOST}` | `/home/luke/ci/caddy/ci-dashboard.caddy.tmpl:8-34`, `ci-webhook.caddy.tmpl:15-29` | Woodpecker single-/split-host modes | Current source candidates; selected mode unresolved; dashboard template retains gateway trust |
| `portal.dev.${PORTAL_BASE_DOMAIN}` | `/home/luke/portal/deploy/portal.dev.caddy.tmpl:1-3` | Configured frontend gateway and port | Current source candidate; no source gate; desired intent unresolved |

Only the two wildcard snippets were found in the current disk registry. The retired registry contains five application snippets plus two wildcard snippets. Neither registry had `.route-state.json`, `.route-initialized`, `.route-journal.json`, or `.provision-journal.json`. Running effective configuration was not inspected or established by this inventory.

### Redirect Blocker

The exact legacy redirect candidate is `/home/luke/infra/caddy/routes.d/netbird.caddy:47-50`: the `/sidecar` handler redirects to `/sidecar/` with status 308.

This matches the engine's explicit rejection of adapted `static_response` handlers containing a `Location` header, including nested handlers (`init.d/60-caddy/stack/bin/caddy_route.py:287-293`). However, it is not proven to explain a current `/opt/infra` invocation: neither current disk snippet contains a redirect, and the historical invocation's path, arguments, environment and timing are unknown. The installed engine was found byte-identical to the repository source.

The current NetBird source independently requires a redirect at `/home/luke/netbird-docker/netbird.caddy.tmpl:46-49`: `/` redirects to the configured dashboard hostname with status 303. Ordinary public registration also reaches the same rejection through compilation and `claims()` (engine lines 689-706 and 891-911). Therefore this is not solely a legacy migration issue. `docs/central-caddy.md:120-124` says `redir` is allowed, contradicting implementation.

### Clean Redeployment Constraints

Prefer source-driven clean redeployment over preserving the retired registry, but rerunning `60-caddy` does not reset route state:

- It syncs enumerated stack files without clearing app snippets (`run.sh:220-237`).
- It preserves existing environment and acme-dns credentials (`run.sh:92-98,239-243`).
- The engine imports untracked legacy snippets as public registry entries (`caddy_route.py:530-555`).
- Running provision requires desired/effective convergence; stopped/private/corrupt-state cases have explicit safeguards (`caddy_route.py:619-627`; `run.sh:277-280,404-410`).
- Autosave and push hash are cleared on image change, not every rerun (`run.sh:471-480`).
- The step reconciles running Caddy but never starts stopped Caddy (`run.sh:490-530`).

Before teardown, retain verified backups and certificate/ACME state without restoring stale autosave routes. Securely retain host configuration, acme-dns credentials, DNS delegations and CrowdSec key pairing. Inventory application data, deployment assets, local API publication, custom mounts/network overrides and private firewall/backend reservations. `/opt/infra/www` was empty; the legacy NetBird asset path requires separate confirmation.

### Item 1 Outcome and Next Decision

Discovery is complete; the desired route set is not yet approved. Select keep/drop and access intent for NetBird, Woodpecker, Portal, Isogen and the local API endpoint, plus required wildcard zones. Confirm concrete source configuration without exposing secrets.

Operator decision: drop the old NetBird deployment routes. Do not retain `birb.broadminde.org`, its sidecar redirect, or the associated host-local API listener `http://:8082` in this host's replacement inventory. No live removal has been performed. Redirect support is not needed solely to preserve this retired deployment.

Earlier operator decision (superseded for wildcard placeholders by the clarification below): drop all inventoried routes for now, including Woodpecker, Isogen, Portal and both wildcard certificate placeholders. The desired initial replacement route inventory was empty. Applications and wildcard zones would be explicitly re-added when needed. No live route removal or service teardown was performed as part of that decision. The current wildcard intent is recorded below; legacy application routes remain dropped.

Item 1 is now complete: the desired initial route set is empty, so neither legacy redirect migration nor new redirect support is required for this redeployment. Earlier route-selection questions and the conditional NetBird redirect implementation below are superseded by this decision. Logging and security acceptance will require deliberately configured test traffic or subsequently registered routes; an empty registry alone cannot prove HTTP detection or enforcement.

If the current NetBird redirect remains desired, implement narrowly scoped redirect support with hostname-ownership and private-gate regression coverage before redeployment. Do not add migration machinery just to preserve the old `/sidecar` route. Then perform a deliberate operator clean deployment using the selected source-backed routes, not a wholesale copy of the retired registry.

Remaining uncertainties: retained applications and hostnames, Woodpecker deployment mode, private peer authorization, required assets/overrides, and current effective routes. Request logging, detection, enforcement and private packet-path acceptance remain subsequent work.

## Item 2 Implementation: Request Logging

Source implementation completed by a subagent. The global template separates runtime JSON diagnostics on stderr from the named HTTP access logger at `/data/logs/access.log`. The route engine enables that logger centrally on every compiled HTTPS server, including private denials, without requiring app snippets to add `log`. Site logger mappings/skips are replaced and request-variable logging overrides are rejected. Empty-registry behavior and private ownership/gate checks are preserved.

Changed source: `init.d/60-caddy/stack/Caddyfile.tmpl`, `stack/bin/caddy_route.py`, `tests/test_caddy_route.py`, `tests/operator_caddy_adapter.py`, and `docs/central-caddy.md`.

Subagent verification: 62 tests passed using `uv run --no-project python -m unittest discover -s init.d/60-caddy/tests -v`; isolated temporary route registration/removal passed with recorded adapter fixtures and restored an empty registry; operator adapter `--help` and `git diff --check` passed.

Real Caddy adaptation and actual HTTP request records remain unverified because no Caddy binary was available on PATH. Automatic HTTP redirect listeners and failures before HTTP are outside this contract. Deploy the template and engine together. No permanent routes, live changes, privilege escalation, Docker execution, fail2ban/CrowdSec fixes, or redeployment were performed.

## Approved Security Follow-Up: Source Implementation

Completed source changes on 2026-12-16 for the user-approved security provisioning scope only. The desired replacement route set remains empty. No Caddy logging engine/template changes were duplicated, and no clean redeployment or live acceptance was performed.

- `init.d/53-fail2ban/run.sh` now reconciles a complete bootstrap-owned SSH-only `jail.local`. It refuses unmarked or symlinked jail files, removes obsolete `caddy-auth` and `netbird-installer` filters only with their exact bootstrap marker, preserves operator filters, validates the complete installed configuration with `fail2ban-client -t`, and reloads an already-running daemon for jail or filter changes. There is no request-log dependency and no generic HTTP ban policy.
- `init.d/54-crowdsec/run.sh` compares the complete marked Caddy acquisition drop-in. Existing readable logs, including empty files, enable acquisition; absent logs omit/remove only the marked drop-in and require a later step rerun. YAML path scalars are quoted. Operator-owned/symlinked drop-ins cause refusal, and unmarked `acquis.yaml` documents are never deleted merely because they resemble a legacy Caddy source.
- Deploy enrollment uses `require_deploy_user`, including the existing parsed `BOOTSTRAP_USER` environment/repo-root configuration convention. Installed CrowdSec configuration is validated with `crowdsec -t -c` before explicit service activation. Already-running installations restart after successful validation because collection installation may change parsers/scenarios even when acquisition bytes do not change.
- The shared request-log resolver rejects relative and multiline paths. No new runtime configuration keys or network knobs were introduced. The tracked capability example documents the revised LAPI boundary.
- README, codemap and existing central-Caddy security documentation describe the SSH-only policy, acquisition behavior, validation boundaries and unresolved LAPI authorization.

### Narrow LAPI Blocker

Source inspection established that Caddy derives its static address from the actual `edge` subnet (`60-caddy/run.sh:183-193`), while Compose independently maps `host.docker.internal` through Docker `host-gateway`. This does not establish the LAPI destination/interface or authorize its caller. Step 62 already requires explicit root operator identity and live Caddy reservation/bridge proof for native-host policies; installation alone does not configure a policy or establish its packet-path/lifecycle acceptance.

Without an operator-selected and verified container-host path, choosing an interface/address or trusting a subnet would guess network authorization. Accordingly step 54 no longer widens `listen_uri` or creates broad UFW rules, and refuses explicit activation unless exactly one configured listener is `127.0.0.1:8080`. Existing central Caddy URL/template/Compose contracts are retained as concrete prior integration, not silently changed. Loopback does not satisfy that container contract. Container LAPI connectivity is deferred until the operator approves and proves a constrained path; no automatic migration machinery was added.

This refusal is not remediation of an already-running wildcard listener or an existing broad UFW rule. Those remain operator review items. Package-manager service hooks are not mocked as full provisioning or certified safe by these focused tests; review/contain them in the operator deployment window. No claim is made that this source change closes existing live exposure.

The gate also refuses a symlinked primary config or any `config.yaml.local` override, rather than treating the primary listener alone as proof of the effective merged configuration. Local overrides require operator review; an offline regression covers that refusal.

### Verification Evidence

All commands ran as the ordinary user; shell validators/service commands in the new tests are mocked and reconciliation paths are redirected to explicit `/tmp/kilo` scratch. Existing Caddy/firewall regression suites use injected controllers, with `TMPDIR=/tmp/kilo` on the final runs.

| Exact command | Result |
|---|---|
| `uv run --no-project python -B -m unittest discover -s tests -p test_security_provisioning.py -v` | 11 tests passed |
| `TMPDIR=/tmp/kilo uv run --no-project python -B -m unittest discover -s init.d/60-caddy/tests -v` | 62 tests passed |
| `TMPDIR=/tmp/kilo uv run --no-project python -B -m unittest discover -s init.d/62-firewall-rule/tests -p 'test_*.py' -v` | 81 tests passed |
| `shellcheck init.d/53-fail2ban/run.sh init.d/54-crowdsec/run.sh init.d/lib/caddy-log.sh` | Passed, no findings |
| `bash -n init.d/53-fail2ban/run.sh init.d/54-crowdsec/run.sh init.d/lib/caddy-log.sh` | Passed |
| `git diff --check` | Passed |

Focused tests cover SSH-only configuration, full-content idempotence, marked filter-only removal and reload, operator/symlink preservation/refusal, validation failures preventing activation, missing/empty/populated/removed request logs, stale acquisition labels, YAML quoting, LAPI wildcard/IPv6/custom/empty listener refusal, successful loopback validation and mocked restart ordering. No real fail2ban/CrowdSec parser, kernel firewall, Docker, package installation or service execution occurred.

The executable entrypoint modes were restored to `0755` after patching. Unrelated dirty-worktree edits were retained. No secret files were read, no privilege escalation or Docker access occurred, and no commit, teardown or live mutation was performed.

### Remaining Operator Acceptance

- Approve the exact LAPI destination, stable Caddy source and incoming interface; independently establish effective native-host protection in both families and across relevant manager lifecycles before enabling container access.
- Review existing broad LAPI rules/listeners, operator fail2ban files and unmarked legacy acquisitions. A source refusal does not stop existing services. Validation failures leave staged disk content for review, not automatic rollback.
- In a recovery-capable manual operator window, verify real distro parser behavior and package/service hooks, then exercise single-step and resume selectors. Neither selector was executed by the agent.
- Generate deliberate HTTP test traffic through temporarily authorized routes because the desired registry is empty. Verify real JSON request records, acquisition, detection and enforcement separately, plus SSH protection and Caddy/private packet paths. UFW fail2ban bans do not prove Docker ingress protection.
- Keep existing backups/certificate state until separate acceptance passes. Clean redeployment procedures and live removal remain outside this implementation scope.

## Authorized Edge LAPI Follow-Up

The user subsequently authorized all edge containers as LAPI callers, retaining
Caddy's edge-only network and `host.docker.internal:host-gateway`. This supersedes
the unresolved authorization and loopback-only gate above, not the live acceptance
boundaries. The requested ownership contract puts edge creation and validation
in step 50 after the Docker daemon is running, retaining the former step 60 random
non-overlapping `/16` allocator within `172.16.0.0/12`. Existing edge is validated,
not replaced. Step 54 only discovers Docker's default-bridge IPv4 gateway as LAPI
destination and edge's actual interface/subnet as permitted sources. No manual
`CROWDSEC_LAPI_HOST_IPV4` configuration key is supported. Step 60 consumes edge,
preserving Caddy's subnet-plus-two reservation. Unsupported host-gateway overrides
are still rejected; no localhost translation is introduced.
Host credentials and firewall-bouncer URLs are reconciled to the same endpoint.

Step 54 requires active UFW, applies an early endpoint-specific nftables INPUT
drop guard with edge interface/subnet and loopback exceptions, and stages a narrow
UFW allowance. The persisted guard unit runs after Docker and is required by
CrowdSec. No dedicated network, wildcard listener, broad private-range allowance,
loopback translation, live Docker execution, privilege escalation or commit was
introduced. README, codemap, capability template and central-Caddy docs describe
the new contract and lifecycle caveats. Operator-only deployment and positive edge,
negative non-edge/public, restart/reboot, acquisition and enforcement tests remain
required. Legacy wildcard services must be stopped/reviewed before applying; refusal
is not remediation or rollback of existing live state.

### Documentation-Only Contract Update And Manual Acceptance

The 50/54/60 ownership above is the requested contract, not an implementation or
runtime completion claim. The documentation worker did not edit scripts. A later
source recheck of the coordinator's concurrent changes confirms 50 owns edge
allocation/validation, 54 derives the gateway without a manual address or network
creation, and 60 consumes edge. Older deployed copies with the previous ownership
must be updated before deployment. No agent ran live commands, escalated privileges
or committed.

Final coordinator verification: 17 security regression tests, 62 central-Caddy
tests and 81 firewall tests passed. ShellCheck and Bash syntax validation passed
for steps 50, 53, 54, 60 and the shared Caddy log resolver; final `git diff --check`
passed. These are offline results, not live acceptance evidence. No privileged
execution, live Docker commands, deployment, commit or unrelated-change removal
occurred.

The exact sequence below is **manual operator work in an existing root shell**,
starting in the bootstrap repository with console recovery available. Confirm
`docker`, `public` and `caddy` are enabled. Preserve edge, routes, backups and
certificate volumes. Review local overrides and legacy broad rules individually;
do not flush firewall state. Remove the obsolete address key from local config.

```bash
systemctl cat docker crowdsec bootstrap-crowdsec-guard
ps -C dockerd -o args=
ufw status numbered
nft list ruleset
ss -lntp 'sport = :8080'
docker network inspect bridge edge
# Review daemon.json and CLI host-gateway overrides; reject unsupported mappings.
```

```bash
(
set -euo pipefail
systemctl stop crowdsec-firewall-bouncer crowdsec
docker compose --project-directory /opt/infra -p infra stop caddy
./init.sh 50-docker
# Apply changed daemon settings in this downtime window; step 50 never restarts it.
systemctl restart docker
./init.sh 52-ufw
./init.sh 54-crowdsec
./init.sh 60-caddy
crowdsec -t -c /etc/crowdsec/config.yaml
fail2ban-client -t
docker compose --project-directory /opt/infra -p infra up -d caddy
./init.sh 53-fail2ban
./init.sh 54-crowdsec
)
```

```bash
# Separate resume acceptance: runs ALL enabled steps from 50, not just these steps.
./init.sh --from 50
```

Set `LAPI_PROBE_IMAGE` to an operator-approved, already pulled immutable image with
curl as its entrypoint. HTTP 401/403/404 also proves connectivity, not authentication.
The non-edge probe must time out (exit 28); image/DNS/startup errors are invalid.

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

Expected: only gateway:8080 listens; the early INPUT guard permits loopback and
all actual edge interface/subnet callers only to that endpoint, with a narrow UFW
rule. Caddy remains edge-only, resolves the default bridge gateway and retains its
reserved address. Host and edge probes return HTTP; non-edge does not.
From a separate non-edge host with a verified route to the gateway, manually run:

```bash
: "${LAPI_GATEWAY_IPV4:?set inspected gateway}" "${LAPI_PUBLIC_ADDRESS:?set public address; bracket IPv6}"
curl --noproxy '*' --connect-timeout 3 --max-time 5 -v "http://$LAPI_GATEWAY_IPV4:8080/health"
curl --noproxy '*' --connect-timeout 3 --max-time 5 -v "http://$LAPI_PUBLIC_ADDRESS:8080/health"
```

No HTTP response is allowed. Repeat public checks for both families; an unroutable
gateway or public refusal alone does not prove the INPUT guard. Back in the manual
root shell, repeat all inspections/probes after each lifecycle change and after
reboot/login, not merely after the whole sequence:

```bash
systemctl restart docker
systemctl restart bootstrap-crowdsec-guard
ufw reload
systemctl restart bootstrap-crowdsec-guard
systemctl restart crowdsec crowdsec-firewall-bouncer
# Only when NetBird is installed:
systemctl restart netbird
systemctl restart bootstrap-crowdsec-guard
# Only after acceptance and confirmation of console recovery:
systemctl reboot
```

Ruleset flush/edge recreation invalidates acceptance: rerun 50/54/60 and verify
before resuming traffic. Separately generate deliberate traffic on an authorized
test route; verify JSON acquisition, detection and authenticated Caddy decision
enforcement, without banning the recovery/SSH source. Record evidence before
removing test decisions. See [manual LAPI redeployment and acceptance](../docs/central-caddy.md#manual-lapi-redeployment-and-acceptance)
for the same procedure and lifecycle limits. Offline checks are not packet-path proof.

### Operator Deployment Failure Follow-Up

The operator's 2026-12-16 output confirms step 50 preserved and validated edge at
`172.24.0.0/16`, gateway `172.24.0.1`. That is edge metadata, not the LAPI destination.
Step 52 refused a missing `MGMT_SSH_CIDR`; step 54 twice refused its listener gate.
Non-privileged inspection of only the listener line confirmed the old bootstrap-marked
`0.0.0.0:8080` listener. Package installation also prompted for a modified conffile.
The pasted shell continued to step 60/Caddy activation despite those failures; service
health and effective protection are not established by this sequence.

Source follow-up preserves the safety gate, clarifies its expected endpoints, and
adds dpkg `--force-confdef`/`--force-confold` to the CrowdSec install. Deployment docs
now use a fail-fast subshell, require the approved management SSH configuration,
and provide a bounded manual reset of exactly one bootstrap-marked wildcard listener
to loopback, with backup and services stopped. Step 54 then derives the final gateway.
See the linked manual procedure for exact commands; no agent changed live services
or root configuration. ACME_EMAIL remains empty according to operator output and
must be configured separately before certificate issuance is expected.

Follow-up offline validation: 19 security/network tests passed, including mocked
dpkg option checks and execution of the documented reset against scratch files
(unmarked/duplicate listener refusal, backup preservation and unrelated YAML
preservation). Focused ShellCheck, Bash syntax validation and `git diff --check`
passed. Live reset and acceptance remain manual operator actions.

### Host Client Rewrite Correction

The operator's subsequent reset passed the listener gate but failed in step 54
with `sed: -e expression #1, char 84: unknown option to s`. A new offline test
reproduced the same error while executing the real listener/client rewrite block
against scratch files. The host-client substitution used `|` both as its delimiter
and as ERE alternation in `(url|api_url)`. It now uses `#`, with an escaped shell
end-of-line anchor. The safety gate, discovered gateway and firewall boundary are
unchanged. The test covers both client keys, optional trailing slash, preservation
of other YAML, idempotent reruns and refusal of unsupported client URLs.

After correction, all 20 security/network tests passed; CrowdSec ShellCheck, Bash
syntax validation and `git diff --check` passed. The failed run had already moved
the primary listener off loopback before failing on the client rewrite, so the
wildcard-only reset must not be repeated. Resume manually at step 54, then 60,
Caddy startup/reconciliation and acceptance; the fail-fast sequence left Caddy
stopped. No live agent actions or commits occurred.

### Live Acceptance And Local Detection Test

Operator-provided evidence on 2026-12-17 establishes host-local/edge LAPI HTTP 200,
default-bridge caller timeout (curl 28), the same results after combined Docker
restart/UFW reload, and post-reboot service/guard/listener recovery without repair.
The operator explicitly approved NetBird-interface ingress as an exception governed
by NetBird ACLs. The observed leading `wt0` accept is therefore not a failure of the
approved LAPI policy; NetBird ACL enforcement itself was not tested. This exception
does not authorize trusting forwarded headers or relaxing private application gates.

The temporary route established source identity `172.24.0.3`, baseline 200, Caddy
403 after a manual decision, and recovery 200 after deletion. Test resources were
removed. Agent-run read-only metrics confirmed five Caddy records acquired/parsed,
all whitelisted, and the test alert of kind `cscli`. Automated detection was not
established. Cleanup output still listed both wildcard routes, so the live inventory
is not the previously selected empty inventory; no agent removed those routes.

Prepared `tests/operator_crowdsec_detection.sh` for a separate manual local detection
test. It checks exact inspected whitelist v0.3/scenario v0.5 hashes, creates a fresh
client and internal-TLS route, temporarily skips the private whitelist only for that
IP AND hostname, validates before restart, and sends 15 distinct extensionless error
paths against the installed capacity-10/10s probing scenario. Acceptance requires a
matching `crowdsec`-origin alert with more than 10 events and a non-simulated automatic
ban. No manual decision is added. EXIT cleanup restores the original whitelist
file/symlink, deletes only the test IP's probing decisions, checks recovery before
releasing its container address, and removes its route. Evidence/backups are retained
under the printed `/opt/infra/caddy/.crowdsec-detection.*` directory.

Run only in an existing recovery-capable operator root shell, from the repository:

```bash
export LAPI_PROBE_IMAGE="$(docker image inspect curlimages/curl:latest --format '{{.Id}}')"
bash tests/operator_crowdsec_detection.sh
```

Five mocked orchestration tests and 20 existing provisioning tests passed;
ShellCheck, Bash syntax validation and `git diff --check` passed.
The agent prepared and validated orchestration with mocked privileged commands; no
live parser modification, restart, Docker execution or detection traffic was run by
the agent.

Operator execution on 2026-12-17 passed live automatic detection. All 15 distinct
requests returned 404 and were acquired/parsed, with zero whitelisted records and
30 scenario-bucket deliveries (deliveries are not unique request counts). Alert
2172 recorded `crowdsecurity/http-probing`, source `172.24.0.3`, 11 events,
kind/origin `crowdsec`, and a non-simulated ban decision 17604994. No manual decision
was added in this test. Cleanup reported one decision deleted, original whitelist
restored, and the temporary route/client removed after recovery. Retained evidence
and backup: `/opt/infra/caddy/.crowdsec-detection.nAFuqV`.

The agent independently confirmed alert 2172 through a read-only filtered JSON query
and no active probing decision for `172.24.0.3` (`[]`). Historical decision metadata
remains attached to the alert after removal; it does not mean the ban is active.
Thus acquisition, parsing, automatic HTTP-probing detection and automatic decision
generation passed for the controlled local test. Earlier independent operator
testing established Caddy bouncer 200/403/200 enforcement/recovery and network
lifecycle acceptance. This does not certify every scenario, route, or NetBird ACL.

### Wildcard Certificate Inventory Clarification

On 2026-12-17 the operator confirmed both wildcard certificate placeholders are
intentional and must remain during Caddy provisioning:

| Route | Certificate Names | Desired State |
|---|---|---|
| `dev-wildcard` | `*.dev.broadminde.org` | Retain and provision wildcard certificate |
| `host-wildcard` | `*.broadminde1.broadminde.org` | Retain and provision wildcard certificate |

The desired inventory is these two bootstrap-owned wildcard placeholders, with no
legacy application routes. This supersedes the earlier empty-inventory instruction
for wildcard zones and resolves the reported inventory discrepancy. Preserve the
selected `caddy.wildcards` generation for `dev` and `host`; do not deregister these
routes or suppress their generation. The source template already configures DNS-01
through acme-dns. Route presence is not evidence that both certificates have been
issued; actual certificate coverage, DNS delegations and renewal remain separate
operator verification. No live change or certificate issuance was performed by
the agent for this clarification.

### Served Wildcard Certificate Review

Non-privileged TLS checks on 2026-12-17 connected to local central Caddy on
`127.0.0.1:443` using separate SNI names beneath both zones. Both OpenSSL chain
and hostname verification checks returned `Verification: OK`:

| SAN | Issuer | Not Before (UTC) | Not After (UTC) |
|---|---|---|---|
| `*.dev.broadminde.org` | Let's Encrypt YE2 | 2026-12-02 11:17:31 | 2027-03-02 11:17:30 |
| `*.broadminde1.broadminde.org` | Let's Encrypt YE1 | 2026-12-02 03:27:30 | 2027-03-02 03:27:29 |

Public DNS queries confirmed `_acme-challenge.dev.broadminde.org` and
`_acme-challenge.broadminde1.broadminde.org` both delegate to the same acme-dns
registration. The source wildcard template configures the acmedns DNS-01 provider.
The certificates were issued before this redeployment, consistent with restored
certificate state; these checks prove current serving/trust/coverage, not fresh
issuance or renewal with the restored credentials. No acme-dns credential contents,
private keys or Docker access were used. No certificate reissuance was forced.

### ACME Contact Configuration

Operator-approved source change makes `caddy.acme_email` in the selected bootstrap
conf authoritative. Root step 60 reads it with `get_caddy_conf` and renders the
global email directive; missing/empty omits the directive and reports that the
contact email is optional, not that issuance will fail. `/opt/infra/.env` is no
longer an email input and its existing contents are not modified. Any desired old
`ACME_EMAIL` value must be moved explicitly to the YAML key. The interactive
`bootstrap-access` stage checks that same key without prompting or writing it.
acme-dns credentials remain in protected `acmedns.json`. Examples and active docs
reflect the new source of truth; archived plans retain historical examples.

No contact address was guessed or written to the active host conf. After configuring
the desired address, apply manually from an existing operator root shell:

```bash
./init.sh 60-caddy
```

This is a Caddyfile change, not a container environment change; no forced Docker
restart/recreate or certificate reissuance is required solely for this setting.

Offline validation passed: 64 central-Caddy tests (including selected-conf email
rendering, missing/empty handling, legacy environment exclusion, unchanged runtime
env files and non-prompting setup-walk checks), 20 security provisioning tests and
five detection-orchestration tests. ShellCheck and Bash syntax validation passed
for step 60 and `bootstrap-access`; `git diff --check` passed. No live provisioning,
runtime configuration write, privileged command or commit was performed by the agent.

### SSH Source Configuration

The operator approved the cloud-provider firewall as the SSH access-control
boundary and requested a bootstrap YAML setting. Added `ufw.mgmt_ssh_cidr` and
`get_ufw_conf` to the shared reader. The selected host's gitignored
`bootstrap.conf.yml` now explicitly sets `0.0.0.0/0`; the tracked example remains
empty so other hosts must choose their own policy. Step 52 reads only this YAML
key, not the previous environment/repo-root `.env` key. Missing/empty/invalid
values fail before system changes; networks are normalized for staged verification.
The enable gate handles UFW's canonical short-form all-source `allow 22/tcp` rule
and rejects missing/wrong-source/wrong-port/non-TCP rules. Existing SSH allowances
are preserved, not silently removed when the source config changes.

Read-only selected-config verification returned `ufw.mgmt_ssh_cidr=0.0.0.0/0`.
Offline checks passed: 23 security provisioning tests, 64 Caddy tests, five
detection-orchestration tests, ShellCheck, Bash syntax and `git diff --check`.
The host YAML was edited as requested; no live firewall/provisioning commands were
executed. Upstream/cloud ACL effectiveness, including public IPv6 exposure, was
not independently verified. Apply only as a manual recovery-capable operator action:

```bash
./init.sh 52-ufw
```

### One-Shot Post-UFW LAPI Recheck

After the operator reported executing step 52, prepared
`tests/operator_lapi_probes.sh` to recheck the current state in one manual run:

```bash
bash tests/operator_lapi_probes.sh
```

The script checks each service individually, discovers the default bridge gateway
separately from edge's permitted subnet/interface, verifies Caddy's edge-only
attachment/reserved IP and host-gateway mapping, requires exactly the gateway's
LAPI listener, inspects the live early INPUT hook and endpoint rules, and checks
active UFW. Host and edge must return 200; the default-bridge negative probe must
return curl 28 with HTTP 000. Caddy bouncer health and ping must succeed. NetBird
ingress remains the operator-approved exception; external/cloud/NetBird ACLs,
automated detection and certificate issuance are outside this recheck.

It resolves an already-local probe image to its immutable ID, never pulls,
restarts/reloads services or firewalls, changes routes/decisions, or repairs the
guard. Temporary containers use `--rm` and EXIT/interrupt cleanup; failed cleanup
prevents the final PASS. New orchestration tests mock every privileged command.
This new script has not been executed live by the agent; operator results remain
pending. Existing acceptance evidence above is unchanged.

Offline validation passed: 34 security/operator tests (including six new LAPI
orchestration tests) and 64 central-Caddy tests, plus ShellCheck, Bash syntax and
`git diff --check`. Tests cover topology/service/guard failures, positive HTTP
requirements, timeout versus connection/image errors, bouncer/cleanup failures,
non-root refusal, local image selection and absence of repair commands.

Operator's first one-shot run confirmed all four services active but stopped at
the mapping gate before any host/edge/non-edge probes. Its original diagnostic
did not include actual addresses, so no live gateway mismatch was established.
Corrected the probe to inspect Docker's injected IPv4 `/etc/hosts` alias directly:
`getent hosts` can prefer IPv6 and omit the valid IPv4 result. Identical duplicate
IPv4 rows are deduplicated; missing/wrong/conflicting values still fail, now with
the expected gateway and observed IPv4 addresses printed. Caddy's actual bouncer
health/ping remains required after the packet probes; no routing change is made.
All 36 security/operator regressions passed, including dual-stack/duplicate and
negative mapping cases; ShellCheck, Bash syntax and `git diff --check` passed.
Operator rerun of `bash tests/operator_lapi_probes.sh` remains pending; no live
Docker execution, service mutation or acceptance claim was made by the agent.

Operator rerun on 2026-12-17 passed the complete post-step-52 one-shot recheck:
all four services active; default bridge gateway and injected Caddy IPv4 both
`172.17.0.1`; edge `172.24.0.0/16` on `br-a93566851fef`; Caddy reservation
`172.24.0.2`; sole LAPI listener `172.17.0.1:8080`; live early INPUT guard with
loopback/edge exceptions and endpoint drop; UFW active. Host and edge returned
200, default-bridge returned HTTP 000/curl 28, and Caddy health/ping succeeded.
No service/firewall repair preceded the measurement. The NetBird exception
remains approved. The original mapping error did not establish a live IPv4
mismatch; direct injected-hosts inspection confirmed the correct value.

The UFW output retains the obsolete broad `8080/tcp` allowance from
`172.16.0.0/12` alongside the managed interface/subnet/destination allowance.
The early INPUT guard and negative packet probe establish the tested boundary
despite that legacy allowance. Review/removal is a separate operator cleanup,
not an acceptance failure. Other legacy allowances (8095, 3005, duplicate SSH)
were not evaluated or removed; provider/NetBird ACLs remain separate trust
boundaries. No agent live changes or commits occurred.

Operator completed the known LAPI firewall cleanup on 2026-12-17:
`ufw --force delete allow from 172.16.0.0/12 to any port 8080 proto tcp`
reported `Rule deleted`. The subsequent UFW listing no longer contains that broad
allowance and retains only the managed edge-interface/source-subnet/destination
allowance for LAPI. The immediate one-shot recheck passed: host/edge HTTP 200,
default-bridge HTTP 000/curl 28, correct gateway mapping/reservation/listener,
active guard/UFW/services, and successful Caddy bouncer health/ping. No guard
repair or service restart was needed. The approved NetBird exception is unchanged.
The known broad LAPI-rule cleanup is complete; unrelated allowances including
8095, 3005, 5173 and existing SSH rules were intentionally left untouched and
are not certified by this acceptance. No agent live mutation or commit occurred.
