"""Offline regressions using the installed Omnigent tool interpreter."""

import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

import yaml

STEP = Path(__file__).resolve().parents[1]


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, STEP / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


renderer = load_module("render_config")
preflight = load_module("caddy_preflight")
acme_dns = load_module("acme_dns")


class RegressionTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(os.environ.get("TMPDIR", str(Path.home() / ".tmpdir")))
        self.assertTrue(scratch.is_dir())
        self.root = Path(tempfile.mkdtemp(prefix="omnigent-regression-", dir=scratch))
        self.entry = {
            "kind": "gateway", "default": True,
            "openai": {"base_url": "https://example.invalid/v1",
                       "api_key_ref": "env:TEST_OMNIGENT_KEY"},
        }

    def test_registration_reads_large_reports_from_bounded_files(self):
        firewall = self.root / "firewall.json"
        routes = self.root / "routes.json"
        padding = "x" * 140000
        firewall.write_text(json.dumps({
            "status": "converged", "authoritative": True, "pending_journal": False,
            "desired": {"apps": {}}, "padding": padding,
        }))
        routes.write_text(json.dumps({
            "status": "effective", "pending_recovery": False, "pending_provision": False,
            "routes": [], "padding": padding,
        }))
        topology = {"version": 1, "default_bridge_gateway": "172.17.0.1",
                    "default_bridge_interface": "docker0", "caddy_network": "edge",
                    "caddy_address": "172.29.0.2", "caddy_interface": "br-edge",
                    "host_gateway": "172.17.0.1"}
        argv = ["caddy_preflight.py", "registration", "--hostname", "omni.example.invalid",
                "--bind", "172.17.0.1", "--port", "6767", "--route-app", "omnigent",
                "--firewall-app", "omnigent", "--topology", json.dumps(topology),
                "--firewall-report-file", str(firewall), "--route-report-file", str(routes)]
        with patch("sys.argv", argv):
            self.assertIsNone(preflight.main())

    def test_registration_migrates_only_identical_legacy_overlay_route(self):
        topo = {"gateway": "172.17.0.1", "interface": "docker0",
                "caddy_interface": "br-edge", "caddy_address": "172.24.0.2"}
        firewall = {"status": "converged", "authoritative": True, "pending_journal": False,
                    "desired": {"apps": {}}}
        route = {"app": "omnigent", "version": 1, "intent": "private",
                 "hostname": "omni.example.invalid", "allowed_sources": ["100.64.0.0/10"],
                 "upstream": {"transport": "host_tcp", "host": "172.17.0.1", "port": 6767}}
        for sources in ([], ["100.64.0.0/10"]):
            with self.subTest(sources=sources):
                route["allowed_sources"] = sources
                routes = {"status": "effective", "pending_recovery": False,
                          "pending_provision": False, "routes": [route]}
                self.assertIsNone(preflight.validate_registration(
                    firewall, routes, "omnigent", "omnigent", "omni.example.invalid",
                    "172.17.0.1", 6767, topo))
        route["allowed_sources"] = ["192.0.2.0/24"]
        routes["routes"] = [route]
        with self.assertRaisesRegex(preflight.PreflightError, "policy is drifted"):
            preflight.validate_registration(
                firewall, routes, "omnigent", "omnigent", "omni.example.invalid",
                "172.17.0.1", 6767, topo)

    def test_ufw_allowance_requires_exact_effective_caddy_path(self):
        topo = {"caddy_address": "172.24.0.2", "caddy_interface": "br-edge"}
        valid = (b"Status: active\n[ 1] 172.17.0.1 6767/tcp on br-edge    ALLOW IN    172.24.0.2"
                 b"                   # bootstrap Omnigent Caddy backend omnigent\n")
        self.assertEqual(preflight.ufw_allowance_status(
            b"Status: active\n", "172.17.0.1", 6767, topo), "absent")
        self.assertEqual(preflight.ufw_allowance_status(
            valid, "172.17.0.1", 6767, topo), "present")
        preflight.validate_ufw(valid, "172.17.0.1", 6767, topo)
        staged = valid.replace(b"6767", b"7777").replace(
            b"backend omnigent", b"backend omnigent-next")
        preflight.validate_ufw(valid + staged, "172.17.0.1", 7777, topo,
                               "omnigent-next")
        with self.assertRaisesRegex(preflight.PreflightError, "active"):
            preflight.ufw_allowance_status(b"Status: inactive\n", "172.17.0.1",
                                           6767, topo)
        for invalid in (valid + valid,
                        valid.replace(b"172.24.0.2", b"172.24.0.3"),
                        valid.replace(b"br-edge", b"docker0")):
            with self.subTest(invalid=invalid), self.assertRaises(preflight.PreflightError):
                preflight.validate_ufw(invalid, "172.17.0.1", 6767, topo)
        with self.assertRaisesRegex(preflight.PreflightError, "absent"):
            preflight.validate_ufw(b"Status: active\n", "172.17.0.1", 6767, topo)

    def test_missing_discovery_parents_are_absent(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            preflight.discovery(self.root / "missing" / "caddy" / "central.json")
        self.assertEqual(output.getvalue(), "absent\n")

    def test_discovery_rejects_linked_or_inaccessible_parent(self):
        link = self.root / "link"
        link.symlink_to(self.root / "missing", target_is_directory=True)
        with self.assertRaises(OSError):
            preflight.discovery(link / "central.json")
        with patch.object(preflight.os, "access", return_value=False):
            with self.assertRaises(preflight.PreflightError):
                preflight.discovery(self.root / "missing" / "central.json")

    def test_unchanged_files_repair_permissions_and_then_noop(self):
        for name in ("config.yaml", "env", "state"):
            with self.subTest(name=name):
                path = self.root / name
                path.write_text("synthetic-placeholder\n")
                path.chmod(0o644)
                changed = []
                renderer.write_if_changed(str(path), path.read_text(), 0o600, changed)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(changed, [name])
                changed = []
                renderer.write_if_changed(str(path), path.read_text(), 0o600, changed)
                self.assertEqual(changed, [])

    def test_write_rejects_unsafe_targets_and_parents(self):
        original = self.root / "original"
        original.write_text("preserve\n")
        link = self.root / "link"
        link.symlink_to(original)
        dangling = self.root / "dangling"
        dangling.symlink_to(self.root / "missing")
        directory = self.root / "directory"
        directory.mkdir()
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        parent = self.root / "parent"
        parent.symlink_to(directory, target_is_directory=True)
        for path in (link, dangling, directory, fifo, parent / "env"):
            with self.subTest(path=path), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    renderer.write_if_changed(str(path), "new\n", 0o600, [])
        self.assertEqual(original.read_text(), "preserve\n")
        self.assertFalse((directory / "env").exists())

    def test_inline_credentials_policy(self):
        for kind in ("key", "gateway", "local"):
            for value in ("ollama", "$TEST_KEY", "${TEST_KEY}", "literal-$TEST_KEY"):
                with self.subTest(kind=kind, value=value):
                    entry = copy.deepcopy(self.entry)
                    entry["kind"] = kind
                    entry["openai"].pop("api_key_ref")
                    entry["openai"]["api_key"] = value
                    if kind != "local" and "$" not in value:
                        with contextlib.redirect_stderr(io.StringIO()):
                            with self.assertRaises(SystemExit):
                                renderer.validate_providers({"managed": entry})
                    else:
                        needed = renderer.validate_providers({"managed": entry})
                        self.assertEqual(needed, {"TEST_KEY"} if "$" in value else set())

    def test_merged_default_conflict_leaves_all_files_unchanged(self):
        config = self.root / "config.yaml"
        config.write_text(yaml.safe_dump({
            "providers": {"user_owned": self.entry}, "unrelated": "preserve",
        }))
        env = self.root / "env"
        env.write_text("TEST_OMNIGENT_KEY=previous-placeholder\n")
        state = self.root / "state"
        state.write_text("previous\n")
        conf = self.root / "bootstrap.yaml"
        conf.write_text(yaml.safe_dump({"omnigent": {
            "providers": {"managed": self.entry},
        }}))
        before = {path: path.read_bytes() for path in (config, env, state)}
        argv = ["render_config.py", "--bootstrap-conf", str(conf),
                "--config", str(config), "--env-file", str(env),
                "--state", str(state), "--dotenv", str(self.root / ".env")]
        error = io.StringIO()
        with patch("sys.argv", argv), patch.dict(os.environ, {
            "TEST_OMNIGENT_KEY": "synthetic-placeholder",
        }), contextlib.redirect_stderr(error), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                renderer.main()
        self.assertIn("multiple providers", error.getvalue())
        self.assertEqual(before, {path: path.read_bytes() for path in before})

    def test_dns01_reports_public_cname_and_verifies_it(self):
        credentials = self.root / "acmedns.json"
        credentials.write_text(json.dumps({
            "fulldomain": "acme-account.example.invalid", "password": "never-print-this",
        }))
        output = io.StringIO()
        with patch.object(acme_dns, "doh_answers", return_value={"acme-account.example.invalid"}), \
                contextlib.redirect_stdout(output):
            acme_dns.report("omni.example.invalid", credentials)
        self.assertIn("_acme-challenge.omni.example.invalid CNAME acme-account.example.invalid",
                      output.getvalue())
        self.assertIn("public CNAME verified", output.getvalue())
        self.assertNotIn("never-print-this", output.getvalue())

    def test_dns01_missing_public_cname_warns_without_blocking_service(self):
        credentials = self.root / "acmedns.json"
        credentials.write_text('{"fulldomain":"acme-account.example.invalid"}')
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(acme_dns, "doh_answers", return_value=set()), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            acme_dns.report("omni.example.invalid", credentials)
        self.assertIn("public CNAME is ABSENT", errors.getvalue())
        self.assertIn("private service remains active", errors.getvalue())

    def test_dns01_lookup_failure_is_explicit_and_nonfatal(self):
        credentials = self.root / "acmedns.json"
        credentials.write_text('{"fulldomain":"acme-account.example.invalid"}')
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(acme_dns, "doh_answers", side_effect=OSError("offline")), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            acme_dns.report("omni.example.invalid", credentials)
        self.assertIn("could not be verified", errors.getvalue())
        self.assertIn("certificate acquisition is not confirmed", errors.getvalue())

    def test_native_validation_preserves_unmanaged_schema(self):
        # Subscription is valid upstream but deliberately not provisioned here.
        merged = {"providers": {"managed": self.entry,
                                "user_owned": {"kind": "subscription", "cli": "codex"}},
                  "unrelated": {"keep": True}}
        original = copy.deepcopy(merged)
        with patch.dict(os.environ, {"OMNIGENT_CONFIG_HOME": "previous-home"}):
            renderer.validate_with_omnigent(str(self.root), merged)
            self.assertEqual(os.environ["OMNIGENT_CONFIG_HOME"], "previous-home")
        self.assertEqual(merged, original)


if __name__ == "__main__":
    unittest.main()
