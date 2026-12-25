#!/usr/bin/env python3
"""Generate non-secret discovery from authoritative bootstrap paths."""

import argparse
import json
import os
from pathlib import Path
import uuid

DOCUMENTS = ("central-caddy.md", "private-dev-routing.md", "private-dev-routing-acceptance.md")


def write_if_changed(path: Path, content: bytes) -> None:
    if path.is_symlink():
        raise ValueError("refusing symlink context destination")
    if path.is_file() and path.read_bytes() == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(f".{path.name}.{uuid.uuid4().hex}.stage")
    with stage.open("xb") as target:
        target.write(content)
    os.chmod(stage, 0o644)
    os.replace(stage, path)


def install_context(source_root: Path, home: Path) -> None:
    """Install only feature-owned non-secret docs/skills, preserving extras."""
    stack = home / ".local/share/bootstrap/caddy"
    for name in DOCUMENTS:
        write_if_changed(stack / "docs" / name, (source_root / "docs" / name).read_bytes())
    write_if_changed(stack / "docs/firewall-operations.md",
                     (source_root / "init.d/62-firewall-rule/OPERATIONS.md").read_bytes())
    skills = source_root / "user/init.d/60-caddy-context/kilo/skills"
    for name in ("central-caddy", "firewall-rule"):
        for source in sorted((skills / name).rglob("*")):
            if source.is_symlink():
                raise ValueError("refusing symlink feature source")
            if source.is_file():
                destination = home / ".kilo/skills" / name / source.relative_to(skills / name)
                write_if_changed(destination, source.read_bytes())
    write_if_changed(home / ".kilo/skills/central-caddy/references/operator-guide.md",
                     (source_root / "docs/central-caddy.md").read_bytes())


def discovery(home: Path, running: bool, hostname: str, base_domain: str = "",
              portal_mode: str = "dev", wildcards: str = "") -> dict:
    stack = Path("/opt/infra/caddy")
    return {
        "version": 2,
        "hostname": hostname,
        "base_domain": base_domain,
        "portal_mode": portal_mode,
        "wildcards": wildcards.split(),
        "available": True,
        "container": {
            "name": "caddy",
            "network": "edge",
            "admin_socket": "/run/caddy-admin.sock",
            "admin_method": "docker exec caddy curl --unix-socket /run/caddy-admin.sock",
        },
        "registration": {
            "cli": "/usr/local/bin/caddy-route",
            "routes_dir": str(stack / "routes.d"),
            "commands": {
                "register": "caddy-route register <app> <file.caddy>",
                "register_private": "caddy-route register-private <app> <policy.json>",
                "validate_private": "caddy-route validate-private <app> <policy.json>",
                "deny": "caddy-route deny <app>",
                "deregister": "caddy-route deregister <app>",
                "list": "caddy-route list --json",
                "topology": "caddy-route topology --json",
                "reconcile": "caddy-route reconcile",
            },
        },
        "private_route_contract": {
            "policy_version": 1,
            "authorization": "explicit connection-source CIDRs; always allow the entire overlay and delegate peer ACLs to NetBird; terminal denial before upstream",
            "open_lan": "source-CIDR restrictions are optional on an open LAN",
            "headers": "forwarded headers are not authorization",
            "identity": "prove distinct Caddy-observed peers; never authorize a NAT gateway",
            "backend": "independent verified protection or explicit isolated-network trust",
            "revocation": "existing upgraded sessions may persist; no immediate-revocation promise",
            "acceptance": "source implementation is not operator-validated deployment",
        },
        "firewall": {
            "cli": "/usr/local/sbin/firewall-rule",
            "source_step": "init.d/62-firewall-rule",
            "privilege": "mutations are root-owned manual operator actions; no agent escalation",
            "backend": "dedicated inet nftables table alongside existing iptables-nft managers",
            "inspection": "live read-only inspection; cached snapshots cannot authorize startup",
            "shared_ingress": "app policies must not own shared TCP 80/443",
        },
        "backend_reachability": {
            "edge": "unpublished edge service trusts other edge containers unless isolated",
            "native_tcp": "requires independent INPUT protection and verified Caddy caller identity",
            "published_tcp": "requires original-DNAT/FORWARD proof; reject unsupported topology",
            "socket": "unsupported until mount, permission, restart and teardown support is verified",
        },
        "snippet_contract": {
            "public": "site blocks only; adapted hostname ownership must remain compatible",
            "private": "strict generated policy, not arbitrary snippets; no ordinary downgrade",
            "tls_default": "automatic HTTPS via acme-dns DNS-01 only; HTTP-01/TLS-ALPN-01 fallback disabled; certificate issuance is not authorization",
        },
        "static_assets": {
            "host_path": "/opt/infra/www",
            "container_mount": "/srv/www",
        },
        "documentation": {
            "path": str(stack / "docs/central-caddy.md"),
            "private_routing": str(stack / "docs/private-dev-routing.md"),
            "acceptance": str(stack / "docs/private-dev-routing-acceptance.md"),
            "firewall": str(stack / "docs/firewall-operations.md"),
        },
        "status": {
            "running": running,
            "ready": running,
            "lifecycle_note": "provisioning never starts a stopped container; operator approval required",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--hostname", required=True)
    parser.add_argument("--running", choices=("0", "1"), required=True)
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--base-domain", default="")
    parser.add_argument("--portal-mode", default="dev", choices=("dev", "image"))
    parser.add_argument("--wildcards", default="")
    args = parser.parse_args()
    if args.install:
        if os.geteuid() == 0 or args.source_root is None:
            parser.error("context installation requires a non-root caller and --source-root")
        install_context(args.source_root, args.home)
    print(json.dumps(discovery(args.home, args.running == "1", args.hostname,
                               args.base_domain, args.portal_mode, args.wildcards), indent=2))


if __name__ == "__main__":
    main()
