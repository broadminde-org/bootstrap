# Private Dev Fixture

Status: source implemented with point-in-time host-TCP preflight; live acceptance
is pending. On 2026-12-14 offline integration passed 22 dev/preflight/fixture tests,
and a clean scratch dependency install and Vite/ws imports passed. No server,
browser/HMR check or live probe was run. This fixture
does not register dev runner, Caddy or firewall state. Loopback remains the default
and requires no inspection. Caller assertions cannot bypass inspection. Loopback does not
establish Docker-to-host reachability or remote private-route acceptance.

Explicit `PRIVATE_DEV_TRANSPORT=host_tcp` supports only numeric RFC1918/CGNAT
IPv4 or ULA IPv6 binds, with distinct `PRIVATE_DEV_FRONTEND_APP` and
`PRIVATE_DEV_API_APP` policy IDs. Wildcards, public addresses, socket and published
transports refuse. API and Vite each freshly inspect BOTH policy endpoints using
the fixed `/usr/local/sbin/firewall-rule inspect APP --json` command before
listening. No configurable command, cached status or caller preflight boolean is
accepted. Each report must be authoritative version 1, protected, freshly
observed, exact TCP port, `caddy_host_backend`, no tombstone/pending journal, and
the same root-reserved Caddy caller address/interface for both policies.

Non-loopback startup also requires `FRONTEND_CADDY_APP`, `API_CADDY_APP` and a
distinct canonical `PRIVATE_DEV_API_HOSTNAME` (frontend uses
`PRIVATE_DEV_HOSTNAME`). Each API/Vite startup freshly executes the fixed
host `/usr/local/bin/caddy-route list --json` read-only query with bounded
timeout and controlled environment. It requires `status=effective`, explicit
`pending_recovery=false` and `pending_provision=false`, and exactly one row for
each app: `intent=private`, policy version 1, configured hostname and upstream
`{transport:host_tcp, host:BIND_ADDRESS, port:configured-port}`. Both private
routes require the same nonempty ingress source allowlist, normally the entire
overlay for Caddy ingress; NetBird ACLs own peer authorization. Missing fields,
public routes,
wrong host/port, drift, uncertainty or subprocess failure refuse startup.

The coordinator-owned Caddy engine must reserve each private host-TCP port
against ALL public proxy aliases and keep `list` read-only. Caddy-only firewall
permission alone is insufficient: a public Caddy route could otherwise invoke
the backend. The separately gated API hostname reserves its direct port while
the frontend API proxy remains a local trusted path, subject to the coordinator's
firewall loopback contract. No cached route receipt authorizes startup. This
fixture cannot independently prove alias reservation from list rows and requires
the engine's enforcement plus operator validation.

This is **point-in-time inspection, not continuous protection proof or deployment
acceptance**. Root static caller reservation is a prerequisite. Policy loss after
inspection, startup race, active connection revocation and lifecycle enforcement
remain operator acceptance gaps; the fixture does not monitor or mutate policy.
The `dev` package alias runs Vite with `FRONTEND_DIR=.`. Source generic runner
integration is frontend-only; no live service installation was performed.

`.env.example` owns `PRIVATE_DEV_HOSTNAME`, bind address and pinned frontend/API
ports. Vite consumes explicit allowedHosts, strictPort, API/WS proxy and
hostname/wss/443 HMR settings. The HTTPS HMR endpoint is deliberately not
provided by this fixture alone; real HMR acceptance requires approved Caddy
staging and a browser check. `hmr-content.js` is the visible editable marker.

The early Vite plugin counts every frontend HTTP request (HTML, static, proxy,
error paths) and upgrade attempt including HMR. Its independent
`/__fixture/frontend-counters` observation endpoint is uncounted and carries a
per-instance UUID. Inherited `HOSTNAME` is ignored; explicit inherited
`PRIVATE_DEV_HOSTNAME` takes precedence over the env file for both Node and Vite.

The API exposes uncounted `/api/counters` observations, counted `/healthz`,
`/api/test`, rejected HTTP requests, WebSocket upgrade attempts, rejected upgrade
paths, established connections and messages. Process instance identity detects
restart across counter snapshots. These are test counters, not authentication.

`acceptance-probe.mjs` consumes `.probe.env.example` configuration supplied by
the operator. It emits JSON lines with timestamp, supplied vantage/source/family,
expected/observed HTTP and WS outcomes, before/after counters and separately
labelled API/frontend evidence and deltas. `EXPECTED_WS_STATUS` is mandatory;
rejected upgrades must match it exactly, including explicitly intended 404 or
redirect cases. Both independent API and frontend counter endpoints must be
reachable from a trusted observer; remote
or inaccessible counter collection requires a later coordinator harness.
Missing/unavailable observers, restarts, negative deltas, timeout and transport failure never count as
proof of upstream denial. Isolate the fixture from concurrent requests. A source
label is not measured source identity; no family-specific routing is enforced
by this probe. Use separate authorized, unauthorized and non-overlay runs,
including forwarded-header spoofing and both IP families, only after approval.
The probe does not test browser HMR, SNI mismatch or HTTP/3.

Official metadata fetched December 14, 2026:

- Vite `8.4.2`: https://registry.npmjs.org/vite/latest
- ws `8.23.2`: https://registry.npmjs.org/ws/latest

Direct dependencies are exactly pinned and `package-lock.json` is shipped.
An approved clean scratch `npm ci --ignore-scripts --no-audit --no-fund` installed
43 packages and verified Vite 8.4.2/ws 8.23.2 imports without starting servers.
This proves dependency installation, not runtime or remote acceptance. Node engine minimum follows
Vite metadata; the manifest conservatively requires Node >=22.12.0.

Adjacent `private-dev-fixture.test.mjs` is node:test source for exported
validation/config hooks and wiring strings, not browser or runtime acceptance.
Operator setup, teardown, policy inspection, routing and lifecycle commands are
owned by the coordinator and intentionally absent here.
