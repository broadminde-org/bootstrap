#!/usr/bin/python3
"""Constrained Caddy registry. No privileged operations or runtime test overrides.

Disk and Admin API cannot commit atomically. The fsynced journal retains a
safe recovery generation until the load has been verified and disk committed.
An interrupted transaction is compensated, never inferred successful from a hash.

Supported public compatibility subset: canonical DNS sites on default HTTPS
:443, with ordinary site handlers and per-site TLS automation. Alternate ports,
catchalls, redirects, imports and ambiguous host/listener forms require explicit
operator migration; this engine does not claim blanket legacy compatibility.
Provision hooks require CADDY_ROUTE_LOCK_FD inherited from the caller holding
.routes.lock. Run begin before managed changes, then finish or abort, with no
ordinary CLI calls in between. First installation without Caddyfile cannot begin.
Private host_tcp ports (including deny tombstones) cannot be targeted by any
public proxy alias. Unresolved public upstreams require migration while such
reservations exist. Only explicit rebind may change private upstream identities,
retaining old host port reservations; this registry
does not prove edge_tcp isolation or native-backend firewall enforcement.
Persisted manifests carry a checksum. Once the durable initialization marker
exists, loss of the manifest is an error, never permission to reimport legacy
public files. Only a valid pending recovery journal can reconstruct lost state.
"""

import argparse
import base64
import copy
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import uuid
from contextlib import contextmanager

LIMIT = 4 * 1024 * 1024
APP = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")


class RouteError(ValueError):
    """Invalid policy, unsafe registry, or unverified effective state."""


def fail(message: str) -> None:
    raise RouteError(message)


def pairs(items: list) -> dict:
    result = {}
    for key, value in items:
        if key in result:
            fail("duplicate JSON key")
        result[key] = value
    return result


def decode_value(data: bytes):
    return json.loads(data, object_pairs_hook=pairs,
                      parse_constant=lambda _: fail("nonfinite JSON value"))


def decode(data: bytes) -> dict:
    value = decode_value(data)
    if not isinstance(value, dict) or "error" in value:
        fail("expected JSON object, not API error")
    return value


