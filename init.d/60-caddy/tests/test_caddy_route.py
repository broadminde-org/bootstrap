"""Injected stdlib source tests. NOT actual-adapter or packet-path acceptance.

Run only with separate execution authorization:
uv run --no-project python -m unittest discover -s init.d/60-caddy/tests -v
Only the installed-launcher --help regression defines a launcher subprocess.
No Docker daemon, host registry or runtime mock env switches.
Scratch is retained for provisioned tmpfiles cleanup.
"""

import copy
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from contextlib import contextmanager, redirect_stdout
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "stack/bin/caddy_route.py"
SPEC = importlib.util.spec_from_file_location("route_engine", SOURCE)
engine = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(engine)


def private_policy():
    return {"version": 1, "hostname": "app.example.invalid",
            "allowed_sources": ["192.0.2.10/32", "2001:db8::10/128"],
            "upstream": {"transport": "edge_tcp", "host": "app", "port": 5173}}


def config(host="app.example.invalid", handles=None):
    return {"apps": {"http": {"servers": {"srv0": {
        "listen": [":443"], "routes": [{"match": [{"host": [host]}],
        "handle": handles or [{"handler": "static_response", "status_code": 200}],
        "terminal": True}]}}}}}


def dns_global():
    return {"admin": {"listen": "unix//run/caddy-admin.sock"},
            "apps": {"tls": {"automation": {"policies": [{"issuers": [{
                "module": "acme", "email": "operator@example.invalid",
                "ca": "https://acme-v02.api.letsencrypt.org/directory",
                "challenges": {
                    "dns": {"provider": {"name": "acmedns"}},
                    "http": {"disabled": True},
                    "tls-alpn": {"disabled": True},
                }}]}]}}}}


def recorded_config(state):
    """Known adapted-shape fixture, not a substitute for the real adapter."""
    routes = []
    for entry in state["entries"].values():
        if entry["intent"] == "public":
            host = entry["snippet"].split()[0]
            handles = [{"handler": "static_response", "status_code": 200}]
        else:
            p = entry["policy"]
            host = p["hostname"]
            denial = {"handler": "static_response", "status_code": 403}
            if entry["intent"] == "deny":
                handles = [denial]
            else:
                target = p["upstream"]["host"]
                target = f"[{target}]" if ":" in target else target
                dial = f"{target}:{p['upstream']['port']}"
                handles = [{"handler": "subroute", "routes": [
                    {"match": [{"remote_ip": {"ranges": p["allowed_sources"]}}],
                     "group": "g0", "handle": [{"handler": "reverse_proxy",
                                                  "upstreams": [{"dial": dial}]}]},
                    {"group": "g0", "handle": [denial]}]}]
        routes.extend(config(host, handles)["apps"]["http"]["servers"]["srv0"]["routes"])
    return {"fixture": copy.deepcopy(state), "apps": {"http": {"servers": {
        "srv0": {"listen": [":443"], "strict_sni_host": True, "routes": routes}}}}}


class Boundary:
    """Transactions use prebuilt adapted JSON; no pretend Caddy parser."""
    def __init__(self):
        self.live = {}
        self.failures = 0
        self.ambiguous = False
        self.loads = []

    def effective(self):
        return copy.deepcopy(self.live)

    def load(self, value):
        self.loads.append(copy.deepcopy(value))
        if self.failures:
            self.failures -= 1
            if self.ambiguous:
                self.live = copy.deepcopy(value)
            raise engine.RouteError("injected load failure")
        self.live = copy.deepcopy(value)


