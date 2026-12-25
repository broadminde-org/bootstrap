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
