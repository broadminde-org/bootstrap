"""Explicitly authorized, non-mutating production-path adapter check.

uv run --no-project python init.d/60-caddy/tests/operator_caddy_adapter.py \
    --caddy /absolute/path/to/custom-caddy

Requires explicitly selected Caddy 2.11.4 with acmedns and CrowdSec modules.
Alternatively select an existing container with `--container caddy`, after explicit
authorization for non-mutating Docker exec. No container is created or restarted.
Missing/incompatible binary produces PENDING error, never installs anything.
Calls Registry.compile using the production wrappers/global/TLS merge; only
version, module listing and adaptation are run, never validation/load/live API.
This is adapter evidence, not remote Host/SNI or packet-path acceptance.
"""

import argparse
import importlib.util
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "stack/bin/caddy_route.py"
SPEC = importlib.util.spec_from_file_location("route_engine", SOURCE)
engine = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(engine)
BINARY = None
CONTAINER = None


class ActualBoundary:
    def __init__(self, binary: Path, root: Path):
        self.binary = binary
        # Do not inherit host credentials or provider settings into the fixture.
        self.environment = {"PATH": os.defpath, "HOME": str(root),
                            "CROWDSEC_BOUNCER_KEY": "adapter-fixture-not-a-credential"}
        self.inputs = []

    def command(self, arguments: list, data: bytes = b"") -> bytes:
        try:
            command = [str(self.binary), *arguments]
            if CONTAINER is not None:
                # Do not inherit the container's provider credentials or live config.
                command = ["docker", "exec", "-i", CONTAINER, "env", "-i",
                           "PATH=/usr/bin:/bin", "HOME=/nonexistent",
                           "CROWDSEC_BOUNCER_KEY=adapter-fixture-not-a-credential",
                           "caddy", *arguments]
            result = subprocess.run(command, input=data,
                                    capture_output=True, check=True, timeout=30,
                                    env=self.environment)
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError("PENDING: selected custom adapter command failed") from error
        return result.stdout

    def check_binary(self) -> None:
        version = self.command(["version"]).decode().strip()
        if version != "v2.11.4" and not version.startswith("v2.11.4 "):
            raise RuntimeError("PENDING: actual adapter must be Caddy 2.11.4")
        modules = set(self.command(["list-modules"]).decode().splitlines())
        if ("dns.providers.acmedns" not in modules
                or not {"crowdsec", "http.handlers.crowdsec"}.intersection(modules)):
            raise RuntimeError("PENDING: custom acmedns and CrowdSec modules required")

    def adapt(self, text: str) -> dict:
        self.inputs.append(text)
        return engine.decode(self.command(
            ["adapt", "--config", "-", "--adapter", "caddyfile"], text.encode()))

    def effective(self):
        raise AssertionError("operator adapter harness must not query live API")

    def load(self, config):
        raise AssertionError("operator adapter harness must not load live configuration")