class SchemaTests(unittest.TestCase):
    def test_example(self):
        example = SOURCE.parent.parent / "private-policy.example.json"
        engine.policy(engine.decode(engine.snapshot(example)))

    def test_strict_schema(self):
        variants = []
        for key, value in [("version", True), ("version", 2),
                           ("hostname", "APP.example.invalid"),
                           ("hostname", "app.example.invalid."),
                           ("hostname", "https://app.example.invalid"),
                           ("hostname", "*.example.invalid"),
                           ("hostname", "app.example.invalid:443"),
                           ("allowed_sources", ["192.0.2.1/24"])]:
            p = private_policy()
            p[key] = value
            variants.append(p)
        p = private_policy()
        p["unknown"] = 1
        variants.append(p)
        for value in variants:
            with self.subTest(value=value), self.assertRaises(ValueError):
                engine.policy(value)
        with self.assertRaises(ValueError):
            engine.decode(b'{"version":1,"version":1}')

    def test_broad_overlay_sources_preserve_gate(self):
        for source in ["100.64.0.0/10", "10.0.0.0/8", "fd00::/8", "2001:db8::/32"]:
            with self.subTest(source=source):
                p = private_policy()
                p["allowed_sources"] = [source]
                normalized = engine.policy(p)
                self.assertEqual(normalized["allowed_sources"], [source])
                text = engine.private_snippet({"intent": "private", "policy": normalized})
                self.assertIn(f"remote_ip {source}", text)
                self.assertIn('respond "Forbidden" 403', text)

    def test_empty_sources_generate_ungated_proxy(self):
        p = private_policy()
        p["allowed_sources"] = []
        entry = {"intent": "private", "policy": engine.policy(p)}
        text = engine.private_snippet(entry)
        self.assertNotIn("remote_ip", text)
        self.assertNotIn("Forbidden", text)
        self.assertEqual(text, "app.example.invalid {\n reverse_proxy app:5173\n}\n")
        engine.assert_gate(config(handles=[{"handler": "reverse_proxy",
                                            "upstreams": [{"dial": "app:5173"}]}]), entry)
        with self.assertRaises(ValueError):
            engine.assert_gate(config(handles=[{"handler": "reverse_proxy",
                                                "upstreams": [{"dial": "other:5173"}]}]), entry)
        gated = copy.deepcopy(entry)
        gated["policy"]["allowed_sources"] = ["192.0.2.10/32"]
        with self.assertRaises(ValueError):
            engine.assert_gate(config(handles=[{"handler": "subroute", "routes": [
                {"match": [{"remote_ip": {"ranges": ["192.0.2.10/32"]}}],
                 "group": "g0", "handle": [{"handler": "reverse_proxy",
                                            "upstreams": [{"dial": "app:5173"}]}]},
                {"group": "g0", "handle": [{"handler": "static_response",
                                            "status_code": 403}]}]}]), entry)

    def test_transports_and_injection(self):
        p = private_policy()
        for target in ["app:8080", "app\nrespond 200", "app.invalid", "${SECRET}"]:
            p["upstream"]["host"] = target
            with self.assertRaises(ValueError):
                engine.policy(p)
        p["upstream"] = {"transport": "host_tcp", "host": "192.0.2.20", "port": 5173}
        self.assertEqual(engine.policy(p)["upstream"]["host"], "192.0.2.20")
        p["upstream"]["host"] = "0.0.0.0"
        with self.assertRaises(ValueError):
            engine.policy(p)
        p["upstream"]["host"] = 3221226004
        with self.assertRaises(ValueError):
            engine.policy(p)

    def test_generated_all_paths_gate(self):
        entry = {"intent": "private", "policy": engine.policy(private_policy())}
        text = engine.private_snippet(entry)
        self.assertIn("remote_ip", text)
        self.assertNotIn("header", text)
        self.assertNotIn("path", text)
        self.assertLess(text.index("handle @authorized"), text.index("reverse_proxy"))
        self.assertTrue(text.endswith(' respond "Forbidden" 403\n }\n}\n'))
        entry["intent"] = "deny"
        self.assertNotIn("reverse_proxy", engine.private_snippet(entry))

    def test_semantic_gate_rejects_ungated_proxy(self):
        entry = {"intent": "private", "policy": engine.policy(private_policy())}
        handlers = [{"handler": "subroute", "routes": [
            {"match": [{"remote_ip": {"ranges": entry["policy"]["allowed_sources"]}}],
             "group": "g0", "handle": [{"handler": "reverse_proxy", "upstreams": [{"dial": "app:5173"}]}]},
            {"group": "g0", "handle": [{"handler": "static_response", "status_code": 403}]}]}]
        engine.assert_gate(config(handles=handlers), entry)
        handlers[0]["routes"][0].pop("match")
        with self.assertRaises(ValueError):
            engine.assert_gate(config(handles=handlers), entry)

    def test_host_claims_listener_catchall_wildcard(self):
        self.assertEqual(engine.claims(config()), {"app.example.invalid"})
        for mutate in [lambda s: s.update(listen=[":8443"]),
                       lambda s: s["routes"][0].pop("match"),
                       lambda s: s.update(trusted_proxies={"source": "static"})]:
            c = config()
            mutate(c["apps"]["http"]["servers"]["srv0"])
            with self.assertRaises(ValueError):
                engine.claims(c)
        wildcard = config("*.example.invalid")
        with self.assertRaises(ValueError):
            engine.claims(wildcard)
        engine.claims(wildcard, managed=True)
        wildcard["apps"]["http"]["servers"]["srv0"]["routes"][0]["handle"] = [{"handler": "reverse_proxy"}]
        with self.assertRaises(ValueError):
            engine.claims(wildcard, managed=True)

    def test_managed_host_apex_cannot_proxy_in_separate_route(self):
        adapted = config("*.host.example.invalid")
        apex = config("host.example.invalid", handles=[{"handler": "reverse_proxy"}])
        adapted["apps"]["http"]["servers"]["srv0"]["routes"].extend(
            apex["apps"]["http"]["servers"]["srv0"]["routes"])
        with self.assertRaisesRegex(ValueError, "terminal-only"):
            engine.claims(adapted, managed=True, placeholders_only=True)

    def test_merge_preserves_global_tls_and_strict_sni(self):
        global_config = dns_global()
        merged = engine.merge(global_config, config())
        self.assertEqual(merged["apps"]["tls"], global_config["apps"]["tls"])
        self.assertTrue(merged["apps"]["http"]["servers"]["srv0"]["strict_sni_host"])
        self.assertEqual(merged["admin"], global_config["admin"])

    def test_merge_enables_request_logs_and_removes_site_overrides(self):
        global_config = dns_global()
        global_config["logging"] = {"logs": {
            "access": {"writer": {"output": "file", "filename": "/data/logs/access.log"},
                       "encoder": {"format": "json"}, "include": ["http.log.access"]},
            "default": {"writer": {"output": "stderr"}, "exclude": ["http.log.access"]}}}
        for intent in ("public", "private", "deny"):
            with self.subTest(intent=intent):
                state = {"entries": {"app": {"intent": intent,
                    "snippet": "app.example.invalid { respond 200 }",
                    "policy": engine.policy(private_policy())}}}
                app_config = {"apps": recorded_config(state)["apps"]}
                servers = app_config["apps"]["http"]["servers"]
                servers["srv1"] = copy.deepcopy(servers["srv0"])
                for server in servers.values():
                    server["logs"] = {"skip_hosts": ["app.example.invalid"],
                        "skip_unmapped_hosts": True, "should_log_credentials": True,
                        "logger_names": {"app.example.invalid": ["other"]}}
                original = copy.deepcopy(app_config)
                merged = engine.merge(global_config, app_config)
                self.assertEqual(merged["logging"], global_config["logging"])
                self.assertEqual(app_config, original)
                for name, server in merged["apps"]["http"]["servers"].items():
                    self.assertEqual(server["logs"], {"default_logger_name": "access"})
                    self.assertTrue(server["strict_sni_host"])
                    self.assertEqual(server["routes"], original["apps"]["http"]["servers"][name]["routes"])
                    if intent != "public":
                        engine.assert_gate({"apps": {"http": {"servers": {name: server}}}},
                                           state["entries"]["app"])

    def test_merge_preserves_explicit_non_acme_and_dns_policies(self):
        explicit = {"apps": {"tls": {"automation": {"policies": [
            {"subjects": ["internal.example.invalid"],
             "issuers": [{"module": "internal"}]},
            {"subjects": ["dns.example.invalid"], "issuers": [{
                "module": "acme", "challenges": {"dns": {"provider": {
                    "name": "acmedns", "config_file": "/etc/caddy/acmedns.json"}}}}]},
        ]}}}}
        merged = engine.merge(dns_global(), explicit)
        policies = merged["apps"]["tls"]["automation"]["policies"]
        self.assertEqual(policies[0], explicit["apps"]["tls"]["automation"]["policies"][0])
        self.assertEqual(policies[1]["subjects"], ["dns.example.invalid"])
        issuer = policies[1]["issuers"][0]
        self.assertEqual(issuer["email"], "operator@example.invalid")
        self.assertEqual(issuer["ca"], "https://acme-v02.api.letsencrypt.org/directory")
        self.assertEqual(issuer["challenges"]["dns"]["provider"]["name"], "acmedns")
        self.assertNotIn("http", issuer["challenges"])
        self.assertNotIn("tls-alpn", issuer["challenges"])
        self.assertNotIn("subjects", policies[-1])

    def test_empty_site_policy_cannot_suppress_dns01_default(self):
        site = {"apps": {"tls": {"automation": {"policies": [
            {"subjects": ["omni.example.invalid"]},
        ]}}}}
        merged = engine.merge(dns_global(), site)
        policies = merged["apps"]["tls"]["automation"]["policies"]
        inherited = [p for p in policies if p.get("subjects") == ["omni.example.invalid"]]
        self.assertEqual(len(inherited), 1)
        self.assertTrue(inherited[0].get("issuers"))
        self.assertEqual(inherited[0]["issuers"][0]["challenges"]["http"], {"disabled": True})
        self.assertEqual(inherited[0]["issuers"][0]["challenges"]["tls-alpn"], {"disabled": True})
        for policy in policies:
            self.assertTrue(policy.get("issuers"))
            engine.enforce_dns01_policies([policy], "effective TLS policy")
        legacy = engine.merge(dns_global(), site, require_dns_default=False)
        legacy_site = [p for p in legacy["apps"]["tls"]["automation"]["policies"]
                       if p.get("subjects") == ["omni.example.invalid"]]
        self.assertFalse(legacy_site[0].get("issuers"))
        self.assertNotEqual(legacy, merged)

    def test_merge_rejects_missing_default_and_non_dns_acme(self):
        with self.assertRaisesRegex(ValueError, "subject-less acme-dns DNS-01 default"):
            engine.merge({}, {})
        for challenge in (None, {}, {"disabled": False}):
            with self.subTest(challenge=challenge):
                conflicting = dns_global()
                issuer = conflicting["apps"]["tls"]["automation"]["policies"][0]["issuers"][0]
                issuer["challenges"].pop("dns")
                if challenge is not None:
                    issuer["challenges"]["http"] = challenge
                with self.assertRaisesRegex(ValueError, "ACME requires acme-dns DNS-01"):
                    engine.merge(conflicting, {})
        for name in ("http", "tls-alpn"):
            with self.subTest(challenge=name):
                conflicting = dns_global()
                issuer = conflicting["apps"]["tls"]["automation"]["policies"][0]["issuers"][0]
                issuer["challenges"][name] = {}
                with self.assertRaisesRegex(ValueError, "conflicts with DNS-01-only"):
                    engine.merge(conflicting, {})
        for module in ("acme", "zerossl"):
            with self.subTest(module=module):
                site = {"apps": {"tls": {"automation": {"policies": [{
                    "subjects": ["legacy.example.invalid"], "issuers": [{"module": module}]
                }]}}}}
                with self.assertRaisesRegex(ValueError, "site TLS policy.*acme-dns DNS-01"):
                    engine.merge(dns_global(), site)

    def test_global_template_explicitly_disables_non_dns_challenges(self):
        text = (SOURCE.parent.parent / "Caddyfile.tmpl").read_text()
        issuer = text[text.index("\tcert_issuer acme {"):text.index("\t# Runtime diagnostics")]
        self.assertIn("cert_issuer acme", issuer)
        self.assertIn("dns acmedns /etc/caddy/acmedns.json", issuer)
        self.assertIn("disable_http_challenge", issuer)
        self.assertIn("disable_tlsalpn_challenge", issuer)
        self.assertIn("\tacme_ca https://acme-v02.api.letsencrypt.org/directory", text)
        self.assertIn("\temail ${ACME_EMAIL}", text)

    def test_empty_merge_does_not_create_http_server(self):
        global_config = dns_global()
        global_config["logging"] = {"logs": {"access": {"include": ["http.log.access"]}}}
        self.assertEqual(engine.merge(global_config, {}), global_config)

    def test_request_logging_variable_overrides_rejected_nested(self):
        for variable, value in (("log_skip", True), ("log_skip", False),
                                ("access_logger_names", []),
                                ("access_logger_names", ["other"])):
            with self.subTest(variable=variable, value=value):
                site = config(handles=[{"handler": "subroute", "routes": [
                    {"handle": [{"handler": "vars", variable: value}]}]}])
                with self.assertRaisesRegex(ValueError, "logging is centrally owned"):
                    engine.claims(site)
        self.assertEqual(engine.claims(config(handles=[
            {"handler": "vars", "ordinary": "value"},
            {"handler": "static_response", "status_code": 200}])), {"app.example.invalid"})

    def test_global_template_separates_runtime_and_request_namespaces(self):
        text = (SOURCE.parent.parent / "Caddyfile.tmpl").read_text()
        self.assertIn("log default {\n\t\toutput stderr", text)
        self.assertIn("exclude http.log.access", text)
        self.assertIn("log access {", text)
        self.assertIn("output file /data/logs/access.log", text)
        self.assertIn("include http.log.access", text)
        self.assertEqual(text.count("format json"), 2)
        self.assertIn("roll_size 100mb", text)
        self.assertIn("roll_keep 5", text)

    def test_public_host_tcp_alias_ports_and_dynamic_forms(self):
        for dial in ("host.docker.internal:5173", "192.0.2.20:5173",
                     "other.example.invalid:5173", "[2001:db8::20]:5173"):
            with self.subTest(dial=dial), self.assertRaises(ValueError):
                engine.public_upstreams({"handler": "reverse_proxy", "upstreams": [{"dial": dial}]}, {5173})
        self.assertEqual(engine.public_upstreams({"handler": "reverse_proxy", "upstreams": [
            {"dial": "host.docker.internal:8080"}]}, {5173}),
            [{"host": "host.docker.internal", "port": 8080}])
        for proxy in ({"dynamic_upstreams": {"source": "srv"}},
                      {"upstreams": [{"dial": "{http.request.host}:8080"}]},
                      {"upstreams": [{"dial": "host.docker.internal:{env.PORT}"}]},
                      {"upstreams": [{"dial": "service:8080", "lookup_srv": True}]},
                      {"upstreams": [{"dial": "unix//run/backend.sock"}]},
                      {"upstreams": []}):
            proxy["handler"] = "reverse_proxy"
            with self.subTest(proxy=proxy), self.assertRaises(ValueError):
                engine.public_upstreams(proxy, {5173})
        # No private native-backend reservation: unresolved legacy proxies
        # remain supported, with no endpoint-resolution security claim.
        self.assertEqual(engine.public_upstreams({"handler": "reverse_proxy",
                         "dynamic_upstreams": {}}, set()), [{"unresolved": True}])

    def test_full_registry_host_tcp_denied_tombstone_reserves_port(self):
        state = {"version": 1, "entries": {}, "legacy": {}}
        p = engine.policy(private_policy())
        p["upstream"] = {"transport": "host_tcp", "host": "192.0.2.20", "port": 5173}
        state["entries"]["private"] = {"intent": "deny", "policy": p}
        c = recorded_config(state)
        public = config("public.example.invalid", [{"handler": "subroute", "routes": [
            {"handle": [{"handler": "reverse_proxy", "upstreams": [{"dial": "host.docker.internal:5173"}]}]}]}])
        c["apps"]["http"]["servers"]["srv0"]["routes"].extend(
            public["apps"]["http"]["servers"]["srv0"]["routes"])
        with self.assertRaises(ValueError):
            engine.assert_public_backend_ownership(state, c)
        for node in engine.walk(c):
            if node.get("handler") == "reverse_proxy":
                node["upstreams"][0]["dial"] = "host.docker.internal:8080"
        engine.assert_public_backend_ownership(state, c)
        state["entries"]["private"]["policy"]["upstream"]["transport"] = "edge_tcp"
        self.assertEqual(engine.host_tcp_ports(state), set())


