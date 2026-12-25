---
name: central-caddy
description: >-
  Create and register Caddy reverse-proxy snippets for apps on this host's
  central Caddy instance. USE FOR: onboarding an app to central Caddy,
  writing a .caddy snippet, registering a route with caddy-route, reverse
  proxying through Caddy, adding a subdomain for an app, serving an app
  behind Caddy, Caddyfile snippet creation. DO NOT USE FOR: operating the
   Caddy server itself (see /opt/infra/caddy/docs/central-caddy.md), non-Caddy
  reverse proxies, or Caddy on hosts without the central stack.
---

# Central Caddy — App Onboarding

Create a Caddyfile snippet and register it with the host's central Caddy
reverse proxy. The central instance handles TLS, routing, and (optionally)
CrowdSec — app snippets are site blocks only.

## Discovery

The host stack is root-provisioned at `/opt/infra/compose.yaml` (project `infra`).
The CLI is `/usr/local/bin/caddy-route`. Access requires a trusted operator in
both `admins` and `docker`; Docker access is root-equivalent. Do not escalate
from an agent session. Permission denial is not proof that Caddy is absent.
Enrollment needs a new login to activate both groups. A plain child bash inherits
old groups; `newgrp admins` activates admins only when docker is already active.
Use `id -nG` to verify the current process, not `id -nG ACCOUNT` (account database).
Shared secrets remain root:admins `0660`; never loosen permissions for discovery.

Check whether central Caddy is provisioned on this host:

```bash
cat /opt/infra/caddy/central.json
```

If the file exists, it contains the registration CLI path, snippet contract,
backend reachability patterns, and last-provisioning running status (schema 2).
This is not live health or protection evidence. Confirm access before treating
absence as unprovisioned; do not silently start a standalone public proxy.

## Snippet Contract

Public snippets are **canonical lowercase DNS site blocks on default HTTPS443**.
No HTTP/alternate listeners, catchalls, redirects or imports. Standalone adaptation
is not proof of acceptance by the registry.

**Allowed:** site blocks, `reverse_proxy`, `file_server`, `handle`, `route`,
`tls`, `header`, `respond`, matchers (`path`, `remote_ip`,
`header`, etc.)

**Forbidden:** global blocks (`{ ... }`), global options (`email`, `admin`,
`storage`, `crowdsec`). The register command validates and rejects these.

Hostname ownership and private hostname/upstream reservations are enforced, but
public snippets are not a safe-file-root or environment-secret sandbox. Only
trusted operators may register them. Central request logging replaces site logger
mappings; do not rely on per-site query-token redaction or log skipping.

**App name constraints:**
- Starts with an ASCII letter or digit; remaining characters are `[a-zA-Z0-9._-]`
- Maximum length: 128 characters (no spaces or slashes)
- Must NOT end in `-wildcard` (reserved for zone management)
- Identifies a manifest entry; re-registration updates that entry, not a route file

## TLS

Use Caddy's central automatic HTTPS without a `tls` block. Every automatically
managed public or private name uses DNS-01 through acme-dns; HTTP-01 and
TLS-ALPN-01 are disabled, so each name needs a public `_acme-challenge` CNAME to
the existing account target. Overlay DNS supplies client resolution only and does
not replace that public delegation. Missing credentials or delegation blocks
issuance rather than selecting another challenge.

A redundant explicit acme-dns policy is accepted but unnecessary:

```caddyfile
tls {
    dns acmedns /etc/caddy/acmedns.json
}
```

The reconcile merge preserves intentional per-site TLS policies and injects the
global ACME identity (email and CA) into per-site issuers. An explicit ACME policy
without acme-dns, or with HTTP/TLS-ALPN enabled, is rejected as a conflict rather
than silently rewritten. Non-ACME policies such as `internal` remain supported.
One DNS-01 provider (`acmedns`) is supported per host.

## Backend Reachability

Two patterns, in preference order:

1. **Edge network** (preferred) — app joins the `edge` Docker network;
   snippet targets container name: `reverse_proxy myapp:3000`
2. **Host-published port** (fallback) — app binds to `0.0.0.0:<port>` on the
   host; snippet targets `host.docker.internal:<port>`

These patterns establish reachability, not private access. Native host services
need INPUT protection; Docker-published services usually need FORWARD protection
after DNAT, with original published versus translated container ports handled
explicitly. DOCKER-USER is backend-specific, not a universal host firewall.
Validate both IP families, hook continuity and Caddy-only caller identity before
publication. Do not authorize every bridge container or a NAT gateway.

Private hostname access requires a terminal-deny Caddy `remote_ip` gate around
every upstream handler. DNS, wildcard TLS and backend firewall rules are not
substitutes. Always allow the entire overlay at Caddy ingress; NetBird ACLs own
peer authorization, so do not require narrower overlay client CIDRs or per-peer
allowlists. On an open LAN, source-CIDR restrictions are optional. Never trust
spoofable forwarded headers or authorize a gateway to compensate for NAT.
The Caddy schema accepts broad source ranges while preserving terminal denial
for other connection sources. This ingress policy does not broaden the native
backend caller policy, which still requires its separately verified Caddy-only
identity.
The source private contract uses `register-private APP policy.json`; the root
firewall executor supports native TCP policies and live inspection. Executable
source/offline and historical adapter evidence are recorded in the acceptance
record; redeployed-stack live and operator deployment acceptance remain pending;
ordinary public `register` is not a private-mode contract. See the bootstrap
`docs/private-dev-routing.md` and acceptance record before adopting it.

