---
name: firewall-rule
description: Inspect bootstrap app firewall policies and explain operator-only registration, owned-state recovery and private backend verification.
---

# App Firewall Policies

Bootstrap root-tier `init.d/62-firewall-rule` owns the installed executor.
Mutations are manual root operator actions, never agent sudo/Docker operations.
No broad firewall sudo grants are part of this workflow.

The executor accepts a strict versioned JSON policy, not shell fragments. Use the
shipped schema/examples and `validate`/`preview` before approved registration.
`register <app> <policy.json>` updates app-owned desired state; `deregister <app>`
retains a deny tombstone rather than exposing a listening/reused backend port.
`list`/`inspect` distinguish desired state from effective drift/unavailability.
`reconcile` restores owned state only. Never flush host tables or restore a whole
historical firewall snapshot over other managers.

Protection uses one dedicated inet nftables table with app INPUT/FORWARD hooks
ahead of observed iptables-nft filters, with atomic both-family rule replacement.
Allowed traffic still encounters Docker/UFW/NetBird/CrowdSec policy. Exact known
NetBird `wt0` external-chain INPUT/FORWARD ACCEPTs are tolerated with variable
counters under the operator-accepted NetBird-ACL trust model. The broad wt0
INPUT accept bypasses app denies; this is accepted trust, not verified exclusive
Caddy-caller isolation. Other foreign table objects still cause drift/refusal.
Native host
listeners and post-DNAT Docker forwarding are different paths. Unsupported
publication/direct-routing combinations reject, not approximate protection.

Caddy-only callers require separately configured root-owned stable identity;
the current dynamic container IP, entire bridge or NAT gateway is not proof.
Missing live inspection refuses backend activation. Cached status is not an
authorization receipt. Root-owned inspection never exposes mutation RPCs.

Private shared-ingress routes additionally require a terminal-deny Caddy
connection-source gate. DNS, certificates and firewall policy alone do not make
a hostname private. Do not own shared TCP 80/443 in an app policy. At Caddy
ingress, always allow the entire overlay and delegate peer authorization to
NetBird ACLs; on an open LAN, source-CIDR restrictions are optional. This does
not broaden native backend caller policy: Caddy-only callers still require the
separately configured root-owned stable identity above. The current native
`overlay_host_service` schema separately rejects whole-overlay CIDRs; do not
claim full-overlay native-host support until that schema is deliberately revised.
Existing upgraded sessions may outlive policy revocation.

See the provisioned stack's `docs/private-dev-routing.md` and acceptance record
for schema paths, supported transports, persistence, recovery and exact operator
checks. Do not advertise source-only or mock checks as packet-path proof.
