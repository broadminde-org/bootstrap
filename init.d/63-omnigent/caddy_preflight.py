#!/usr/bin/env python3
"""Strict, non-secret Central Caddy preflight for the Omnigent user step."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

LIMIT = 256 * 1024
REPORT_LIMIT = 4 * 1024 * 1024
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")


class PreflightError(ValueError):
    pass


def fail(message):
    raise PreflightError(message)


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            fail("duplicate JSON key")
        result[key] = value
    return result


def decode(data):
    try:
        value = json.loads(data, object_pairs_hook=pairs,
                           parse_constant=lambda _: fail("non-finite JSON value"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PreflightError("malformed discovery or inspection JSON") from error
    if not isinstance(value, dict):
        fail("expected a JSON object")
    return value


def snapshot(path, limit=LIMIT):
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
        if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
            fail("discovery must be a bounded regular file")
        data = source.read(limit + 1)
        after = os.fstat(source.fileno())
        if len(data) > limit or (before.st_size, before.st_mtime_ns,
                                before.st_ctime_ns) != (
                after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            fail("discovery changed during capture")
    return data


def ipv4(value, field):
    if not isinstance(value, str):
        fail(f"{field} must be numeric IPv4")
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError as error:
        raise PreflightError(f"{field} must be numeric IPv4") from error
    if address.is_unspecified or address.is_loopback or address.is_multicast:
        fail(f"unsupported {field}")
    return str(address)


def accessible_parent(path):
    path = Path(os.path.abspath(path)).parent
    directory = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            try:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                dir_fd=directory)
            except FileNotFoundError:
                if not os.access(".", os.R_OK | os.X_OK, dir_fd=directory):
                    fail("discovery parent is inaccessible")
                return
            os.close(directory)
            directory = child
        status = os.fstat(directory)
        if not stat.S_ISDIR(status.st_mode) or not os.access(path, os.R_OK | os.X_OK):
            fail("discovery parent is inaccessible")
    finally:
        os.close(directory)


def discovery(path):
    try:
        data = snapshot(path)
    except FileNotFoundError:
        accessible_parent(path)
        print("absent")
        return
    value = decode(data)
    if (value.get("version") != 2 or value.get("available") is not True
            or value.get("status", {}).get("running") is not True
            or value.get("container", {}).get("name") != "caddy"
            or value.get("container", {}).get("network") != "edge"
            or value.get("registration", {}).get("cli") != "/usr/local/bin/caddy-route"
            or value.get("firewall", {}).get("cli") != "/usr/local/sbin/firewall-rule"):
        fail("incompatible, stopped or inconsistent Central Caddy discovery")
    print("present")


def topology(value):
    expected = {"version", "default_bridge_gateway", "default_bridge_interface",
                "caddy_network", "caddy_address", "caddy_interface", "host_gateway"}
    if set(value) != expected or type(value["version"]) is not int or value["version"] != 1:
        fail("unsupported Caddy topology response")
    gateway = ipv4(value["default_bridge_gateway"], "default bridge gateway")
    host_gateway = ipv4(value["host_gateway"], "host gateway")
    caddy_address = ipv4(value["caddy_address"], "Caddy address")
    interface = value["default_bridge_interface"]
    caddy_interface = value["caddy_interface"]
    if (gateway != host_gateway or value["caddy_network"] != "edge"
            or not isinstance(interface, str)
            or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", interface)
            or not isinstance(caddy_interface, str)
            or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", caddy_interface)):
        fail("inconsistent Caddy gateway, interface or edge topology")
    return {"gateway": gateway, "interface": interface, "caddy_interface": caddy_interface,
            "caddy_address": caddy_address}


def validate_hostname(value):
    if not isinstance(value, str):
        fail("invalid canonical Omnigent FQDN")
    try:
        ipaddress.ip_address(value)
    except ValueError:
        pass
    else:
        fail("Omnigent hostname must be an FQDN, not an IP address")
    if (len(value) > 253 or value != value.lower()
            or len(value.split(".")) < 2
            or not all(LABEL.fullmatch(label) for label in value.split("."))):
        fail("invalid canonical Omnigent FQDN")
    return value


def validate_firewall(value, app, port, observed_after, now, topo):
    caller = {"address": topo["caddy_address"], "interface": topo["caddy_interface"]}
    policy = value.get("policy")
    if (set(value) != {"version", "app", "status", "authoritative", "observed_at",
                       "policy", "tombstone", "caller_identity", "pending_journal"}
            or type(value["version"]) is not int or value["version"] != 1
            or value["app"] != app or value["status"] != "protected"
            or value["authoritative"] is not True or value["tombstone"] is not False
            or value["pending_journal"] is not False
            or type(value["observed_at"]) is not int
            or value["observed_at"] < observed_after or value["observed_at"] > now + 1
            or now - value["observed_at"] > 5 or value["caller_identity"] != caller
            or not isinstance(policy, dict)
            or set(policy) != {"version", "app", "owner", "purpose", "protocol", "port",
                               "ingress_interface", "allowed_sources"}
            or type(policy["version"]) is not int or policy["version"] != 1
            or policy["app"] != app or policy["purpose"] != "caddy_host_backend"
            or policy["protocol"] != "tcp" or type(policy["port"]) is not int
            or policy["port"] != port or policy["ingress_interface"] != topo["caddy_interface"]
            or policy["allowed_sources"] != [topo["caddy_address"] + "/32"]):
        fail("exact fresh Caddy-only Omnigent backend protection is absent or drifted")
    return value["observed_at"]


def validate_routes(value, app, hostname, bind, port):
    rows = value.get("routes")
    matches = [row for row in rows if isinstance(row, dict) and row.get("app") == app] \
        if isinstance(rows, list) else []
    if (value.get("status") != "effective" or value.get("pending_recovery") is not False
            or value.get("pending_provision") is not False or len(matches) != 1):
        fail("exactly one effective Omnigent private route without pending recovery is required")
    route = matches[0]
    if (type(route.get("version")) is not int or route.get("version") != 1
            or route.get("intent") != "private"
            or route.get("hostname") != hostname
            or route.get("allowed_sources") != []
            or route.get("upstream") != {"transport": "host_tcp", "host": bind, "port": port}):
        fail("effective Omnigent route hostname, source policy or upstream is drifted")


def ufw_allowance_status(text, bind, port, topo, app="omnigent"):
    expected_firewall_policy(app, port, topo)
    marker = "# bootstrap Omnigent Caddy backend " + app
    expected = re.compile(
        r"^\[\s*\d+\]\s+" + re.escape(bind) + r"\s+" + str(port)
        + r"/tcp\s+on\s+" + re.escape(topo["caddy_interface"])
        + r"\s+ALLOW IN\s+" + re.escape(topo["caddy_address"])
        + r"\s+" + re.escape(marker) + r"\s*$")
    lines = text.decode("utf-8").splitlines()
    if "Status: active" not in lines:
        fail("UFW must be active")
    matches = [line for line in lines if line.rstrip().endswith(marker)]
    if not matches:
        return "absent"
    if len(matches) != 1 or not expected.fullmatch(matches[0]):
        fail("managed UFW Caddy-to-Omnigent backend allowance is duplicated or drifted")
    return "present"


def validate_ufw(text, bind, port, topo, app="omnigent"):
    """Require exactly one effective, narrow Caddy-to-host UFW allowance."""
    if ufw_allowance_status(text, bind, port, topo, app) != "present":
        fail("exact effective UFW Caddy-to-Omnigent backend allowance is absent")


def expected_firewall_policy(app, port, topo):
    if (not isinstance(app, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", app)
            or type(port) is not int or not 1 <= port <= 65535):
        fail("invalid Omnigent firewall identity")
    return {"version": 1, "app": app, "owner": "bootstrap",
            "purpose": "caddy_host_backend", "protocol": "tcp", "port": port,
            "ingress_interface": topo["caddy_interface"],
            "allowed_sources": [topo["caddy_address"] + "/32"]}


def validate_registration(firewall, routes, route_app, firewall_app, hostname,
                          bind, port, topo):
    """Require converged registries and matching-or-absent owned identities.

    An existing deny/tombstone is never converted back into a live registration.
    A matching half-registration may be completed by the ordered root retry.
    """
    if (firewall.get("status") != "converged" or firewall.get("authoritative") is not True
            or firewall.get("pending_journal") is not False
            or not isinstance(firewall.get("desired"), dict)
            or not isinstance(firewall["desired"].get("apps"), dict)):
        fail("firewall registry is not converged and authoritative")
    expected = expected_firewall_policy(firewall_app, port, topo)
    entry = firewall["desired"]["apps"].get(firewall_app)
    if entry is not None:
        if (not isinstance(entry, dict) or entry.get("tombstone") is not False
                or entry.get("policy") != expected):
            fail("existing firewall identity, policy or tombstone is drifted")
    if (routes.get("status") != "effective" or routes.get("pending_recovery") is not False
            or routes.get("pending_provision") is not False
            or not isinstance(routes.get("routes"), list)):
        fail("private route registry is not effective and settled")
    matches = [row for row in routes["routes"]
               if isinstance(row, dict) and row.get("app") == route_app]
    if len(matches) > 1:
        fail("duplicate private route identity")
    if matches:
        route = matches[0]
        # The managed overlay-to-ungated migration may replace only the legacy
        # full-overlay gate at an otherwise identical, live private identity.
        # Other source changes and every deny/tombstone still require review.
        sources = route.get("allowed_sources")
        if (route.get("intent") != "private" or type(route.get("version")) is not int
                or route.get("version") != 1 or route.get("hostname") != hostname
                or sources not in ([], ["100.64.0.0/10"])
                or route.get("upstream") != {"transport": "host_tcp", "host": bind,
                                             "port": port}):
            fail("existing route identity, deny state or policy is drifted")


def command(executable, *args):
    try:
        result = subprocess.run([executable, *args], stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=25, check=True)
    except (OSError, subprocess.SubprocessError) as error:
        raise PreflightError("fresh Caddy or firewall inspection failed") from error
    if len(result.stdout) > LIMIT:
        fail("inspection response too large")
    return result.stdout


def activation_gate(args):
    topo = topology(decode(command(args.caddy_route, "topology", "--json")))
    if topo["gateway"] != args.bind:
        fail("Caddy default bridge changed; stop and stage the endpoint migration")
    now = int(time.time())
    firewall_json = command(args.firewall_rule, "inspect", args.firewall_app, "--json")
    observed_at = validate_firewall(decode(firewall_json), args.firewall_app, args.port,
                                    now, int(time.time()), topo)
    routes_json = command(args.caddy_route, "list", "--json")
    validate_routes(decode(routes_json), args.route_app, args.hostname, args.bind, args.port)
    if args.ufw is not None:
        validate_ufw(command(args.ufw, "status", "numbered"), args.bind, args.port,
                     topo, args.firewall_app)
    if int(time.time()) - observed_at > 5:
        fail("firewall inspection expired during Caddy route inspection")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    discover = sub.add_parser("discovery")
    discover.add_argument("path", type=Path)
    hostname_parser = sub.add_parser("hostname")
    hostname_parser.add_argument("--hostname", required=True)
    for name in ("topology", "firewall", "routes", "firewall-policy", "ufw"):
        command = sub.add_parser(name)
        command.add_argument("--app")
        command.add_argument("--hostname")
        command.add_argument("--bind")
        command.add_argument("--port", type=int)
        command.add_argument("--requested-at", type=int)
        command.add_argument("--now", type=int)
        command.add_argument("--topology", required=True)
    registration_parser = sub.add_parser("registration")
    registration_parser.add_argument("--hostname", required=True)
    registration_parser.add_argument("--bind", required=True)
    registration_parser.add_argument("--port", required=True, type=int)
    registration_parser.add_argument("--route-app", required=True)
    registration_parser.add_argument("--firewall-app", required=True)
    registration_parser.add_argument("--topology", required=True)
    registration_parser.add_argument("--firewall-report-file", required=True, type=Path)
    registration_parser.add_argument("--route-report-file", required=True, type=Path)
    gate_parser = sub.add_parser("gate")
    gate_parser.add_argument("--hostname", required=True)
    gate_parser.add_argument("--bind", required=True)
    gate_parser.add_argument("--port", required=True, type=int)
    gate_parser.add_argument("--route-app", required=True)
    gate_parser.add_argument("--firewall-app", required=True)
    gate_parser.add_argument("--caddy-route", required=True)
    gate_parser.add_argument("--firewall-rule", required=True)
    gate_parser.add_argument("--ufw")
    policy_parser = sub.add_parser("policy")
    policy_parser.add_argument("--hostname", required=True)
    policy_parser.add_argument("--bind", required=True)
    policy_parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()
    try:
        if args.command == "discovery":
            discovery(args.path)
            return
        if args.command == "gate":
            activation_gate(args)
            return
        if args.command == "hostname":
            print(validate_hostname(args.hostname))
            return
        if args.command == "policy":
            value = {"version": 1, "hostname": validate_hostname(args.hostname),
                     "allowed_sources": [],
                     "upstream": {"transport": "host_tcp", "host": ipv4(args.bind, "bind"),
                                  "port": args.port}}
            print(json.dumps(value, indent=2, sort_keys=True))
            return
        topo = topology(decode(args.topology.encode()))
        if args.command == "topology":
            print(json.dumps(topo, sort_keys=True))
            return
        if args.command == "firewall-policy":
            print(json.dumps(expected_firewall_policy(args.app, args.port, topo),
                             indent=2, sort_keys=True))
            return
        if args.command == "registration":
            validate_registration(decode(snapshot(args.firewall_report_file, REPORT_LIMIT)),
                                  decode(snapshot(args.route_report_file, REPORT_LIMIT)), args.route_app,
                                  args.firewall_app, args.hostname, args.bind,
                                  args.port, topo)
            return
        data = sys.stdin.buffer.read(LIMIT + 1)
        if len(data) > LIMIT:
            fail("inspection response too large")
        if args.command == "ufw":
            print(ufw_allowance_status(data, args.bind, args.port, topo, args.app))
            return
        value = decode(data)
        if args.command == "firewall":
            observed_at = validate_firewall(value, args.app, args.port, args.requested_at, args.now, topo)
            print(observed_at)
        else:
            validate_routes(value, args.app, args.hostname, args.bind, args.port)
    except (PreflightError, OSError, KeyError, TypeError) as error:
        print(f"Omnigent Caddy preflight: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