## Patterns

### A: Docker Compose app on the edge network

App's `compose.yaml`:

```yaml
services:
  myapp:
    networks:
      - edge

networks:
  edge:
    external: true
    name: edge
```

No port publishing needed — Caddy reaches the container by name.

Snippet (`myapp.caddy`):

```caddyfile
myapp.dev.broadminde.org {
    tls {
        dns acmedns /etc/caddy/acmedns.json
    }
    reverse_proxy myapp:3000
}
```

### B: Host-level dev server (Vite, etc.)

The following is a public reachability example, not private onboarding. Do not
start a non-loopback private server until effective backend protection and Caddy
reachability are proved. Native loopback is not assumed Docker-Caddy reachable.

```bash
npx vite --host 0.0.0.0 --port 5173
```

For private Vite, app-side configuration must consume an explicit allowed
hostname, pinned strict port and `wss` HMR through 443. Never set
`allowedHosts: true`. Managed socket transport is unsupported in tracked source.

Snippet:

```caddyfile
myapp.dev.broadminde.org {
    tls {
        dns acmedns /etc/caddy/acmedns.json
    }
    reverse_proxy host.docker.internal:5173
}
```

### C: Custom subdomain (not under a wildcard zone)

Requires DNS records at the provider:

```
myapp.broadminde.org                          A      <host-ip>
_acme-challenge.myapp.broadminde.org          CNAME  <acme-dns-fulldomain>
```

Snippet is the same shape, with the custom hostname.

### D: Static file server

Drop files at `/opt/infra/www/<app-name>/` on the host (mounted read-only
at `/srv/www` in the container).

Snippet:

```caddyfile
static.dev.broadminde.org {
    tls {
        dns acmedns /etc/caddy/acmedns.json
    }
    root * /srv/www/myapp
    file_server
}
```

## Registration

```bash
caddy-route register <app-name> <path/to/snippet.caddy>
caddy-route deregister <app-name>
caddy-route list
```

Sealed `/opt/infra/caddy/.route-state.json` is authoritative. Legacy `routes.d/`
files are retained and suppressed after replacement/removal; changed bytes require
migration. Missing initialized manifests must not be reconstructed from old files.
Private `deregister` and `deny` retain terminal-403 hostname/upstream tombstones;
public conversion needs a separate successful `deny`, then `convert-public`.

Registration uses adaptation and `POST /load` to the Admin API. API rejection,
desired-state rollback and durable crash recovery are different boundaries.
Do not claim automatic complete recovery or immediate upgraded-socket revocation;
check the shipped CLI, its regression results and operator recovery procedure.

Validate without registering:

```bash
docker exec caddy caddy adapt --config - --adapter caddyfile < myapp.caddy
```

## Automating in init.sh

Public registration automation requires explicit operator authorization. Discover
central Caddy, validate configured hostname and port, render both `APP_HOST` and
`APP_PORT` from the app's tracked config template, then register the immutable
rendered snippet. Reject unresolved placeholders and unsafe interpolation. Keep
rendered files in the app workspace, not global temporary directories. Missing
discovery must not silently deploy an alternative public proxy. This public
example is not a private-mode workflow.

Template (`caddy/myapp.caddy.tmpl`):

```caddyfile
${APP_HOST} {
    tls {
        dns acmedns /etc/caddy/acmedns.json
    }
    reverse_proxy host.docker.internal:${APP_PORT}
}
```

Public route teardown uses `caddy-route deregister myapp` after operator approval.
Private deregistration retains terminal denial, but teardown still requires backend
retirement and both-family direct-access proof; do not erase protection or restore
an older public upstream. Private/corrupt container recreation needs an approved
gated recovery window, not a blind restart.

## Verification

```bash
caddy-route list --json             # desired/effective inspection
docker logs caddy --tail 50         # container logs
dig +short myapp.dev.broadminde.org # DNS resolution
```

`list` also prints JSON: `effective`, `drift` or `unavailable` status, route
identities and pending flags. Exit is zero only for effective state with no pending
transaction. Pending reports have empty routes and unverified effective state;
corrupt state can fail on stderr without JSON. Inspection does not repair state.

## References

- **Operator guide**: `/opt/infra/caddy/docs/central-caddy.md` — full day-2 ops,
  TLS modes, wildcard zones, CrowdSec, teardown
- **Discovery file**: `/opt/infra/caddy/central.json` — machine-readable
  contract for this host
- **User-installed docs**: `~/.local/share/bootstrap/caddy/docs/` — copies
  installed by user `60-caddy-context`, not proof of live installed consistency
- **Historical spec**: `git show 4019187:_plans/central-caddy.md` in the bootstrap checkout —
  design rationale only; old home-directory paths are not current instructions