class TopologyTests(unittest.TestCase):
    def setUp(self):
        self.boundary = engine.DockerBoundary()
        self.caddy_network_id = "a" * 64
        self.networks = {"edge": {
            "NetworkID": self.caddy_network_id,
            "IPAddress": "172.24.0.2",
            "IPAMConfig": {"IPv4Address": "172.24.0.2"},
        }}
        self.caddy_network = {
            "Id": self.caddy_network_id,
            "Driver": "bridge",
            "Options": {"com.docker.network.bridge.name": "caddy-test"},
        }
        self.bridge = [{"Subnet": "172.17.0.0/16", "Gateway": "172.17.0.1"}]
        self.hosts = b"127.0.0.1 localhost\n172.17.0.1 host.docker.internal\n"

    def inspect(self, networks=None, bridge=None, hosts=None, running=True,
                caddy_network=None, default_id="0123456789abcdef0123456789abcdef",
                default_options=None):
        return [engine.encoded({
                    "Running": running,
                    "Networks": self.networks if networks is None else networks,
                }),
                engine.encoded(self.caddy_network if caddy_network is None else caddy_network),
                engine.encoded({
                    "IPAMConfig": self.bridge if bridge is None else bridge,
                    "Id": default_id,
                    "Options": {} if default_options is None else default_options,
                })]

    def topology(self, responses, hosts=None):
        with patch.object(self.boundary, "host_command", side_effect=responses), \
                patch.object(self.boundary, "command",
                             return_value=self.hosts if hosts is None else hosts):
            return self.boundary.topology()

    def test_cli_success_is_sanitized_versioned_and_does_not_lock_registry(self):
        output = io.StringIO()
        with patch.object(engine, "DockerBoundary", return_value=self.boundary), \
                patch.object(self.boundary, "host_command",
                             side_effect=self.inspect()) as host, \
                patch.object(self.boundary, "command", return_value=self.hosts), \
                patch.object(engine, "Registry",
                             side_effect=AssertionError("topology touched registry")), \
                redirect_stdout(output):
            self.assertEqual(engine.main(["topology", "--json"]), 0)
        self.assertEqual(engine.decode(output.getvalue().encode()), {
            "version": 1,
            "default_bridge_gateway": "172.17.0.1",
            "default_bridge_interface": "br-0123456789ab",
            "caddy_network": "edge",
            "caddy_address": "172.24.0.2",
            "caddy_interface": "caddy-test",
            "host_gateway": "172.17.0.1",
        })
        commands = [call.args[0] for call in host.call_args_list]
        self.assertEqual(commands, [
            ["inspect", "caddy", "--format",
             '{"Running":{{json .State.Running}},"Networks":{{json .NetworkSettings.Networks}}}'],
            ["network", "inspect", self.caddy_network_id, "--format",
             '{"Id":{{json .Id}},"Driver":{{json .Driver}},"Options":{{json .Options}}}'],
            ["network", "inspect", "bridge", "--format",
             '{"IPAMConfig":{{json .IPAM.Config}},"Id":{{json .Id}},"Options":{{json .Options}}}'],
        ])
        self.assertNotIn("Env", str(commands))
        self.assertNotIn("admin", str(commands).lower())

    def test_stopped_and_absent_container_rejected(self):
        with self.assertRaisesRegex(ValueError, "not running"):
            self.topology(self.inspect(running=False))
        with patch.object(self.boundary, "host_command",
                          side_effect=engine.RouteError("absent")):
            with self.assertRaisesRegex(ValueError, "absent"):
                self.boundary.topology()
        output = io.StringIO()
        with patch.object(engine, "DockerBoundary", return_value=self.boundary), \
                patch.object(self.boundary, "host_command",
                             side_effect=engine.RouteError("absent")), \
                redirect_stdout(output):
            self.assertEqual(engine.main(["topology", "--json"]), 1)
        self.assertEqual(output.getvalue(), "")

    def test_malformed_json_rejected_at_each_inspection_stage(self):
        for index in range(3):
            responses = self.inspect()
            responses[index] = b'{"broken":'
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.topology(responses)
        responses = self.inspect()
        responses[0] = b'{"Running":true,"Networks":{"edge":{},"edge":{}}}'
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            self.topology(responses)

    def test_wrong_network_or_nonstatic_address_rejected(self):
        variants = [
            {"bridge": {}},
            {"edge": self.networks["edge"], "other": {}},
            {"edge": {"IPAddress": "172.24.0.2", "IPAMConfig": None}},
            {"edge": {"IPAddress": "172.24.0.3",
                      "IPAMConfig": {"IPv4Address": "172.24.0.2"}}},
            {"edge": {"IPAddress": "fd00::2",
                      "IPAMConfig": {"IPv4Address": "172.24.0.2"}}},
        ]
        for networks in variants:
            with self.subTest(networks=networks), self.assertRaises(ValueError):
                self.topology(self.inspect(networks=networks))

    def test_caddy_interface_uses_edge_identity_separately_from_default_bridge(self):
        accepted = self.topology(self.inspect())
        self.assertEqual(accepted["caddy_interface"], "caddy-test")
        self.assertEqual(accepted["default_bridge_interface"], "br-0123456789ab")
        derived = self.topology(self.inspect(caddy_network={
            "Id": self.caddy_network_id, "Driver": "bridge", "Options": {}}))
        self.assertEqual(derived["caddy_interface"], "br-aaaaaaaaaaaa")
        self.assertEqual(derived["default_bridge_interface"], "br-0123456789ab")
        self.assertNotEqual(derived["caddy_interface"], derived["default_bridge_interface"])

    def test_caddy_network_id_must_be_exactly_64_lowercase_hex(self):
        for network_id in (None, "", "a" * 12, "a" * 63, "a" * 65,
                           "A" * 64, "g" * 64, 123):
            networks = copy.deepcopy(self.networks)
            networks["edge"]["NetworkID"] = network_id
            with self.subTest(network_id=network_id), \
                    self.assertRaisesRegex(ValueError, "network identity is malformed"):
                self.topology(self.inspect(networks=networks))

    def test_caddy_network_mismatch_driver_options_and_interface_rejected(self):
        variants = [
            dict(self.caddy_network, Id="b" * 64),
            dict(self.caddy_network, Driver="overlay"),
            dict(self.caddy_network, Options=None),
            dict(self.caddy_network, Options=[]),
            dict(self.caddy_network, Options={"com.docker.network.bridge.name": ""}),
            dict(self.caddy_network, Options={"com.docker.network.bridge.name": "bad/name"}),
            dict(self.caddy_network, Options={"com.docker.network.bridge.name": "a" * 16}),
            dict(self.caddy_network, Options={"com.docker.network.bridge.name": 123}),
        ]
        for caddy_network in variants:
            with self.subTest(caddy_network=caddy_network), self.assertRaises(ValueError):
                self.topology(self.inspect(caddy_network=caddy_network))

    def test_missing_duplicate_ipv6_only_or_malformed_gateway_rejected(self):
        variants = [
            [],
            [{"Gateway": "fd00::1"}],
            [{"Gateway": "172.17.0.1"}, {"Gateway": "172.17.0.1"}],
            [{"Gateway": "172.18.0.1"}],
            [{"Gateway": "not-an-ip"}],
            {"Gateway": "172.17.0.1"},
        ]
        for bridge in variants:
            with self.subTest(bridge=bridge), self.assertRaises(ValueError):
                self.topology(self.inspect(bridge=bridge))

    def test_default_bridge_interface_requires_safe_explicit_or_derived_name(self):
        accepted = self.topology(self.inspect())
        self.assertEqual(accepted["default_bridge_interface"], "br-0123456789ab")
        responses = self.inspect(default_options={"com.docker.network.bridge.name": "docker-test"})
        self.assertEqual(self.topology(responses)["default_bridge_interface"], "docker-test")
        for default_id, default_options in [
                ("bad", {}),
                ("0123456789abcdef", []),
                ("0123456789abcdef", {"com.docker.network.bridge.name": "bad/name"})]:
            responses = self.inspect(default_id=default_id, default_options=default_options)
            with self.subTest(default_id=default_id, default_options=default_options), \
                    self.assertRaises(ValueError):
                self.topology(responses)

    def test_command_failure_reports_bounded_adapter_diagnostic(self):
        error = subprocess.CalledProcessError(
            1, "docker", stderr=(json.dumps({"level": "warn", "msg": "ignore warning"}) + "\n" +
                                  json.dumps({"level": "error", "msg": "-:10: unrecognized global option: tls"}) + "\n").encode())
        with patch("subprocess.run", side_effect=error):
            with self.assertRaisesRegex(ValueError, "unrecognized global option: tls"):
                engine.DockerBoundary().command(["adapt"])
        api_error = subprocess.CalledProcessError(
            22, "curl", output=b'{"error":"loading config: unknown field \\"tls_alpn\\""}',
            stderr=b"curl: (22) The requested URL returned error: 400")
        with patch("subprocess.run", side_effect=api_error):
            with self.assertRaisesRegex(ValueError, 'unknown field.*tls_alpn'):
                engine.DockerBoundary().command(["load"])

    def test_missing_duplicate_ipv6_only_mismatched_or_unrelated_hosts_rejected(self):
        variants = [
            b"127.0.0.1 localhost\n",
            b"fd00::1 host.docker.internal\n",
            b"172.17.0.1 host.docker.internal\n172.17.0.1 host.docker.internal\n",
            b"172.17.0.1 host.docker.internal\n172.18.0.1 host.docker.internal\n",
            b"172.18.0.1 host.docker.internal\n",
            b"not-an-ip host.docker.internal\n",
        ]
        for hosts in variants:
            with self.subTest(hosts=hosts), self.assertRaises(ValueError):
                self.topology(self.inspect(), hosts=hosts)
        accepted = self.topology(self.inspect(), hosts=(
            b"172.99.0.1 unrelated # host.docker.internal\n"
            b"172.98.0.1 host.docker.internal.invalid\n"
            b"172.17.0.1 host.docker.internal host.docker.internal\n"))
        self.assertEqual(accepted["host_gateway"], "172.17.0.1")