class ActualAdapterTests(unittest.TestCase):
    def test_production_compile_global_tls_public_private_and_dns_wildcard(self):
        scratch = Path.home() / ".tmpdir"
        scratch.mkdir(mode=0o700, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="caddy-actual-adapter-", dir=scratch))
        (root / "routes.d").mkdir()
        boundary = ActualBoundary(BINARY, root)
        boundary.check_binary()
        stack = SOURCE.parent.parent
        global_text = engine.snapshot(stack / "Caddyfile.tmpl").decode()
        global_text = global_text.replace("${ACME_EMAIL}", "operator@example.invalid")
        crowdsec = ("\tcrowdsec {\n"
                    "\t\tapi_url http://127.0.0.1:65535\n"
                    "\t\tapi_key {env.CROWDSEC_BOUNCER_KEY}\n"
                    "\t\tticker_interval 60s\n\t}\n\torder crowdsec first")
        global_text = global_text.replace("$CROWDSEC_SECTION", crowdsec)
        global_text = global_text.replace("/run/caddy-admin.sock", str(root / "admin.sock"))
        global_text = global_text.replace("/data/logs/access.log", str(root / "access.log"))
        (root / "Caddyfile").write_text(global_text)
        accounts = root / "acmedns.json"
        accounts.write_text("{}\n")
        wildcard = engine.snapshot(stack / "wildcard.caddy.tmpl").decode()
        wildcard = wildcard.replace("${ZONE_FQDN}", "example.invalid")
        wildcard = wildcard.replace("/etc/caddy/acmedns.json", str(accounts))
        (root / "routes.d/zone-wildcard.caddy").write_text(wildcard)
        (root / "routes.d/public.caddy").write_text(
            "public.example.invalid {\n respond public 200\n}\n")
        private = {"intent": "private", "policy": engine.policy({
            "version": 1, "hostname": "private.example.invalid",
            "allowed_sources": ["192.0.2.10/32", "2001:db8::10/128"],
            "upstream": {"transport": "edge_tcp", "host": "app", "port": 5173}})}
        registry = engine.Registry(root, boundary)
        empty, ownership = registry.compile({"version": 1, "entries": {}, "legacy": {}})
        self.assertEqual(ownership, {})
        self.assertFalse(empty.get("apps", {}).get("http", {}).get("servers"))
        state = registry.state()
        state["entries"]["private"] = private
        combined, ownership = registry.compile(state)
        self.assertEqual(set(ownership), {"private.example.invalid",
                                          "public.example.invalid", "*.example.invalid"})
        self.assertTrue(any(text.startswith("{\n order crowdsec first\n}\n")
                            for text in boundary.inputs))
        self.assertIn(global_text, boundary.inputs)
        registry.validate_recovery_config(state, combined)
        tls = combined["apps"]["tls"]["automation"]["policies"]
        defaults = [policy for policy in tls if not policy.get("subjects")]
        self.assertEqual(len(defaults), 1)
        default_issuer = defaults[0]["issuers"][0]
        self.assertEqual(default_issuer["challenges"]["http"], {"disabled": True})
        self.assertEqual(default_issuer["challenges"]["tls-alpn"], {"disabled": True})
        self.assertEqual(default_issuer["challenges"]["dns"]["provider"]["name"], "acmedns")
        self.assertTrue(any("*.example.invalid" in p.get("subjects", []) for p in tls))
        dns_issuers = [i for p in tls for i in p.get("issuers", [])
                       if i.get("challenges", {}).get("dns", {}).get("provider", {}).get("name") == "acmedns"]
        self.assertTrue(dns_issuers, "DNS provider policy must survive production merge")
        for issuer in dns_issuers:
            self.assertEqual(issuer.get("email"), "operator@example.invalid")
            self.assertIn("ca", issuer)
            for challenge in ("http", "tls-alpn"):
                self.assertIn(issuer["challenges"].get(challenge),
                              (None, {"disabled": True}))
        self.assertIn("admin", combined)
        self.assertIn("logging", combined)
        logs = combined["logging"]["logs"]
        self.assertEqual(logs["access"]["writer"]["filename"], str(root / "access.log"))
        self.assertEqual(logs["access"]["encoder"]["format"], "json")
        self.assertIn("http.log.access", logs["access"]["include"])
        self.assertEqual(logs["default"]["writer"]["output"], "stderr")
        self.assertIn("http.log.access", logs["default"]["exclude"])
        for server in combined["apps"]["http"]["servers"].values():
            self.assertEqual(server["logs"], {"default_logger_name": "access"})
        state["entries"]["private"]["intent"] = "deny"
        denied, _ = registry.compile(state)
        registry.validate_recovery_config(state, denied)
        for server in denied["apps"]["http"]["servers"].values():
            self.assertEqual(server["logs"], {"default_logger_name": "access"})
        for directive in ("log_skip", "log_name other"):
            with self.subTest(directive=directive):
                override = {"version": 1, "entries": {"override": {
                    "intent": "public", "snippet":
                    f"override.example.invalid {{\n {directive}\n respond 200\n}}\n"}},
                    "legacy": {}}
                with self.assertRaisesRegex(ValueError, "logging is centrally owned"):
                    registry.compile(override)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--caddy", type=Path)
    target.add_argument("--container", help="existing container; exec version/list-modules/adapt only")
    args, remaining = parser.parse_known_args()
    if args.caddy is not None and not args.caddy.is_absolute():
        parser.error("PENDING: --caddy must name an explicit absolute custom binary path")
    if args.container is not None and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", args.container):
        parser.error("--container must name an existing container")
    BINARY = args.caddy
    CONTAINER = args.container
    unittest.main(argv=[sys.argv[0], *remaining])