def encoded(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def seal_journal(payload: dict) -> dict:
    return {**payload, "checksum": hashlib.sha256(encoded(payload)).hexdigest()}


def verify_journal(journal: dict) -> None:
    payload = {key: value for key, value in journal.items() if key != "checksum"}
    if journal.get("checksum") != hashlib.sha256(encoded(payload)).hexdigest():
        fail("journal integrity failure; retain protection, operator recovery required")


def snapshot(path: Path) -> bytes:
    """Bounded regular-file capture; reject symlinks in every component."""
    path = Path(os.path.abspath(path))
    directory = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "rb") as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > LIMIT:
            fail("input must be a bounded regular file")
        data = source.read(LIMIT + 1)
        after = os.fstat(source.fileno())
        if len(data) > LIMIT or (before.st_size, before.st_mtime_ns,
                                before.st_ctime_ns) != (
                after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            fail("input changed during capture")
    return data


def hostname(value: str) -> str:
    if not isinstance(value, str) or value != value.lower() or len(value) > 253:
        fail("hostname must be canonical lowercase DNS name")
    labels = value.split(".")
    if len(labels) < 2 or not all(LABEL.fullmatch(x) for x in labels):
        fail("ambiguous hostname: aliases, ports, schemes and wildcards unsupported")
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return value
    fail("IP hostnames unsupported")


def app_name(value: str, managed: bool = False) -> str:
    if not APP.fullmatch(value) or (value.endswith("-wildcard") and not managed):
        fail("invalid or reserved app name")
    return value


def policy(value: dict) -> dict:
    if set(value) != {"version", "hostname", "allowed_sources", "upstream"}:
        fail("private policy requires exactly version, hostname, allowed_sources, upstream")
    if type(value["version"]) is not int or value["version"] != 1:
        fail("unsupported private version")
    host = hostname(value["hostname"])
    sources = value["allowed_sources"]
    if not isinstance(sources, list) or len(sources) > 256:
        fail("allowed_sources must be a bounded list; empty disables source gating")
    normalized = []
    for source in sources:
        if not isinstance(source, str):
            fail("source must be an IP or canonical CIDR")
        network = ipaddress.ip_network(source, strict=True)
        if network.is_unspecified or network.is_multicast or network.is_loopback:
            fail("unsupported authorization source")
        normalized.append(str(network))
    if len(set(normalized)) != len(normalized):
        fail("duplicate authorization source")
    upstream = value["upstream"]
    if not isinstance(upstream, dict) or set(upstream) != {"transport", "host", "port"}:
        fail("upstream requires exactly transport, host, port")
    transport, target, port = (upstream[x] for x in ("transport", "host", "port"))
    if not isinstance(target, str):
        fail("upstream host must be a string")
    if type(port) is not int or not 1 <= port <= 65535:
        fail("invalid upstream port")
    if transport == "host_tcp":
        address = ipaddress.ip_address(target)
        if address.is_unspecified or address.is_multicast or address.is_loopback:
            fail("host_tcp requires explicit Caddy-reachable configured address")
        target = str(address)
    elif transport == "edge_tcp":
        if not isinstance(target, str) or not LABEL.fullmatch(target):
            fail("edge_tcp requires a single canonical service DNS label")
    else:
        fail("unsupported transport; operator firewall/isolation validation required")
    return {"version": 1, "hostname": host,
            "allowed_sources": sorted(normalized),
            "upstream": {"transport": transport, "host": target, "port": port}}


def private_snippet(entry: dict) -> str:
    p = policy(entry["policy"])
    host = p["hostname"]
    if entry["intent"] == "deny":
        return f'{host} {{\n respond "Forbidden" 403\n}}\n'
    target = p["upstream"]["host"]
    if ":" in target:
        target = f"[{target}]"
    port = p["upstream"]["port"]
    if not p["allowed_sources"]:
        return f"{host} {{\n reverse_proxy {target}:{port}\n}}\n"
    sources = " ".join(p["allowed_sources"])
    return (f"{host} {{\n @authorized remote_ip {sources}\n"
            f" handle @authorized {{\n reverse_proxy {target}:{port}\n }}\n"
            ' handle {\n respond "Forbidden" 403\n }\n}\n')


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def host_tcp_ports(state: dict) -> set[int]:
    return {port for entry in state["entries"].values()
            if entry["intent"] != "public"
            for port in entry.get("reserved_host_ports", [])} | {entry["policy"]["upstream"]["port"]
            for entry in state["entries"].values()
            if entry["intent"] != "public"
            and entry["policy"]["upstream"]["transport"] == "host_tcp"}


def public_upstreams(value, reserved: set[int]) -> list[dict]:
    """Conservative static-port ownership; never resolve aliases or headers."""
    endpoints = []
    for node in walk(value):
        if node.get("handler") != "reverse_proxy":
            continue
        upstreams = node.get("upstreams")
        if "dynamic_upstreams" in node or not isinstance(upstreams, list) or not upstreams:
            if reserved:
                fail("migration required: unresolved public upstream with private host_tcp reservation")
            endpoints.append({"unresolved": True})
            continue
        for upstream in upstreams:
            if reserved and (not isinstance(upstream, dict)
                             or set(upstream) - {"dial", "max_requests"}):
                fail("migration required: unsupported public upstream resolution with private host_tcp reservation")
            dial = upstream.get("dial") if isinstance(upstream, dict) else None
            match = re.fullmatch(r"(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+):([0-9]{1,5})", dial) if isinstance(dial, str) else None
            if not match or not 1 <= int(match[2]) <= 65535:
                if reserved:
                    fail("migration required: dynamic/ambiguous public dial with private host_tcp reservation")
                endpoints.append({"unresolved": True})
                continue
            host, port = match[1], int(match[2])
            if host.startswith("["):
                try:
                    host = str(ipaddress.IPv6Address(host[1:-1]))
                except ValueError:
                    if reserved:
                        fail("migration required: ambiguous public upstream address")
                    endpoints.append({"unresolved": True})
                    continue
            if port in reserved:
                fail("migration required: public proxy port conflicts with private host_tcp backend (aliases cannot prove distinct endpoints)")
            endpoint = {"host": host.lower(), "port": port}
            if endpoint not in endpoints:
                endpoints.append(endpoint)
    return endpoints


def assert_public_backend_ownership(state: dict, config: dict) -> None:
    reserved = host_tcp_ports(state)
    if not reserved:
        return
    private_hosts = {entry["policy"]["hostname"] for entry in state["entries"].values()
                     if entry["intent"] != "public"}
    for server in config.get("apps", {}).get("http", {}).get("servers", {}).values():
        for route in server.get("routes", []):
            names = [name for match in route.get("match", []) for name in match.get("host", [])]
            if names and all(name in private_hosts for name in names):
                continue
            if any(name in private_hosts for name in names):
                fail("private/public route ownership coalesced ambiguously")
            public_upstreams(route, reserved)


def claims(config: dict, managed: bool = False, placeholders_only: bool = False) -> set:
    """Deliberately narrow site/listener subset, not an ordering heuristic."""
    servers = config.get("apps", {}).get("http", {}).get("servers", {})
    hosts = set()
    for server in servers.values():
        if server.get("listen") != [":443"]:
            fail("migration required: only default HTTPS :443 sites supported")
        if server.get("trusted_proxies"):
            fail("trusted forwarded source unsupported")
        for route in server.get("routes", []):
            matches = route.get("match", [])
            if len(matches) != 1 or set(matches[0]) != {"host"}:
                fail("migration required: catchall/conditional site ownership")
            names = matches[0]["host"]
            if not names:
                fail("empty host claim")
            if placeholders_only or (managed and any(name.startswith("*.") for name in names)):
                for node in walk(route.get("handle", [])):
                    if node.get("handler") not in (None, "subroute", "static_response"):
                        fail("managed wildcard must be terminal-only, no upstream")
            for name in names:
                if name.startswith("*.") and managed:
                    hostname(name[2:])
                else:
                    hostname(name)
                if name in hosts:
                    fail("duplicate hostname within snippet")
                hosts.add(name)
            for node in walk(route.get("handle", [])):
                if node.get("handler") == "vars" and (
                        "log_skip" in node or "access_logger_names" in node):
                    fail("request logging is centrally owned; snippet overrides unsupported")
                if "host" in node or "listen" in node:
                    fail("migration required: nested host/listener matcher")
                if node.get("handler") == "static_response" and (
                        "Location" in node.get("headers", {}) or
                        "location" in node.get("headers", {})):
                    fail("migration required: redirect routes unsupported")
    if not hosts:
        fail("snippet has no supported site")
    return hosts


def enforce_dns01_policies(policies: list, description: str) -> None:
    """Require acme-dns and explicitly disable every non-DNS ACME solver."""
    for automation in policies:
        if not isinstance(automation, dict) or not isinstance(automation.get("issuers", []), list):
            fail(f"{description}: malformed TLS automation policy")
        for issuer in automation.get("issuers", []):
            if not isinstance(issuer, dict):
                fail(f"{description}: malformed TLS issuer")
            if issuer.get("module") not in {"acme", "zerossl"}:
                continue
            challenges = issuer.get("challenges")
            if not isinstance(challenges, dict):
                fail(f"{description}: ACME requires acme-dns DNS-01; missing DNS provider is not permitted")
            # Caddy's Caddyfile adapter emits the canonical JSON tls-alpn key;
            # accept the legacy underscore spelling without retaining both.
            if "tls_alpn" in challenges:
                if "tls-alpn" in challenges:
                    fail(f"{description}: duplicate TLS-ALPN challenge configuration")
                challenges["tls-alpn"] = challenges.pop("tls_alpn")
            dns = challenges.get("dns")
            provider = dns.get("provider") if isinstance(dns, dict) else None
            if not isinstance(provider, dict) or provider.get("name") != "acmedns":
                fail(f"{description}: ACME requires acme-dns DNS-01; missing DNS provider is not permitted")
            for challenge_name in ("http", "tls-alpn"):
                challenge = challenges.get(challenge_name)
                if challenge is not None and (
                        not isinstance(challenge, dict) or challenge.get("disabled") is not True):
                    fail(f"{description}: explicit {challenge_name} challenge conflicts with DNS-01-only policy; remove it")
                # Caddy already omits non-DNS challenges when only DNS is
                # configured. Do not synthesize disabled objects the adapter
                # would omit again, or effective comparison can never converge.


def normalize_dns01_policies(policies: list) -> None:
    """Normalize existing DNS-01 policies without rejecting legacy issuers."""
    for automation in policies:
        if not isinstance(automation, dict) or not isinstance(automation.get("issuers", []), list):
            continue
        for issuer in automation.get("issuers", []):
            if not isinstance(issuer, dict) or issuer.get("module") not in {"acme", "zerossl"}:
                continue
            challenges = issuer.get("challenges")
            if not isinstance(challenges, dict):
                continue
            if "tls_alpn" in challenges and "tls-alpn" not in challenges:
                challenges["tls-alpn"] = challenges.pop("tls_alpn")
            dns = challenges.get("dns")
            provider = dns.get("provider") if isinstance(dns, dict) else None
            if not isinstance(provider, dict) or provider.get("name") != "acmedns":
                continue


def validate_dns01_default(global_config: dict) -> None:
    """Require one unambiguous subject-less central DNS-01 ACME default."""
    policies = global_config.get("apps", {}).get("tls", {}).get("automation", {}).get("policies")
    if not isinstance(policies, list):
        fail("central Caddyfile requires a subject-less acme-dns DNS-01 default; apply root-tier 60-caddy")
    defaults = [policy for policy in policies
                if isinstance(policy, dict) and not policy.get("subjects")]
    if len(defaults) != 1:
        fail("central Caddyfile requires exactly one subject-less acme-dns DNS-01 default")
    enforce_dns01_policies(policies, "central TLS policy")
    if not any(issuer.get("module") == "acme" for issuer in defaults[0].get("issuers", [])):
        fail("central default TLS policy requires an ACME issuer using acme-dns DNS-01")


def merge(global_config: dict, app_config: dict, require_dns_default: bool = True) -> dict:
    result = copy.deepcopy(global_config)
    if require_dns_default:
        validate_dns01_default(result)
    else:
        normalize_dns01_policies(result.get("apps", {}).get("tls", {}).get(
            "automation", {}).get("policies", []))
    if result.get("apps", {}).get("http", {}).get("servers"):
        fail("central Caddyfile must contain global options only")
    for key, value in app_config.items():
        if key != "apps":
            fail("snippet changed global configuration")
        for name, settings in value.items():
            if name not in {"http", "tls"}:
                fail("unsupported snippet app")
            if name == "http":
                result.setdefault("apps", {})[name] = copy.deepcopy(settings)
            else:
                if set(settings) - {"automation"}:
                    fail("unsupported snippet TLS configuration")
                base = result.setdefault("apps", {}).setdefault("tls", {})
                gp = base.setdefault("automation", {}).get("policies", [])
                ap = copy.deepcopy(settings.get("automation", {}).get("policies", []))
                if require_dns_default:
                    enforce_dns01_policies(ap, "site TLS policy")
                else:
                    normalize_dns01_policies(ap)
                identity = {}
                for p in gp:
                    for issuer in p.get("issuers", []):
                        if issuer.get("module") in {"acme", "zerossl"}:
                            identity.update({k: issuer[k] for k in ("email", "ca") if k in issuer})
                default_issuers = [issuer for p in gp if not p.get("subjects")
                                   for issuer in p.get("issuers", [])
                                   if issuer.get("module") in {"acme", "zerossl"}]
                for p in ap:
                    if require_dns_default and p.get("subjects") and not p.get("issuers"):
                        # Caddy's private auto-HTTPS adapter creates an empty
                        # subject policy. Left empty it suppresses the central
                        # default and permits HTTP/TLS-ALPN fallback. Explicitly
                        # inherit DNS-01 only in the strict candidate; legacy
                        # admission/rollback must retain the prior live shape.
                        if not default_issuers:
                            fail("site TLS policy cannot inherit a DNS-01 default")
                        p["issuers"] = copy.deepcopy(default_issuers)
                        enforce_dns01_policies([p], "inherited site TLS policy")
                    for issuer in p.get("issuers", []):
                        if issuer.get("module") in {"acme", "zerossl"}:
                            issuer.update(identity)
                base["automation"]["policies"] = ap + gp
    for server in result.get("apps", {}).get("http", {}).get("servers", {}).values():
        server["strict_sni_host"] = True
        # Replace site-level mappings/skips; all requests, including denials,
        # use the central HTTP logger. Keep Caddy's credential redaction default.
        server["logs"] = {"default_logger_name": "access"}
    return result


def assert_gate(config: dict, entry: dict) -> None:
    """Check adapter output, including inherited matcher on proxy descendants."""
    ranges = entry["policy"]["allowed_sources"]
    proxies, denials, branches = [], [], []

    def visit(value, authorized=False):
        if isinstance(value, list):
            for child in value:
                visit(child, authorized)
        elif isinstance(value, dict):
            if value.get("handler") not in (None, "subroute", "reverse_proxy", "static_response"):
                fail("unexpected handler in constrained private gate")
            routes = value.get("routes", [])
            if any(any("remote_ip" in m for m in r.get("match", [])) for r in routes):
                branches.append(routes)
            match = value.get("match", [])
            if match:
                if any("remote_ip" in m for m in match):
                    if match != [{"remote_ip": {"ranges": ranges}}]:
                        fail("generated authorization matcher changed")
                    authorized = True
            if value.get("handler") == "reverse_proxy":
                if not authorized or entry["intent"] == "deny":
                    fail("upstream outside authorization gate")
                proxies.append(value)
            if value.get("handler") == "static_response":
                if str(value.get("status_code")) != "403" or authorized:
                    fail("generated denial changed")
                denials.append(value)
            for key, child in value.items():
                if key != "match":
                    visit(child, authorized)

    visit(config.get("apps", {}).get("http", {}).get("servers", {}),
          authorized=not ranges and entry["intent"] != "deny")
    expected_denials = int(entry["intent"] == "deny" or bool(ranges))
    if len(denials) != expected_denials or len(proxies) != (entry["intent"] == "private"):
        fail("generated gate must have the expected terminal denial and optional authorized proxy")
    if entry["intent"] == "private":
        if not ranges:
            if branches:
                fail("ungated route must not contain a source matcher")
        elif len(branches) != 1 or len(branches[0]) != 2:
            fail("unsupported adapted gate branch ordering")
        if ranges:
            allowed, denied = branches[0]
            if (allowed.get("match") != [{"remote_ip": {"ranges": ranges}}]
                    or denied.get("match") or not allowed.get("group")
                    or allowed.get("group") != denied.get("group")):
                fail("authorization and terminal denial must be exclusive ordered handles")
        target = entry["policy"]["upstream"]["host"]
        target = f"[{target}]" if ":" in target else target
        expected = f"{target}:{entry['policy']['upstream']['port']}"
        if proxies[0].get("upstreams") != [{"dial": expected}]:
            fail("adapted upstream identity changed")


class DockerBoundary:
    """Fixed container commands; all config/API payloads streamed over stdin."""

    def command(self, args: list, data: bytes = b"") -> bytes:
        try:
            result = subprocess.run(["docker", "exec", "-i", "caddy", *args],
                                    input=data, capture_output=True, timeout=60,
                                    check=True)
        except (OSError, subprocess.SubprocessError) as error:
            diagnostic = "Caddy command failed; effective state unverified"
            stdout = getattr(error, "output", b"") or b""
            stderr = getattr(error, "stderr", b"") or b""
            details = []
            for output in (stdout, stderr):
                if not isinstance(output, bytes):
                    continue
                for raw_line in output[-16384:].decode("utf-8", "replace").splitlines():
                    try:
                        line = json.loads(raw_line)
                    except json.JSONDecodeError:
                        line = raw_line
                    if isinstance(line, dict):
                        text = str(line.get("error", line.get("msg", "")))
                        if (line.get("level") in {"error", "fatal", "panic"}
                                or "error" in line or "error" in text.lower()):
                            details.append(text[:1000])
                    elif output is stdout:
                        details.append(str(line)[:1000])
            if details:
                diagnostic += ": " + " | ".join(details[-5:])
            raise RouteError(diagnostic) from error
        if len(result.stdout) > LIMIT:
            fail("Caddy response too large")
        return result.stdout

    def host_command(self, args: list) -> bytes:
        """Run a fixed Docker inspection command without environment overrides."""
        try:
            result = subprocess.run(["docker", *args], stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=60, check=True)
        except (OSError, subprocess.SubprocessError) as error:
            raise RouteError("Docker inspection failed; topology unverified") from error
        if len(result.stdout) > LIMIT:
            fail("Docker inspection response too large")
        return result.stdout

    @staticmethod
    def topology_ipv4(value, description: str) -> str:
        if not isinstance(value, str):
            fail(f"{description} must be a numeric IPv4 address")
        try:
            address = ipaddress.ip_address(value)
        except ValueError as error:
            raise RouteError(f"{description} must be a numeric IPv4 address") from error
        if (not isinstance(address, ipaddress.IPv4Address) or address.is_unspecified
                or address.is_loopback or address.is_multicast):
            fail(f"{description} must be a numeric IPv4 address")
        return str(address)

    def topology(self) -> dict:
        """Freshly inspect only the native-backend topology, returning no raw payload."""
        container = decode_value(self.host_command(
            ["inspect", "caddy", "--format",
             '{"Running":{{json .State.Running}},"Networks":{{json .NetworkSettings.Networks}}}']))
        if not isinstance(container, dict) or container.get("Running") is not True:
            fail("Caddy container is not running")

        networks = container.get("Networks")
        if not isinstance(networks, dict) or set(networks) != {"edge"}:
            fail("Caddy must be attached only to edge")
        attachment = networks["edge"]
        if not isinstance(attachment, dict) or not isinstance(attachment.get("IPAMConfig"), dict):
            fail("Caddy edge attachment requires static IPv4 configuration")
        caddy_address = self.topology_ipv4(
            attachment.get("IPAddress"), "Caddy edge address")
        static_address = self.topology_ipv4(
            attachment["IPAMConfig"].get("IPv4Address"), "Caddy static edge address")
        if caddy_address != static_address:
            fail("Caddy edge address differs from its static IPv4 configuration")
        caddy_network_id = attachment.get("NetworkID")
        if (not isinstance(caddy_network_id, str)
                or not re.fullmatch(r"[0-9a-f]{64}", caddy_network_id)):
            fail("Caddy edge network identity is malformed")
        caddy_network = decode_value(self.host_command(
            ["network", "inspect", caddy_network_id, "--format",
             '{"Id":{{json .Id}},"Driver":{{json .Driver}},"Options":{{json .Options}}}']))
        if (not isinstance(caddy_network, dict)
                or caddy_network.get("Id") != caddy_network_id
                or caddy_network.get("Driver") != "bridge"):
            fail("Caddy edge network identity or driver is invalid")
        caddy_options = caddy_network.get("Options")
        if not isinstance(caddy_options, dict):
            fail("Caddy edge network options are malformed")
        caddy_interface = caddy_options.get(
            "com.docker.network.bridge.name", f"br-{caddy_network_id[:12]}")
        if (not isinstance(caddy_interface, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", caddy_interface)):
            fail("Caddy edge interface name is invalid")

        default_bridge = decode_value(self.host_command(
            ["network", "inspect", "bridge", "--format",
             '{"IPAMConfig":{{json .IPAM.Config}},"Id":{{json .Id}},"Options":{{json .Options}}}']))
        if not isinstance(default_bridge, dict):
            fail("default bridge metadata is malformed")
        configs = default_bridge.get("IPAMConfig")
        if not isinstance(configs, list):
            fail("default bridge IPAM configuration is malformed")
        gateways = []
        for entry in configs:
            if not isinstance(entry, dict):
                fail("default bridge IPAM configuration is malformed")
            gateway = entry.get("Gateway")
            if gateway in (None, ""):
                continue
            try:
                parsed = ipaddress.ip_address(gateway)
            except (ValueError, TypeError) as error:
                raise RouteError("default bridge gateway must be numeric") from error
            if isinstance(parsed, ipaddress.IPv4Address) and not parsed.is_unspecified:
                gateways.append(str(parsed))
        if len(gateways) != 1:
            fail("default bridge must have exactly one IPv4 gateway")
        gateway = gateways[0]

        network_id = default_bridge.get("Id")
        if (not isinstance(network_id, str)
                or not re.fullmatch(r"[0-9a-f]{12,64}", network_id)):
            fail("default bridge identity is malformed")
        options = default_bridge.get("Options")
        if not isinstance(options, dict):
            fail("default bridge options are malformed")
        explicit_interface = options.get("com.docker.network.bridge.name")
        interface = explicit_interface if explicit_interface else f"br-{network_id[:12]}"
        if (not isinstance(interface, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}", interface)):
            fail("default bridge interface name is invalid")

        mappings = []
        hosts = self.command(["cat", "/etc/hosts"]).decode("utf-8")
        for line in hosts.splitlines():
            fields = line.split("#", 1)[0].split()
            if "host.docker.internal" not in fields[1:]:
                continue
            try:
                parsed = ipaddress.ip_address(fields[0])
            except ValueError as error:
                raise RouteError("host.docker.internal mapping must be numeric") from error
            if isinstance(parsed, ipaddress.IPv4Address) and not parsed.is_unspecified:
                mappings.append(str(parsed))
        if len(mappings) != 1:
            fail("host.docker.internal must have exactly one IPv4 mapping")
        if gateway != mappings[0]:
            fail("default bridge gateway differs from host.docker.internal mapping")
        return {"version": 1, "default_bridge_gateway": gateway,
                "default_bridge_interface": interface,
                "caddy_network": "edge", "caddy_address": caddy_address,
                "caddy_interface": caddy_interface, "host_gateway": mappings[0]}

    def adapt(self, text: str | None) -> dict:
        args = ["caddy", "adapt", "--config",
                "/etc/caddy/Caddyfile" if text is None else "-", "--adapter", "caddyfile"]
        return decode(self.command(args, b"" if text is None else text.encode()))

    def effective(self) -> dict:
        return decode(self.command(["curl", "-fsS", "--unix-socket",
                                    "/run/caddy-admin.sock", "http://localhost/config/"]))

    def load(self, config: dict) -> None:
        self.command(["curl", "-fsS", "-o", "-", "--unix-socket", "/run/caddy-admin.sock",
                      "-X", "POST", "-H", "Content-Type: application/json",
                      "--data-binary", "@-", "http://localhost/load"], encoded(config))
        if self.effective() != config:
            fail("load not verified by full effective configuration")


class Registry:
    def __init__(self, root: Path, boundary) -> None:
        self.root, self.boundary = root, boundary

    @contextmanager
    def locked(self):
        # Caddyfile may be missing after interrupted provisioning. Validate the
        # directory walk without requiring that file before journal recovery.
        directory = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in Path(os.path.abspath(self.root)).parts[1:]:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                dir_fd=directory)
                os.close(directory)
                directory = child
        finally:
            os.close(directory)
        lock_path = self.root / ".routes.lock"
        inherited = os.environ.get("CADDY_ROUTE_LOCK_FD")
        opened = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o660)
        fd = opened
        try:
            if inherited is not None:
                if not inherited.isdecimal() or int(inherited) < 3:
                    fail("invalid inherited lock descriptor")
                supplied = os.fstat(int(inherited))
                actual = os.fstat(opened)
                if (supplied.st_dev, supplied.st_ino) != (actual.st_dev, actual.st_ino):
                    fail("inherited descriptor is not .routes.lock")
                fd = int(inherited)
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                fail("unsafe lock")
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            # Do not unlock/close the provisioner's shared open description.
            os.close(opened)

    def read(self, name: str, default: dict) -> dict:
        try:
            value = decode(snapshot(self.root / name))
        except FileNotFoundError:
            if name == ".route-state.json" and self.initialized():
                fail("initialized route manifest missing; valid journal recovery or operator intervention required")
            return default
        if name == ".route-state.json":
            if set(value) != {"version", "entries", "legacy", "checksum"}:
                fail("unsealed/invalid route manifest; explicit operator migration required")
            verify_journal(value)
            value = {key: item for key, item in value.items() if key != "checksum"}
            self.validate_state(value)
        return value

    def initialized(self) -> bool:
        try:
            marker = decode(snapshot(self.root / ".route-initialized"))
        except FileNotFoundError:
            return False
        if set(marker) != {"version"} or type(marker["version"]) is not int or marker["version"] != 1:
            fail("corrupt route initialization marker; retain protection")
        return True

    def mark_initialized(self) -> None:
        if not self.initialized():
            self.write(".route-initialized", {"version": 1})

    def write(self, name: str, value: dict) -> None:
        if name == ".route-state.json":
            self.validate_state(value)
            value = seal_journal(value)
        payload = encoded(value)
        if len(payload) > LIMIT:
            fail("registry generation exceeds bounded storage")
        temporary = self.root / (".route-stage-" + uuid.uuid4().hex)
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o660)
        os.fchmod(fd, 0o660)
        with os.fdopen(fd, "wb") as target:
            target.write(payload)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, self.root / name)
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def validate_state(self, state: dict) -> None:
        if (not isinstance(state, dict) or set(state) != {"version", "entries", "legacy"}
                or type(state["version"]) is not int or state["version"] != 1):
            fail("corrupt registry; retain effective gate")
        if not isinstance(state["entries"], dict):
            fail("corrupt entries")
        if not isinstance(state["legacy"], dict) or not all(
                isinstance(k, str) and isinstance(v, str)
                for k, v in state["legacy"].items()):
            fail("corrupt legacy migration metadata")
        for app in state["legacy"]:
            app_name(app, managed=True)
        for app, entry in state["entries"].items():
            app_name(app, managed=True)
            if not isinstance(entry, dict):
                fail("corrupt entry")
            if entry.get("intent") in ("private", "deny"):
                if set(entry) not in ({"intent", "policy"},
                                      {"intent", "policy", "reserved_host_ports"}):
                    fail("corrupt private metadata")
                ports = entry.get("reserved_host_ports", [])
                if (not isinstance(ports, list)
                        or any(type(p) is not int or not 1 <= p <= 65535 for p in ports)
                        or ports != sorted(set(ports))):
                    fail("corrupt retained host port reservations")
                if policy(entry["policy"]) != entry["policy"]:
                    fail("private metadata must be canonical")
            elif entry.get("intent") == "public":
                if set(entry) != {"intent", "snippet"} or not isinstance(entry["snippet"], str):
                    fail("corrupt public metadata")
            else:
                fail("unknown intent")
            if app.endswith("-wildcard") and entry["intent"] != "public":
                fail("reserved wildcard identity cannot be private")

    def state(self, seed: dict | None = None, refresh_wildcards: bool = False) -> dict:
        state = copy.deepcopy(seed) if seed is not None else self.read(
            ".route-state.json", {"version": 1, "entries": {}, "legacy": {}})
        self.validate_state(state)
        if refresh_wildcards:
            for field in ("entries", "legacy"):
                state[field] = {app: entry for app, entry in state[field].items()
                                if not app.endswith("-wildcard")}
        # Legacy files are never silently discarded: matching managed records
        # supersede their historical source; changed bytes require migration.
        directory = os.open(self.root / "routes.d",
                            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        os.close(directory)
        for file in sorted((self.root / "routes.d").glob("*.caddy")):
            app = app_name(file.stem, managed=True)
            text = snapshot(file).decode()
            baseline = state["legacy"].get(app)
            if baseline is None:
                if refresh_wildcards and not app.endswith("-wildcard"):
                    fail("provisioning cannot import new non-wildcard public files")
                if app in state["entries"]:
                    fail("migration required: new legacy file conflicts with manifest")
                state["entries"][app] = {"intent": "public", "snippet": text}
                state["legacy"][app] = text
            elif baseline != text:
                fail("migration required: legacy file changed outside registry")
        return state

    def sync_directory(self, path: Path) -> None:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def file_record(self, path: Path) -> dict:
        data = snapshot(path)
        mode = stat.S_IMODE(os.stat(path, follow_symlinks=False).st_mode)
        if mode & ~0o777:
            fail("special managed-file modes unsupported")
        return {"data": base64.b64encode(data).decode("ascii"), "mode": mode}

    def restore_file(self, relative: str, record: dict) -> None:
        destination = self.root / relative
        try:
            status = os.lstat(destination)
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(status.st_mode):
                fail("unsafe managed-file restoration target")
        temporary = destination.parent / (".route-stage-" + uuid.uuid4().hex)
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as target:
            target.write(base64.b64decode(record["data"], validate=True))
            target.flush()
            os.fchmod(target.fileno(), record["mode"])
            os.fsync(target.fileno())
        os.replace(temporary, destination)
        self.sync_directory(destination.parent)

    def provision_journal(self) -> dict:
        journal = self.read(".provision-journal.json", {})
        if not journal:
            return {}
        if (set(journal) != {"version", "state", "config", "files", "checksum"}
                or type(journal["version"]) is not int or journal["version"] != 1):
            fail("corrupt provision journal; retain protection, operator recovery required")
        verify_journal(journal)
        self.validate_recovery_config(journal["state"], journal["config"])
        if not isinstance(journal["config"], dict) or not isinstance(journal["files"], dict):
            fail("corrupt provision snapshot")
        if "Caddyfile" not in journal["files"]:
            fail("provision snapshot missing prior Caddyfile")
        for relative, record in journal["files"].items():
            if relative != "Caddyfile":
                path = Path(relative)
                if (path.parent != Path("routes.d") or path.suffix != ".caddy"
                        or not path.stem.endswith("-wildcard")):
                    fail("invalid managed snapshot path")
                app_name(path.stem, managed=True)
            if (not isinstance(record, dict) or set(record) != {"data", "mode"}
                    or type(record["mode"]) is not int or not 0 <= record["mode"] <= 0o777
                    or not isinstance(record["data"], str)):
                fail("corrupt managed-file snapshot")
            if len(base64.b64decode(record["data"], validate=True)) > LIMIT:
                fail("oversized managed-file snapshot")
        return journal

    def begin_provision(self) -> None:
        if os.environ.get("CADDY_ROUTE_LOCK_FD") is None:
            fail("provision hooks require verified inherited lock")
        self.recover_provision()
        self.recover()
        prior = self.state()
        # Strict reconciliation cannot admit a legacy upgrade: its new DNS-01
        # requirement rejects the old config before provisioning can replace it.
        # Validate legacy ownership/gates against the exact effective config and
        # journal those bytes for rollback; finish applies the strict candidate.
        config = self.boundary.effective()
        self.validate_recovery_config(prior, config)
        self.compile(prior, require_dns_default=False)
        files = {"Caddyfile": self.file_record(self.root / "Caddyfile")}
        for path in sorted((self.root / "routes.d").glob("*-wildcard.caddy")):
            app_name(path.stem, managed=True)
            files[f"routes.d/{path.name}"] = self.file_record(path)
        payload = {"version": 1, "state": prior, "config": config, "files": files}
        self.write(".provision-journal.json", seal_journal(payload))
        self.mark_initialized()

    def recover_provision(self) -> None:
        journal = self.provision_journal()
        if not journal:
            return
        self.mark_initialized()
        directory = os.open(self.root / "routes.d",
                            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        os.close(directory)
        # Validate the entire journal before any restoration. Keep it durable
        # through every partial restore/load/commit so the next invocation retries.
        for relative, record in journal["files"].items():
            self.restore_file(relative, record)
        for path in sorted((self.root / "routes.d").glob("*-wildcard.caddy")):
            if f"routes.d/{path.name}" not in journal["files"]:
                snapshot(path)
                path.unlink()
                self.sync_directory(path.parent)
        # The admission journal is the immutable effective snapshot. Do not
        # regenerate it through the upgraded compiler: legacy normalization or
        # empty site policies would make the exact rollback impossible.
        restored = self.state(seed=journal["state"])
        self.compile(restored, require_dns_default=False)
        self.boundary.load(journal["config"])
        self.write(".route-state.json", journal["state"])
        self.write(".provision-journal.json", {})

    def finish_provision(self) -> None:
        if os.environ.get("CADDY_ROUTE_LOCK_FD") is None:
            fail("provision hooks require verified inherited lock")
        journal = self.provision_journal()
        if not journal:
            fail("no active provisioning transaction")
        if self.route_journal():
            fail("route transaction conflicts with active provisioning")
        try:
            candidate = self.state(seed=journal["state"], refresh_wildcards=True)
            config, _ = self.compile(candidate)
            self.boundary.load(config)
            self.write(".route-state.json", candidate)
            self.write(".provision-journal.json", {})
        except (RouteError, OSError, ValueError, KeyError, TypeError):
            self.recover_provision()
            raise

    def compile(self, state: dict, require_dns_default: bool = True) -> tuple:
        self.validate_state(state)
        reserved = host_tcp_ports(state)
        texts, ownership = [], {}
        for app, entry in sorted(state["entries"].items()):
            text = entry["snippet"] if entry["intent"] == "public" else private_snippet(entry)
            if re.search(r"(?m)^\s*(?:\{|import\s)", text):
                fail("site blocks only; global blocks/imports require migration")
            # A second global block cannot override the synthetic one.
            wrapped = "{\n order crowdsec first\n}\n" + text
            adapted = self.boundary.adapt(wrapped)
            names = claims(adapted, app.endswith("-wildcard"),
                           placeholders_only=app.endswith("-wildcard"))
            if app.endswith("-wildcard") and any(
                not name.startswith("*.")
                and not (app == "host-wildcard" and f"*.{name}" in names)
                for name in names
            ):
                fail("managed wildcard entries require wildcard placeholders; host apex must be paired")
            if entry["intent"] != "public" and names != {entry["policy"]["hostname"]}:
                fail("generated private hostname mismatch")
            if entry["intent"] != "public":
                assert_gate(adapted, entry)
            else:
                public_upstreams(adapted, reserved)
            for name in names:
                if name in ownership:
                    fail("duplicate hostname across registry")
                ownership[name] = app
            texts.append(text)
        # Adapt the FULL candidate; solo adaptation alone cannot establish safety.
        apps = self.boundary.adapt("{\n order crowdsec first\n}\n" + "\n".join(texts)) if texts else {}
        if texts and claims(apps, managed=True) != set(ownership):
            fail("combined hostname ownership changed")
        assert_public_backend_ownership(state, apps)
        # Stream the source-owned global snapshot too: atomic Caddyfile rename
        # must not leave adaptation reading an obsolete file bind-mount inode.
        global_config = self.boundary.adapt(snapshot(self.root / "Caddyfile").decode())
        return merge(global_config, apps, require_dns_default), ownership

    def validate_recovery_config(self, state: dict, config: dict) -> None:
        """Check recorded private ownership/gates without adapting mutable files."""
        self.validate_state(state)
        if not isinstance(config, dict):
            fail("corrupt recovery configuration")
        assert_public_backend_ownership(state, config)
        private = [entry for entry in state["entries"].values()
                   if entry["intent"] != "public"]
        if not private:
            return
        claims(config, managed=True)
        servers = config.get("apps", {}).get("http", {}).get("servers", {})
        for server in servers.values():
            if server.get("strict_sni_host") is not True:
                fail("recorded private recovery lacks strict Host/SNI agreement")
        for entry in private:
            host = entry["policy"]["hostname"]
            selected = []
            for server in servers.values():
                for route in server.get("routes", []):
                    if route.get("match") == [{"host": [host]}]:
                        if route.get("terminal") is not True:
                            fail("recorded private recovery route is not terminal")
                        selected.append(route)
            if len(selected) != 1:
                fail("recorded private recovery lacks unique exact hostname ownership")
            site = {"apps": {"http": {"servers": {"recovery": {
                "listen": [":443"], "routes": selected}}}}}
            assert_gate(site, entry)

    def route_journal(self) -> dict:
        journal = self.read(".route-journal.json", {})
        if not journal:
            return {}
        if (set(journal) != {"version", "recovery", "config", "checksum"}
                or type(journal["version"]) is not int or journal["version"] != 1):
            fail("corrupt journal; operator recovery required")
        verify_journal(journal)
        self.validate_recovery_config(journal["recovery"], journal["config"])
        return journal

    def recover(self) -> None:
        journal = self.route_journal()
        if not journal:
            return
        self.mark_initialized()
        # Do not compile current mutable files in place of recorded recovery.
        self.boundary.load(journal["config"])
        self.write(".route-state.json", journal["recovery"])
        self.write(".route-journal.json", {})

    def transact(self, prior: dict, candidate: dict, rebind: str | None = None) -> None:
        self.validate_state(prior)
        self.validate_state(candidate)
        for app, entry in prior["entries"].items():
            replacement = candidate["entries"].get(app)
            if (entry["intent"] != "public" and replacement
                    and replacement["intent"] != "public"
                    and not set(entry.get("reserved_host_ports", [])).issubset(
                        replacement.get("reserved_host_ports", []))):
                fail("retained host port reservations cannot be removed")
            if entry["intent"] != "public" and replacement is None:
                fail("private removal must retain deny identity and backend reservation")
            if (entry["intent"] != "public" and replacement
                    and replacement["intent"] != "public"
                    and (replacement["policy"]["upstream"] != entry["policy"]["upstream"]
                         or replacement["policy"]["hostname"] != entry["policy"]["hostname"])
                    and (app != rebind or replacement["intent"] != entry["intent"]
                        or replacement["policy"]["hostname"] != entry["policy"]["hostname"]
                        or replacement["policy"]["allowed_sources"] != entry["policy"]["allowed_sources"]
                        or (entry["policy"]["upstream"]["transport"] == "host_tcp"
                            and entry["policy"]["upstream"]["port"] not in
                            replacement.get("reserved_host_ports", [])))):
                fail("private upstream identity immutable; explicit rebind required")
        config, _ = self.compile(candidate)
        if rebind is not None:
            prior_config = self.compile(prior)[0]
            if self.boundary.effective() != prior_config:
                fail("rebind requires converged managed state; reconcile/review drift first")
            if (config.get("apps", {}).get("tls") != prior_config.get("apps", {}).get("tls")
                    or config.get("storage") != prior_config.get("storage")):
                fail("rebind cannot change TLS automation or certificate storage")
        if prior == candidate and self.boundary.effective() == config:
            return
        recovery = copy.deepcopy(prior)
        # First private intent must never recover an earlier public upstream.
        for app, entry in candidate["entries"].items():
            if entry["intent"] in ("private", "deny") and prior["entries"].get(app, {}).get("intent") == "public":
                recovery["entries"][app] = {"intent": "deny", "policy": entry["policy"]}
            elif entry["intent"] in ("private", "deny") and app not in prior["entries"]:
                recovery["entries"][app] = {"intent": "deny", "policy": entry["policy"]}
        recovery_config, _ = self.compile(recovery)
        self.validate_recovery_config(recovery, recovery_config)
        self.write(".route-journal.json", seal_journal({
            "version": 1, "recovery": recovery, "config": recovery_config}))
        self.mark_initialized()
        try:
            self.boundary.load(config)
            self.write(".route-state.json", candidate)
            self.write(".route-journal.json", {})
        except (RouteError, OSError):
            # If compensation fails, keep the journal and report uncertainty.
            self.recover()
            raise

    def inspect(self, state: dict) -> dict:
        desired, hosts = self.compile(state)
        try:
            effective = self.boundary.effective()
        except (RouteError, ValueError, OSError):
            status, effective = "unavailable", None
        else:
            status = "effective" if desired == effective else "drift"
        routes = []
        for app, entry in sorted(state["entries"].items()):
            row = {"app": app, "hosts": sorted(h for h, a in hosts.items() if a == app),
                   "intent": entry["intent"]}
            if entry["intent"] != "public":
                row.update(entry["policy"])
                if "reserved_host_ports" in entry:
                    row["reserved_host_ports"] = entry["reserved_host_ports"]
            else:
                endpoints = []
                for server in desired.get("apps", {}).get("http", {}).get("servers", {}).values():
                    for route in server.get("routes", []):
                        names = [name for match in route.get("match", []) for name in match.get("host", [])]
                        if any(hosts.get(name) == app for name in names):
                            endpoints.extend(public_upstreams(route, host_tcp_ports(state)))
                row["upstreams"] = endpoints
            routes.append(row)
        # Full configs may include TLS provider secrets. Compare internally,
        # report policy identities only, never render Admin API payloads.
        return {"status": status, "routes": routes, "desired": "validated",
                "effective": "unavailable" if effective is None else status}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("register", "register-private", "validate", "validate-private", "convert-public"):
        command = sub.add_parser(name)
        command.add_argument("app")
        command.add_argument("file", type=Path)
    for name in ("deny", "deregister"):
        sub.add_parser(name).add_argument("app")
    command = sub.add_parser("rebind-private")
    command.add_argument("app")
    command.add_argument("--expected-upstream", type=Path, required=True)
    command.add_argument("--upstream", type=Path, required=True)
    sub.add_parser("reconcile")
    for name in ("begin-provision", "finish-provision", "abort-provision"):
        sub.add_parser(name)
    sub.add_parser("list").add_argument("--json", action="store_true")
    sub.add_parser("topology").add_argument("--json", action="store_true", required=True)
    args = parser.parse_args(argv)
    os.umask(0o007)
    boundary = DockerBoundary()
    try:
        if args.command == "topology":
            print(json.dumps(boundary.topology(), sort_keys=True, separators=(",", ":")))
            return 0
        registry = Registry(Path(os.environ.get("STACK_DIR", "/opt/infra/caddy")), boundary)
        with registry.locked():
            if args.command == "begin-provision":
                registry.begin_provision()
                return 0
            if args.command == "finish-provision":
                registry.finish_provision()
                return 0
            if args.command == "abort-provision":
                if os.environ.get("CADDY_ROUTE_LOCK_FD") is None:
                    fail("provision hooks require verified inherited lock")
                registry.recover_provision()
                return 0
            if args.command == "list":
                pending_provision = bool(registry.provision_journal())
                pending_recovery = bool(registry.route_journal())
                if pending_provision or pending_recovery:
                    report = {"status": "unavailable", "routes": [],
                              "desired": "pending-transaction", "effective": "unverified"}
                else:
                    report = registry.inspect(registry.state())
                report.update(pending_provision=pending_provision,
                              pending_recovery=pending_recovery)
                print(json.dumps(report, sort_keys=True, indent=2))
                return 0 if report["status"] == "effective" and not (
                    pending_provision or pending_recovery) else 1
            if args.command.startswith("validate") or args.command == "rebind-private":
                if registry.provision_journal() or registry.route_journal():
                    fail("pending transaction requires recovery before validation or rebind")
            else:
                registry.recover_provision()
            if args.command not in ("validate", "validate-private", "rebind-private"):
                registry.recover()
            prior = registry.state()
            candidate = copy.deepcopy(prior)
            if args.command == "reconcile":
                registry.transact(prior, candidate)
                return 0
            app = app_name(args.app)
            old = prior["entries"].get(app)
            if args.command == "rebind-private":
                if not old or old["intent"] not in ("private", "deny"):
                    fail("rebind requires existing private or deny identity")
                p = copy.deepcopy(old["policy"])
                p["upstream"] = decode(snapshot(args.expected_upstream))
                expected = policy(p)["upstream"]
                if expected != old["policy"]["upstream"]:
                    fail("stale expected upstream; no rebind performed")
                p["upstream"] = decode(snapshot(args.upstream))
                replacement = policy(p)["upstream"]
                entry = candidate["entries"][app]
                entry["policy"]["upstream"] = replacement
                ports = set(old.get("reserved_host_ports", []))
                if expected["transport"] == "host_tcp":
                    ports.add(expected["port"])
                if ports:
                    entry["reserved_host_ports"] = sorted(ports)
            elif args.command in ("register-private", "validate-private"):
                p = policy(decode(snapshot(args.file)))
                if old and old["intent"] != "public" and old["policy"]["hostname"] != p["hostname"]:
                    fail("private hostname immutable; retain old intent")
                if old and old["intent"] != "public" and old["policy"]["upstream"] != p["upstream"]:
                    fail("private upstream identity immutable; retain endpoint reservation")
                candidate["entries"][app] = {"intent": "private", "policy": p}
                if old and "reserved_host_ports" in old:
                    candidate["entries"][app]["reserved_host_ports"] = old["reserved_host_ports"]
            elif args.command in ("register", "validate", "convert-public"):
                if old and old["intent"] != "public" and args.command != "convert-public":
                    fail("ordinary public registration cannot downgrade private intent")
                if args.command == "convert-public" and (not old or old["intent"] != "deny"):
                    fail("explicit conversion requires separate successful deny command first")
                text = snapshot(args.file).decode()
                if args.command == "convert-public":
                    names = claims(registry.boundary.adapt("{\n order crowdsec first\n}\n" + text))
                    if names != {old["policy"]["hostname"]}:
                        fail("conversion must preserve exact reserved hostname")
                candidate["entries"][app] = {"intent": "public", "snippet": text}
            elif old and old["intent"] != "public":
                candidate["entries"][app]["intent"] = "deny"
            elif args.command == "deny":
                fail("deny requires registered private identity")
            elif old:
                del candidate["entries"][app]
            if args.command.startswith("validate"):
                registry.compile(candidate)
            else:
                registry.transact(prior, candidate,
                                  rebind=app if args.command == "rebind-private" else None)
        return 0
    except (RouteError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"caddy-route: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