class TransactionTests(unittest.TestCase):
    def setUp(self):
        scratch = Path.home() / ".tmpdir"
        scratch.mkdir(mode=0o700, exist_ok=True)
        self.root = Path(tempfile.mkdtemp(prefix="caddy-engine-", dir=scratch))
        (self.root / "Caddyfile").write_text("dns-global\n")
        (self.root / "routes.d").mkdir()
        self.boundary = Boundary()
        self.registry = engine.Registry(self.root, self.boundary)
        self.prior = {"version": 1, "entries": {}, "legacy": {}}
        self.candidate = copy.deepcopy(self.prior)
        self.candidate["entries"]["app"] = {"intent": "private", "policy": engine.policy(private_policy())}
        # Compilation itself is tested separately; transactional fixture contains
        # desired state verbatim so loss of any metadata is observable.
        self.registry.compile = lambda state, require_dns_default=True: (recorded_config(state), {})

    def test_converged_unchanged_transaction_skips_reload(self):
        self.boundary.live = recorded_config(self.prior)
        self.registry.transact(self.prior, copy.deepcopy(self.prior))
        self.assertEqual(self.boundary.loads, [])
        self.assertFalse((self.root / ".route-journal.json").exists())

    def prepare_rebind(self):
        def compiled(state, require_dns_default=True):
            result = recorded_config(state)
            result["apps"]["tls"] = dns_global()["apps"]["tls"]
            result["storage"] = {"module": "file_system", "root": "/data/caddy"}
            return result, {}
        self.registry.compile = compiled
        prior = copy.deepcopy(self.candidate)
        prior["entries"]["app"]["policy"]["upstream"] = {
            "transport": "host_tcp", "host": "192.0.2.20", "port": 6767}
        prior["entries"]["other"] = {
            "intent": "public", "snippet": "other.example.invalid { respond 200 }"}
        self.registry.write(".route-state.json", prior)
        self.boundary.live = self.registry.compile(prior)[0]
        expected, target = self.root / "expected.json", self.root / "target.json"
        expected.write_text(json.dumps(prior["entries"]["app"]["policy"]["upstream"]))
        target.write_text(json.dumps({"transport": "edge_tcp", "host": "omnigent", "port": 8000}))
        return prior, ["rebind-private", "app", "--expected-upstream", str(expected),
                       "--upstream", str(target)]

    def run_rebind(self, args):
        with patch.object(engine, "Registry", return_value=self.registry):
            return engine.main(args)

    def test_rebind_preserves_policy_unrelated_files_and_reservation(self):
        prior, args = self.prepare_rebind()
        files = {"Caddyfile": engine.snapshot(self.root / "Caddyfile")}
        self.assertEqual(self.run_rebind(args), 0)
        state = self.registry.state()
        expected = copy.deepcopy(prior)
        expected["entries"]["app"]["policy"]["upstream"] = {
            "transport": "edge_tcp", "host": "omnigent", "port": 8000}
        expected["entries"]["app"]["reserved_host_ports"] = [6767]
        self.assertEqual(state, expected)
        self.assertEqual(self.boundary.live, self.registry.compile(expected)[0])
        self.assertEqual(self.boundary.live["apps"]["tls"], dns_global()["apps"]["tls"])
        self.assertEqual(self.boundary.live["storage"]["root"], "/data/caddy")
        self.assertEqual(engine.host_tcp_ports(state), {6767})
        for name, data in files.items():
            self.assertEqual(engine.snapshot(self.root / name), data)
        with self.assertRaises(engine.RouteError):
            engine.public_upstreams({"handler": "reverse_proxy", "upstreams": [
                {"dial": "alias:6767"}]}, engine.host_tcp_ports(state))
        self.assertEqual(self.run_rebind(args), 1)  # old expectation is now stale

    def test_rebind_stale_and_invalid_replacement_do_not_mutate(self):
        prior, args = self.prepare_rebind()
        for path, value in ((args[3], {"transport": "host_tcp", "host": "192.0.2.21", "port": 6767}),
                            (args[5], {"transport": "edge_tcp", "host": "bad.invalid", "port": 8000})):
            original = Path(path).read_text()
            Path(path).write_text(json.dumps(value))
            self.assertEqual(self.run_rebind(args), 1)
            self.assertEqual(self.registry.state(), prior)
            self.assertEqual(self.boundary.loads, [])
            Path(path).write_text(original)

    def test_rebind_pending_journals_refuse_without_recovery(self):
        prior, args = self.prepare_rebind()
        self.registry.write(".route-journal.json", engine.seal_journal({
            "version": 1, "recovery": prior, "config": recorded_config(prior)}))
        self.assertEqual(self.run_rebind(args), 1)
        self.assertEqual(self.boundary.loads, [])
        self.assertTrue(self.registry.route_journal())
        self.registry.write(".route-journal.json", {})
        with patch.object(self.registry, "provision_journal", return_value={"pending": True}):
            self.assertEqual(self.run_rebind(args), 1)
        self.assertEqual(self.boundary.loads, [])

    def test_rebind_foreign_drift_refuses(self):
        prior, args = self.prepare_rebind()
        self.boundary.live = {"foreign": True}
        self.assertEqual(self.run_rebind(args), 1)
        self.assertEqual(self.registry.state(), prior)
        self.assertEqual(self.boundary.loads, [])

    def test_rebind_foreign_legacy_file_and_corrupt_manifest_refuse(self):
        prior, args = self.prepare_rebind()
        path = self.root / "routes.d/app.caddy"
        path.write_text("foreign.example.invalid { respond 200 }")
        self.assertEqual(self.run_rebind(args), 1)
        self.assertEqual(self.boundary.loads, [])
        self.assertEqual(self.registry.read(".route-state.json", {}), prior)
        self.assertEqual(path.read_text(), "foreign.example.invalid { respond 200 }")
        manifest = self.root / ".route-state.json"
        value = json.loads(manifest.read_text())
        value["checksum"] = "invalid"
        manifest.write_text(json.dumps(value))
        self.assertEqual(self.run_rebind(args), 1)
        self.assertEqual(self.boundary.loads, [])

    def test_rebind_tls_storage_or_invalid_candidate_refuses_before_journal(self):
        prior, args = self.prepare_rebind()
        original = self.registry.compile
        for field in ("tls", "storage", "invalid"):
            def compile_changed(state, require_dns_default=True, field=field):
                result = original(state, require_dns_default)
                if state["entries"]["app"]["policy"]["upstream"]["transport"] == "edge_tcp":
                    if field == "invalid":
                        raise engine.RouteError("invalid combined candidate")
                    if field == "tls":
                        result[0]["apps"]["tls"] = {}
                    else:
                        result[0]["storage"] = {}
                return result
            with self.subTest(field=field), patch.object(self.registry, "compile", side_effect=compile_changed):
                self.assertEqual(self.run_rebind(args), 1)
                self.assertEqual(self.registry.state(), prior)
                self.assertEqual(self.boundary.loads, [])
                self.assertFalse(self.registry.route_journal())

    def test_rebind_failed_activation_restores_old_endpoint(self):
        prior, args = self.prepare_rebind()
        self.boundary.failures, self.boundary.ambiguous = 1, True
        self.assertEqual(self.run_rebind(args), 1)
        self.assertEqual(self.registry.state(), prior)
        self.assertEqual(self.boundary.live, self.registry.compile(prior)[0])
        self.assertFalse(self.registry.route_journal())

    def test_rebind_interruption_and_failed_compensation_recover_old_endpoint(self):
        prior, args = self.prepare_rebind()
        original = self.registry.write
        def interrupted(name, value):
            if name == ".route-state.json":
                raise KeyboardInterrupt()
            original(name, value)
        with (patch.object(self.registry, "write", side_effect=interrupted),
              self.assertRaises(KeyboardInterrupt)):
            self.run_rebind(args)
        self.assertTrue(self.registry.route_journal())
        self.registry.recover()
        self.assertEqual(self.registry.state(), prior)
        self.assertEqual(self.boundary.live, self.registry.compile(prior)[0])
        self.boundary.failures = 2
        self.assertEqual(self.run_rebind(args), 1)
        self.assertTrue(self.registry.route_journal())
        self.registry.recover()
        self.assertEqual(self.registry.state(), prior)

    def test_rebind_deny_stays_deny_and_ordinary_registration_keeps_reservation(self):
        prior, args = self.prepare_rebind()
        prior["entries"]["app"]["intent"] = "deny"
        self.registry.write(".route-state.json", prior)
        self.boundary.live = self.registry.compile(prior)[0]
        self.assertEqual(self.run_rebind(args), 0)
        state = self.registry.state()
        self.assertEqual(state["entries"]["app"]["intent"], "deny")
        target = self.root / "policy.json"
        target.write_text(json.dumps(state["entries"]["app"]["policy"]))
        with patch.object(engine, "Registry", return_value=self.registry):
            self.assertEqual(engine.main(["register-private", "app", str(target)]), 0)
        self.assertEqual(engine.host_tcp_ports(self.registry.state()), {6767})

    def test_unchanged_but_drifted_transaction_still_reconciles(self):
        self.boundary.live = {}
        self.registry.transact(self.prior, copy.deepcopy(self.prior))
        self.assertEqual(self.boundary.loads, [recorded_config(self.prior)])
        self.assertEqual(self.boundary.live, recorded_config(self.prior))

    def test_failed_first_private_retains_deny_intent(self):
        self.boundary.failures = 1
        with self.assertRaises(engine.RouteError):
            self.registry.transact(self.prior, self.candidate)
        state = self.registry.state()
        self.assertEqual(state["entries"]["app"]["intent"], "deny")
        self.assertEqual(self.boundary.live["fixture"], state)

    def test_ambiguous_load_compensated(self):
        self.boundary.failures, self.boundary.ambiguous = 1, True
        with self.assertRaises(engine.RouteError):
            self.registry.transact(self.prior, self.candidate)
        self.assertEqual(self.boundary.live["fixture"]["entries"]["app"]["intent"], "deny")

    def test_replacement_failure_keeps_prior_private(self):
        prior = copy.deepcopy(self.candidate)
        self.candidate["entries"]["app"]["policy"]["allowed_sources"][0] = "192.0.2.11/32"
        self.boundary.failures = 1
        with self.assertRaises(engine.RouteError):
            self.registry.transact(prior, self.candidate)
        self.assertEqual(self.registry.state(), prior)

    def test_private_upstream_update_never_abandons_reservation(self):
        prior = copy.deepcopy(self.candidate)
        prior["entries"]["app"]["policy"]["upstream"] = {
            "transport": "host_tcp", "host": "192.0.2.20", "port": 5173}
        self.registry.write(".route-state.json", prior)
        for field, value in (("port", 6000), ("host", "192.0.2.21"), ("transport", "edge_tcp")):
            for intent in ("private", "deny"):
                candidate = copy.deepcopy(prior)
                candidate["entries"]["app"]["intent"] = intent
                candidate["entries"]["app"]["policy"]["upstream"][field] = value
                with self.subTest(field=field, intent=intent), self.assertRaises(ValueError):
                    self.registry.transact(prior, candidate)
                self.assertEqual(self.registry.state(), prior)
                self.assertEqual(self.boundary.loads, [])
                self.assertFalse((self.root / ".route-journal.json").exists())

    def test_crash_before_disk_commit_journal_recovers_gate(self):
        original = self.registry.write
        def interrupted(name, value):
            if name == ".route-state.json":
                raise KeyboardInterrupt()
            original(name, value)
        self.registry.write = interrupted
        with self.assertRaises(KeyboardInterrupt):
            self.registry.transact(self.prior, self.candidate)
        self.registry.write = original
        self.registry.recover()
        self.assertEqual(self.registry.state()["entries"]["app"]["intent"], "deny")

    def test_failed_compensation_retains_journal(self):
        self.boundary.failures = 2
        with self.assertRaises(engine.RouteError):
            self.registry.transact(self.prior, self.candidate)
        self.assertTrue(self.registry.read(".route-journal.json", {}))
        self.registry.recover()
        self.assertEqual(self.registry.state()["entries"]["app"]["intent"], "deny")

    def test_tampered_valid_json_recovery_never_loads_or_commits(self):
        self.registry.write(".route-state.json", self.candidate)
        prior_bytes = engine.snapshot(self.root / ".route-state.json")
        journal = engine.seal_journal({"version": 1, "recovery": self.candidate,
                                      "config": recorded_config(self.candidate)})
        journal["config"]["apps"]["http"]["servers"]["srv0"]["strict_sni_host"] = False
        self.registry.write(".route-journal.json", journal)
        with self.assertRaises(ValueError):
            self.registry.recover()
        self.assertEqual(self.boundary.loads, [])
        self.assertEqual(engine.snapshot(self.root / ".route-state.json"), prior_bytes)
        self.assertEqual(self.registry.read(".route-journal.json", {}), journal)

    def test_resealed_wrong_gate_or_upstream_rejected_without_mutable_files(self):
        for change in ("gate", "upstream", "hostname", "handler"):
            with self.subTest(change=change):
                config = recorded_config(self.candidate)
                route = config["apps"]["http"]["servers"]["srv0"]["routes"][0]
                branch = route["handle"][0]["routes"][0]
                if change == "gate":
                    branch["match"][0]["remote_ip"]["ranges"] = ["192.0.2.99/32"]
                elif change == "upstream":
                    branch["handle"][0]["upstreams"][0]["dial"] = "other:5173"
                elif change == "hostname":
                    route["match"][0]["host"] = ["other.example.invalid"]
                else:
                    branch["handle"].append({"handler": "file_server"})
                self.registry.write(".route-journal.json", engine.seal_journal({
                    "version": 1, "recovery": self.candidate, "config": config}))
                with self.assertRaises(ValueError):
                    self.registry.recover()
                self.assertEqual(self.boundary.loads, [])
                self.assertFalse((self.root / ".route-state.json").exists())

    def test_old_unversioned_journal_rejected(self):
        self.registry.write(".route-journal.json", {"recovery": self.prior, "config": {}})
        with self.assertRaises(ValueError):
            self.registry.recover()
        self.assertEqual(self.boundary.loads, [])

    def test_manifest_disk_checksum_is_removed_only_after_verification(self):
        self.registry.write(".route-state.json", self.candidate)
        disk = engine.decode(engine.snapshot(self.root / ".route-state.json"))
        self.assertEqual(set(disk), {"version", "entries", "legacy", "checksum"})
        engine.verify_journal(disk)
        self.assertEqual(self.registry.read(".route-state.json", {}), self.candidate)
        self.assertNotIn("checksum", self.registry.state())

    def test_valid_json_manifest_cidr_or_app_loss_rejected_before_load(self):
        for change in ("cidr", "remove-app"):
            self.registry.write(".route-state.json", self.candidate)
            disk = engine.decode(engine.snapshot(self.root / ".route-state.json"))
            if change == "cidr":
                disk["entries"]["app"]["policy"]["allowed_sources"][0] = "192.0.2.99/32"
            else:
                del disk["entries"]["app"]
            corrupted = engine.encoded(disk)
            (self.root / ".route-state.json").write_bytes(corrupted)
            with patch.object(engine, "Registry", return_value=self.registry), \
                    patch.object(self.registry, "write", side_effect=AssertionError("corrupt state wrote")):
                self.assertEqual(engine.main(["reconcile"]), 1)
            self.assertEqual(self.boundary.loads, [])
            self.assertEqual(engine.snapshot(self.root / ".route-state.json"), corrupted)

    def test_unsealed_manifest_requires_explicit_migration(self):
        (self.root / ".route-state.json").write_bytes(engine.encoded(self.candidate))
        with self.assertRaisesRegex(ValueError, "migration"):
            self.registry.state()
        self.assertEqual(self.boundary.loads, [])

    def test_initialized_lost_state_never_reimports_old_public_snippet(self):
        old = self.root / "routes.d/app.caddy"
        old.write_text("app.example.invalid { respond public 200 }\n")
        prior = self.registry.state()
        candidate = copy.deepcopy(prior)
        candidate["entries"]["app"] = self.candidate["entries"]["app"]
        self.registry.transact(prior, candidate)
        self.assertTrue(self.registry.initialized())
        (self.root / ".route-state.json").unlink()
        before = len(self.boundary.loads)
        with self.assertRaisesRegex(ValueError, "manifest missing"):
            self.registry.state()
        with patch.object(engine, "Registry", return_value=self.registry):
            self.assertEqual(engine.main(["reconcile"]), 1)
        self.assertEqual(len(self.boundary.loads), before)
        self.assertEqual(old.read_text(), "app.example.invalid { respond public 200 }\n")
        self.assertEqual(self.boundary.live["fixture"]["entries"]["app"]["intent"], "private")

    def test_valid_pending_journal_reconstructs_initialized_lost_state(self):
        self.registry.transact(self.prior, self.candidate)
        self.registry.write(".route-journal.json", engine.seal_journal({
            "version": 1, "recovery": self.candidate,
            "config": recorded_config(self.candidate)}))
        (self.root / ".route-state.json").unlink()
        self.registry.recover()
        self.assertEqual(self.registry.state(), self.candidate)
        engine.verify_journal(engine.decode(engine.snapshot(self.root / ".route-state.json")))
        self.assertEqual(self.boundary.live["fixture"], self.candidate)

    def test_initial_marker_is_durable_after_journal_before_first_load(self):
        original_load = self.boundary.load
        def checked_load(config):
            self.assertTrue(self.registry.initialized())
            self.assertTrue(self.registry.route_journal())
            original_load(config)
        with patch.object(self.boundary, "load", side_effect=checked_load):
            self.registry.transact(self.prior, self.candidate)
        self.assertEqual(self.registry.state(), self.candidate)

    def test_first_ever_legacy_import_requires_no_state_or_marker(self):
        (self.root / "routes.d/app.caddy").write_text("app.example.invalid { respond public 200 }\n")
        self.assertFalse(self.registry.initialized())
        self.assertEqual(self.registry.state()["entries"]["app"]["intent"], "public")
        (self.root / ".route-initialized").write_text("{}\n")
        with self.assertRaisesRegex(ValueError, "marker"):
            self.registry.state()

    def test_effective_drift_no_hash_shortcut(self):
        self.registry.transact(self.prior, self.candidate)
        self.assertEqual(self.registry.inspect(self.candidate)["status"], "effective")
        self.boundary.live = {"changed": True}
        self.assertEqual(self.registry.inspect(self.candidate)["status"], "drift")
        with patch.object(self.boundary, "effective", side_effect=engine.RouteError("offline")):
            self.assertEqual(self.registry.inspect(self.candidate)["status"], "unavailable")

    def test_list_clean_and_pending_are_read_only_with_explicit_flags(self):
        self.registry.transact(self.prior, self.candidate)
        before = len(self.boundary.loads)
        for pending in (False, True):
            if pending:
                self.registry.write(".route-journal.json", engine.seal_journal({
                    "version": 1, "recovery": self.candidate,
                    "config": recorded_config(self.candidate)}))
            output = io.StringIO()
            with patch.object(engine, "Registry", return_value=self.registry), \
                    patch.object(self.registry, "recover", side_effect=AssertionError("list recovered")), \
                    patch.object(self.registry, "recover_provision", side_effect=AssertionError("list recovered provision")), \
                    patch.object(self.registry, "write", side_effect=AssertionError("list wrote")), \
                    redirect_stdout(output):
                self.assertEqual(engine.main(["list", "--json"]), 1 if pending else 0)
            report = engine.decode(output.getvalue().encode())
            self.assertIs(report["pending_provision"], False)
            self.assertIs(report["pending_recovery"], pending)
            self.assertEqual(report["status"], "unavailable" if pending else "effective")
            self.assertEqual(len(self.boundary.loads), before)

    def test_public_workflow_and_private_downgrade_guard(self):
        source = self.root / "input.caddy"
        source.write_text("app.example.invalid { respond 200 }\n")
        with patch.object(engine, "Registry", return_value=self.registry):
            self.assertEqual(engine.main(["register", "app", str(source)]), 0)
            self.assertEqual(self.registry.state()["entries"]["app"]["intent"], "public")
            self.registry.transact(self.registry.state(), self.candidate)
            self.assertEqual(engine.main(["register", "app", str(source)]), 1)
            self.assertEqual(engine.main(["convert-public", "app", str(source)]), 1)
            self.assertEqual(engine.main(["deregister", "app"]), 0)
            self.assertEqual(self.registry.state()["entries"]["app"]["intent"], "deny")
            with patch.object(self.boundary, "adapt", return_value=config(), create=True):
                self.assertEqual(engine.main(["convert-public", "app", str(source)]), 0)
            self.assertEqual(self.registry.state()["entries"]["app"]["intent"], "public")

    def test_legacy_public_files_preserved_and_suppressed(self):
        file = self.root / "routes.d/app.caddy"
        file.write_text("app.example.invalid { respond 200 }\n")
        prior = self.registry.state()
        candidate = copy.deepcopy(prior)
        del candidate["entries"]["app"]
        self.registry.transact(prior, candidate)
        self.assertNotIn("app", self.registry.state()["entries"])
        self.assertEqual(file.read_text(), "app.example.invalid { respond 200 }\n")
        file.write_text("changed\n")
        with self.assertRaises(ValueError):
            self.registry.state()

    def test_duplicate_host_rejected_before_load(self):
        registry = engine.Registry(self.root, self.boundary)
        self.boundary.adapt = lambda text: dns_global() if text == "dns-global\n" else config()
        state = copy.deepcopy(self.prior)
        for app in ("one", "two"):
            state["entries"][app] = {"intent": "public", "snippet": "app.example.invalid { respond 200 }"}
        with self.assertRaises(ValueError):
            registry.compile(state)
        self.assertEqual(self.boundary.loads, [])

    def test_register_and_reconcile_entry_points_retain_dns01_default(self):
        self.registry.compile = engine.Registry.compile.__get__(self.registry, engine.Registry)
        self.boundary.adapt = lambda text: dns_global() if text == "dns-global\n" else config()
        source = self.root / "input.caddy"
        source.write_text("app.example.invalid { respond 200 }\n")
        with patch.object(engine, "Registry", return_value=self.registry):
            self.assertEqual(engine.main(["register", "app", str(source)]), 0)
        issuer = self.boundary.live["apps"]["tls"]["automation"]["policies"][0]["issuers"][0]
        self.assertEqual(issuer["challenges"], {
            "dns": {"provider": {"name": "acmedns"}},
            "http": {"disabled": True}, "tls-alpn": {"disabled": True}})
        self.assertEqual(issuer["email"], "operator@example.invalid")
        self.assertIn("ca", issuer)
        self.boundary.live = {}
        with patch.object(engine, "Registry", return_value=self.registry):
            self.assertEqual(engine.main(["reconcile"]), 0)
        self.assertEqual(self.boundary.live["apps"]["tls"],
                         dns_global()["apps"]["tls"])

    def test_registration_entry_point_refuses_missing_default_and_explicit_fallback(self):
        self.registry.compile = engine.Registry.compile.__get__(self.registry, engine.Registry)
        source = self.root / "input.caddy"
        source.write_text("app.example.invalid { respond 200 }\n")
        self.boundary.adapt = lambda text: {} if text == "dns-global\n" else config()
        with patch.object(engine, "Registry", return_value=self.registry):
            self.assertEqual(engine.main(["register", "app", str(source)]), 1)
        self.assertEqual(self.boundary.loads, [])
        (self.root / "Caddyfile").write_text("legacy-global\n")
        site = config()
        site["apps"]["tls"] = {"automation": {"policies": [{
            "subjects": ["app.example.invalid"], "issuers": [{"module": "acme"}]
        }]}}
        self.boundary.adapt = lambda text: dns_global() if text == "legacy-global\n" else site
        with patch.object(engine, "Registry", return_value=self.registry):
            self.assertEqual(engine.main(["register", "app", str(source)]), 1)
        self.assertEqual(self.boundary.loads, [])

    def test_temporary_public_registration_compiles_logs_then_returns_to_empty(self):
        # Isolated registry plus recorded adapter shapes, never a real HTTP load.
        registry = engine.Registry(self.root, self.boundary)
        candidate = copy.deepcopy(self.prior)
        snippet = "app.example.invalid { respond fixture 200 }\n"
        source = self.root / "input.caddy"
        source.write_text(snippet)
        candidate["entries"]["app"] = {"intent": "public",
            "snippet": engine.snapshot(source).decode()}
        self.boundary.adapt = lambda text: dns_global() if text == "dns-global\n" else config()
        registry.transact(self.prior, candidate)
        self.assertEqual(registry.state()["entries"], candidate["entries"])
        self.assertEqual(self.boundary.live["apps"]["http"]["servers"]["srv0"]["logs"],
                         {"default_logger_name": "access"})
        registry.transact(candidate, self.prior)
        self.assertEqual(self.boundary.live, dns_global())
        self.assertEqual(registry.state()["entries"], {})
        self.assertEqual(registry.state()["legacy"], {})

    def test_host_wildcard_allows_only_paired_apex(self):
        registry = engine.Registry(self.root, self.boundary)
        for app, names, allowed in (
            ("host-wildcard", ["host.example.invalid", "*.host.example.invalid"], True),
            ("host-wildcard", ["other.example.invalid", "*.host.example.invalid"], False),
            ("dev-wildcard", ["host.example.invalid", "*.host.example.invalid"], False),
        ):
            with self.subTest(app=app, names=names):
                state = copy.deepcopy(self.prior)
                state["entries"] = {app: {"intent": "public", "snippet": "fixture {}"}}
                adapted = config()
                adapted["apps"]["http"]["servers"]["srv0"]["routes"][0]["match"][0]["host"] = names
                self.boundary.adapt = lambda text: dns_global() if text == "dns-global\n" else adapted
                if allowed:
                    registry.compile(state)
                else:
                    with self.assertRaises(ValueError):
                        registry.compile(state)

    def test_production_compile_checks_full_combined_public_backend(self):
        state = copy.deepcopy(self.prior)
        p = engine.policy(private_policy())
        p["upstream"] = {"transport": "host_tcp", "host": "192.0.2.20", "port": 5173}
        state["entries"]["private"] = {"intent": "deny", "policy": p}
        state["entries"]["public"] = {"intent": "public", "snippet": "public.example.invalid { reverse_proxy host.docker.internal:8080 }"}
        private_only = copy.deepcopy(state)
        del private_only["entries"]["public"]
        private_config = {"apps": recorded_config(private_only)["apps"]}
        registry = engine.Registry(self.root, self.boundary)
        combined_conflict = False
        def adapt(text):
            if text == "dns-global\n":
                return dns_global()
            has_private = "app.example.invalid" in text
            has_public = "public.example.invalid" in text
            public = config("public.example.invalid", [{"handler": "reverse_proxy",
                "upstreams": [{"dial": "host.docker.internal:5173" if has_private and combined_conflict else "host.docker.internal:8080"}]}])
            if not has_private:
                return public
            result = copy.deepcopy(private_config)
            if has_public:
                result["apps"]["http"]["servers"]["srv0"]["routes"].extend(
                    public["apps"]["http"]["servers"]["srv0"]["routes"])
            return result
        self.boundary.adapt = adapt
        compiled, _ = registry.compile(state)
        self.assertTrue(compiled["apps"]["http"]["servers"]["srv0"]["strict_sni_host"])
        report = registry.inspect(state)
        public = next(row for row in report["routes"] if row["app"] == "public")
        self.assertEqual(public["upstreams"], [{"host": "host.docker.internal", "port": 8080}])
        combined_conflict = True
        with self.assertRaises(ValueError):
            registry.compile(state)
        self.assertEqual(self.boundary.loads, [])

    def test_resealed_recovery_public_alias_conflict_never_loads(self):
        state = copy.deepcopy(self.candidate)
        state["entries"]["app"]["policy"]["upstream"] = {
            "transport": "host_tcp", "host": "192.0.2.20", "port": 5173}
        c = recorded_config(state)
        public = config("public.example.invalid", [{"handler": "reverse_proxy",
                         "upstreams": [{"dial": "host.docker.internal:5173"}]}])
        c["apps"]["http"]["servers"]["srv0"]["routes"].extend(
            public["apps"]["http"]["servers"]["srv0"]["routes"])
        self.registry.write(".route-journal.json", engine.seal_journal({
            "version": 1, "recovery": state, "config": c}))
        with self.assertRaises(ValueError):
            self.registry.recover()
        self.assertEqual(self.boundary.loads, [])
        self.assertFalse((self.root / ".route-state.json").exists())

    def test_snapshot_symlink_components_and_bounds(self):
        source = self.root / "input"
        source.write_text("hello")
        link = self.root / "link"
        link.symlink_to(source)
        with self.assertRaises(OSError):
            engine.snapshot(link)
        directory = self.root / "directory"
        directory.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            engine.snapshot(directory / "input")
        source.write_bytes(b"x" * (engine.LIMIT + 1))
        with self.assertRaises(ValueError):
            engine.snapshot(source)

    def test_lock_serializes_threads_and_inherited_descriptor(self):
        reached = threading.Event()
        def acquire():
            with self.registry.locked():
                reached.set()
        with self.registry.locked():
            worker = threading.Thread(target=acquire)
            worker.start()
            self.assertFalse(reached.wait(0.05))
        worker.join(timeout=2)
        self.assertTrue(reached.is_set())
        with (self.root / ".routes.lock").open("a") as inherited:
            fcntl.flock(inherited, fcntl.LOCK_EX)
            with patch.dict(os.environ, CADDY_ROUTE_LOCK_FD=str(inherited.fileno())):
                with self.registry.locked():
                    pass

    def test_installed_launcher_symlink_chain_finds_adjacent_engine(self):
        installed = self.root / "installed stack/bin"
        installed.mkdir(parents=True)
        launcher = installed / "caddy-route"
        shutil.copyfile(SOURCE.parent / "caddy-route", launcher)
        launcher.chmod(0o700)
        shutil.copyfile(SOURCE, installed / "caddy_route.py")
        local = self.root / "local bin"
        local.mkdir()
        intermediate = local / "route-link"
        intermediate.symlink_to(launcher)
        command = local / "caddy-route"
        command.symlink_to("route-link")
        # Source-only definition. This subprocess must not be executed by an
        # agent until separate test execution authorization is granted.
        result = subprocess.run([str(command), "--help"], capture_output=True,
                                text=True, timeout=10, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("register-private", result.stdout)
        self.assertNotIn("can't open file", result.stderr)


class ProvisionTests(unittest.TestCase):
    setUp = TransactionTests.setUp
    @contextmanager
    def inherited(self):
        with (self.root / ".routes.lock").open("a") as descriptor:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            with patch.dict(os.environ, CADDY_ROUTE_LOCK_FD=str(descriptor.fileno())):
                with self.registry.locked():
                    yield

    def begin(self):
        self.boundary.live = self.registry.compile(self.registry.state())[0]
        self.registry.begin_provision()

    def test_legacy_dns01_config_provisions_and_recovers_without_normalization_drift(self):
        self.registry.compile = engine.Registry.compile.__get__(self.registry, engine.Registry)
        legacy = dns_global()
        challenges = legacy["apps"]["tls"]["automation"]["policies"][0]["issuers"][0]["challenges"]
        challenges.pop("http")
        challenges.pop("tls-alpn")
        self.boundary.adapt = lambda text: copy.deepcopy(legacy)
        self.boundary.live = copy.deepcopy(legacy)
        with self.inherited():
            self.registry.begin_provision()
            self.assertEqual(self.registry.provision_journal()["config"], legacy)
            self.registry.recover_provision()
        self.assertEqual(self.boundary.live, legacy)
        self.assertFalse(self.registry.provision_journal())

    def test_admin_load_fails_on_http_error_instead_of_committing_legacy_tls(self):
        boundary = engine.DockerBoundary()
        calls = []

        def command(args, data=b""):
            calls.append(args)
            if args[:2] == ["curl", "-fsS"]:
                raise engine.RouteError("The requested URL returned error: 400")
            if args[0] == "curl":
                return b"{}"
            raise AssertionError(args)

        with patch.object(boundary, "command", side_effect=command):
            with self.assertRaisesRegex(engine.RouteError, "400"):
                boundary.load(dns_global())
        self.assertEqual(calls[0][1], "-fsS")
        self.assertEqual(calls[0][-1], "http://localhost/load")

    def test_legacy_prior_provisions_and_rolls_back_before_dns01_candidate(self):
        self.registry.compile = engine.Registry.compile.__get__(self.registry, engine.Registry)
        (self.root / "Caddyfile").write_text("legacy-global\n")
        self.boundary.adapt = lambda text: {}
        self.boundary.live = {}
        with self.inherited():
            self.registry.begin_provision()
            self.assertEqual(self.registry.provision_journal()["config"], {})
            with self.assertRaisesRegex(ValueError, "DNS-01 default"):
                self.registry.finish_provision()
        self.assertEqual(self.boundary.live, {})
        self.assertFalse(self.registry.provision_journal())
        self.assertEqual(self.registry.state(), self.prior)

    def test_legacy_prior_finishes_after_dns01_template_render(self):
        self.registry.compile = engine.Registry.compile.__get__(self.registry, engine.Registry)
        (self.root / "Caddyfile").write_text("legacy-global\n")
        self.boundary.adapt = lambda text: {}
        self.boundary.live = {}
        with self.inherited():
            self.registry.begin_provision()
            self.assertEqual(self.registry.provision_journal()["config"], {})
            self.boundary.adapt = lambda text: dns_global()
            self.registry.finish_provision()
        self.assertEqual(self.boundary.live, dns_global())
        self.assertFalse(self.registry.provision_journal())
        self.assertEqual(self.registry.state(), self.prior)

    def test_upgrade_admits_legacy_empty_site_policy_then_finishes_strict(self):
        self.registry.compile = engine.Registry.compile.__get__(self.registry, engine.Registry)
        (self.root / "routes.d/app.caddy").write_text(
            "app.example.invalid { respond 200 }\n")
        adapted = config()
        adapted["apps"]["tls"] = {"automation": {"policies": [
            {"subjects": ["app.example.invalid"]},
        ]}}
        self.boundary.adapt = lambda text: dns_global() if text == "dns-global\n" else adapted
        self.boundary.live = engine.merge(
            dns_global(), adapted, require_dns_default=False)
        with self.inherited():
            self.registry.begin_provision()
            self.assertEqual(
                self.registry.provision_journal()["config"], self.boundary.live)
            self.registry.finish_provision()
        self.assertEqual(
            self.boundary.live, engine.merge(dns_global(), adapted))
        self.assertFalse(self.registry.provision_journal())

    def test_strict_reconcile_refusal_does_not_block_legacy_provision_upgrade(self):
        self.registry.compile = engine.Registry.compile.__get__(self.registry, engine.Registry)
        (self.root / "Caddyfile").write_text("legacy-global\n")
        self.boundary.adapt = lambda text: {}
        self.boundary.live = {}
        prior = self.registry.state()
        with self.assertRaisesRegex(ValueError, "DNS-01 default"):
            self.registry.transact(prior, copy.deepcopy(prior))
        with self.inherited():
            self.registry.begin_provision()
            self.assertEqual(self.registry.provision_journal()["config"], {})
            self.boundary.adapt = lambda text: dns_global()
            self.registry.finish_provision()
        self.assertEqual(self.boundary.live, dns_global())
        self.assertFalse(self.registry.provision_journal())

    def test_provision_admission_journals_drifted_legacy_config_for_exact_rollback(self):
        self.registry.compile = engine.Registry.compile.__get__(self.registry, engine.Registry)
        self.boundary.adapt = lambda text: dns_global()
        self.boundary.live = {}
        with self.inherited():
            self.registry.begin_provision()
            self.assertEqual(self.registry.provision_journal()["config"], {})
            self.registry.recover_provision()
        self.assertEqual(self.boundary.loads, [{}])
        self.assertFalse(self.registry.provision_journal())

    def test_begin_requires_inherited_lock(self):
        with patch.dict(os.environ):
            os.environ.pop("CADDY_ROUTE_LOCK_FD", None)
            with self.assertRaises(ValueError):
                self.registry.begin_provision()

    def test_abort_restores_bytes_modes_manifest_and_live(self):
        wildcard = self.root / "routes.d/zone-wildcard.caddy"
        wildcard.write_text("*.example.invalid { respond placeholder 200 }\n")
        wildcard.chmod(0o640)
        (self.root / "Caddyfile").chmod(0o640)
        with self.inherited():
            self.begin()
            prior = self.registry.provision_journal()["state"]
            (self.root / "Caddyfile").write_text("changed global\n")
            wildcard.write_text("changed wildcard\n")
            new = self.root / "routes.d/new-wildcard.caddy"
            new.write_text("*.new.example.invalid { respond 200 }\n")
            self.registry.recover_provision()
        self.assertEqual((self.root / "Caddyfile").read_text(), "dns-global\n")
        self.assertEqual((self.root / "Caddyfile").stat().st_mode & 0o777, 0o640)
        self.assertEqual(wildcard.stat().st_mode & 0o777, 0o640)
        self.assertFalse(new.exists())
        self.assertEqual(self.registry.state(), prior)
        self.assertEqual(self.boundary.live, self.registry.compile(prior)[0])

    def test_finish_new_and_dropped_wildcard_only(self):
        old = self.root / "routes.d/old-wildcard.caddy"
        old.write_text("*.old.example.invalid { respond 200 }\n")
        public = self.root / "routes.d/public.caddy"
        public.write_text("public.example.invalid { respond 200 }\n")
        with self.inherited():
            self.begin()
            old.unlink()
            new = self.root / "routes.d/new-wildcard.caddy"
            new.write_text("*.new.example.invalid { respond 200 }\n")
            self.registry.finish_provision()
        state = self.registry.state()
        self.assertNotIn("old-wildcard", state["entries"])
        self.assertNotIn("old-wildcard", state["legacy"])
        self.assertIn("new-wildcard", state["entries"])
        self.assertEqual(state["legacy"]["new-wildcard"], new.read_text())
        self.assertEqual(state["entries"]["public"]["snippet"], public.read_text())

    def test_finish_refreshes_changed_wildcard_baseline(self):
        wildcard = self.root / "routes.d/zone-wildcard.caddy"
        wildcard.write_text("*.old.example.invalid { respond 200 }\n")
        with self.inherited():
            self.begin()
            wildcard.write_text("*.new.example.invalid { respond 200 }\n")
            self.registry.finish_provision()
        state = self.registry.state()
        self.assertEqual(state["legacy"]["zone-wildcard"], wildcard.read_text())
        self.assertEqual(state["entries"]["zone-wildcard"]["snippet"], wildcard.read_text())

    def test_finish_rejects_unrelated_public_change_and_restores(self):
        public = self.root / "routes.d/public.caddy"
        public.write_text("public.example.invalid { respond 200 }\n")
        with self.inherited():
            self.begin()
            public.write_text("changed public\n")
            with self.assertRaises(ValueError):
                self.registry.finish_provision()
        # Unowned public edits are not reverted. Recovery remains visibly pending.
        self.assertTrue(self.registry.provision_journal())

    def test_restore_failure_retains_journal_and_retry(self):
        with self.inherited():
            self.begin()
            (self.root / "Caddyfile").write_text("changed\n")
            with patch.object(self.registry, "restore_file", side_effect=OSError("injected")):
                with self.assertRaises(OSError):
                    self.registry.recover_provision()
            self.assertTrue(self.registry.provision_journal())
            self.registry.recover_provision()
            self.assertFalse(self.registry.provision_journal())

    def test_failed_finish_load_compensates_prior_gate(self):
        self.registry.write(".route-state.json", self.candidate)
        with self.inherited():
            self.begin()
            self.boundary.failures, self.boundary.ambiguous = 1, True
            with self.assertRaises(engine.RouteError):
                self.registry.finish_provision()
        self.assertEqual(self.registry.state(), self.candidate)
        self.assertEqual(self.boundary.live["fixture"], self.candidate)

    def test_crash_after_load_next_normal_command_recovers(self):
        with self.inherited():
            self.begin()
            prior = self.registry.provision_journal()["state"]
            original = self.registry.write
            def interrupted(name, value):
                if name == ".route-state.json":
                    raise KeyboardInterrupt()
                original(name, value)
            with patch.object(self.registry, "write", side_effect=interrupted):
                with self.assertRaises(KeyboardInterrupt):
                    self.registry.finish_provision()
        with patch.object(engine, "Registry", return_value=self.registry):
            before = len(self.boundary.loads)
            self.assertEqual(engine.main(["list", "--json"]), 1)
            self.assertEqual(len(self.boundary.loads), before)
            self.assertTrue(self.registry.provision_journal())
            self.assertEqual(engine.main(["reconcile"]), 0)
        self.assertEqual(self.registry.state(), prior)
        self.assertFalse(self.registry.provision_journal())

    def test_missing_caddyfile_after_crash_recovers(self):
        with self.inherited():
            self.begin()
            (self.root / "Caddyfile").unlink()
        with self.registry.locked():
            self.registry.recover_provision()
        self.assertEqual((self.root / "Caddyfile").read_text(), "dns-global\n")

    def test_corrupt_provision_journal_never_loads_or_changes_files(self):
        with self.inherited():
            self.begin()
            journal = self.registry.provision_journal()
            journal["version"] = True
            self.registry.write(".provision-journal.json", journal)
            before = (self.root / "Caddyfile").read_bytes()
            with self.assertRaises(ValueError):
                self.registry.recover_provision()
            self.assertEqual((self.root / "Caddyfile").read_bytes(), before)
            self.assertEqual(self.boundary.loads, [])

    def test_validation_pending_provision_and_route_journals_is_read_only(self):
        source = self.root / "input.caddy"
        source.write_text("app.example.invalid { respond 200 }\n")
        with self.inherited():
            self.begin()
        with patch.object(engine, "Registry", return_value=self.registry):
            self.assertEqual(engine.main(["validate", "app", str(source)]), 1)
        self.assertTrue(self.registry.provision_journal())
        self.assertEqual(self.boundary.loads, [])
        self.registry.recover_provision()
        self.registry.write(".route-journal.json", {"recovery": self.prior, "config": {}})
        before = len(self.boundary.loads)
        with patch.object(engine, "Registry", return_value=self.registry):
            self.assertEqual(engine.main(["validate", "app", str(source)]), 1)
        self.assertEqual(len(self.boundary.loads), before)

    def test_boolean_manifest_version_rejected(self):
        invalid = copy.deepcopy(self.prior)
        invalid["version"] = True
        (self.root / ".route-state.json").write_bytes(engine.encoded(engine.seal_journal(invalid)))
        with self.assertRaises(ValueError):
            self.registry.state()


class SharedPermissionsTests(unittest.TestCase):
    def test_atomic_state_is_group_writable_under_restrictive_caller_umask(self):
        scratch = Path.home() / ".tmpdir"
        scratch.mkdir(mode=0o700, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="caddy-shared-", dir=scratch))
        registry = engine.Registry(root, Boundary())
        previous = os.umask(0o077)
        try:
            registry.write(".test-state.json", {"version": 1})
            registry.write(".test-state.json", {"version": 2})
        finally:
            os.umask(previous)
        self.assertEqual((root / ".test-state.json").stat().st_mode & 0o777, 0o660)

    def test_cli_umask_makes_new_lock_group_writable(self):
        scratch = Path.home() / ".tmpdir"
        scratch.mkdir(mode=0o700, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="caddy-lock-", dir=scratch))
        registry = engine.Registry(root, Boundary())
        previous = os.umask(0o007)
        try:
            with registry.locked():
                self.assertEqual((root / ".routes.lock").stat().st_mode & 0o777, 0o660)
        finally:
            os.umask(previous)


if __name__ == "__main__":
    unittest.main()
