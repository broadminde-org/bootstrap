"""Offline split-owner native tests, with real supported installer control flow."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

STEP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STEP))

import provision_codex as codex
import provision_optional as optional
from omnigent.onboarding import harness_install as api


class SharedNativeTests(unittest.TestCase):
    def setUp(self):
        previous_umask = os.umask(0o077)
        self.addCleanup(os.umask, previous_umask)
        self.base = Path(tempfile.mkdtemp(
            prefix="shared-native-", dir=Path.home() / ".tmpdir"))
        self.home = self.base / "service"
        self.store = self.base / "runtimes"
        self.node = self.store / "node/v22.1.0/bin"
        self.prefix = self.home / "cli/node-v22.1.0"
        self.cli = self.prefix / "bin"
        self.tool = self.home / "tools/python-3.13.1/bin"
        for path in (self.node, self.cli, self.tool):
            path.mkdir(parents=True)
        self.executable(self.node / "node")
        npm = self.node.parent / "lib/node_modules/npm/bin/npm-cli.js"
        self.executable(npm)
        (self.node / "npm").symlink_to("../lib/node_modules/npm/bin/npm-cli.js")
        self.path = os.pathsep.join(map(str, (self.cli, self.tool, self.node)))
        self.bad_owner = None
        self.bad_mode = None
        real_lstat = Path.lstat

        def metadata(path):
            result = real_lstat(path)
            values = list(result)
            if path.is_relative_to(self.store) or path in self.store.parents:
                values[4] = 0
            if path in self.base.parents:
                values[0] &= ~0o022
            if path == self.bad_owner:
                values[4] = os.getuid() + 1
            if path == self.bad_mode:
                values[0] |= 0o020
            return os.stat_result(values)

        for mock in (
            patch.object(Path, "home", return_value=self.home),
            patch.object(Path, "lstat", metadata),
            patch.object(codex, "RUNTIME_STORE", self.store),
            patch.dict(os.environ, {"PATH": self.path,
                                    "npm_config_prefix": str(self.prefix)}, clear=True),
            patch.object(api, "run_isolated", side_effect=self.probe),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        self.probes = []

    def executable(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic executable\n")
        path.chmod(0o755)

    def probe(self, command, **kwargs):
        self.probes.append(command)
        key = "openai" if Path(command[0]).name == "codex" else "pi"
        version = api.harness_install_spec(key).min_version or "1.0.0"
        return SimpleNamespace(returncode=0, stdout=version, stderr="")

    def npm_run(self, command, **kwargs):
        self.assertEqual(command, [str(self.node / "npm"), "prefix", "--global"])
        return SimpleNamespace(stdout=str(self.prefix))

    def install_process(self, command, **kwargs):
        self.assertEqual(command[:3], ["npm", "install", "-g"])
        self.assertEqual(os.environ["npm_config_prefix"], str(self.prefix))
        self.assertEqual(os.environ["PATH"], self.path)
        package_name = command[3].split("@", 2)
        if command[3].startswith("@openai/codex"):
            relative, name = "@openai/codex", "codex"
        else:
            self.assertEqual(package_name[1], "earendil-works/pi-coding-agent")
            relative, name = "@earendil-works/pi-coding-agent", "pi"
        binary = self.prefix / "lib/node_modules" / relative / f"{name}.js"
        self.executable(binary)
        (self.cli / name).symlink_to(binary)
        return SimpleNamespace(stderr=io.StringIO(""), wait=lambda **kw: 0)

    def test_real_supported_plain_npm_api_and_fresh_probes(self):
        with patch.object(codex.subprocess, "run", side_effect=self.npm_run), \
                patch.object(api.subprocess, "Popen", side_effect=self.install_process) as npm:
            self.assertTrue(codex.provision(self.node, self.prefix))
            self.assertEqual(os.environ["PATH"], self.path)
            self.assertGreaterEqual(len(self.probes), 2)
            self.assertFalse(codex.provision(self.node, self.prefix))
            npm.assert_called_once()
            self.assertTrue(optional.provision("pi", self.node, self.prefix))
            self.assertEqual(os.environ["PATH"], self.path)
            self.assertFalse(optional.provision("pi", self.node, self.prefix))

    def test_root_runtime_owner_and_write_bits_include_ancestors(self):
        paths = (self.store.parent, self.store, self.node.parent, self.node,
                 self.node / "node", self.node.parent / "lib/node_modules/npm")
        for path in paths:
            for attribute in ("bad_owner", "bad_mode"):
                with self.subTest(path=path, attribute=attribute):
                    setattr(self, attribute, path)
                    with patch.object(codex.subprocess, "run") as npm, \
                            self.assertRaisesRegex(RuntimeError, "immutable"):
                        codex.validate_native_paths(self.node, self.prefix)
                    npm.assert_not_called()
                    setattr(self, attribute, None)

    def test_prefix_mismatch_and_shadow_refuse_before_installer(self):
        with patch.object(codex.subprocess, "run", return_value=SimpleNamespace(
                stdout=str(self.node.parent))), self.assertRaisesRegex(
                    RuntimeError, "npm prefix"):
            codex.validate_native_paths(self.node, self.prefix)
        with patch.dict(os.environ, {"npm_config_prefix": str(self.node.parent)}), \
                self.assertRaisesRegex(RuntimeError, "npm prefix"):
            codex.validate_native_paths(self.node, self.prefix)
        with patch.dict(os.environ, {"PATH": os.pathsep.join(map(str, (
                self.node, self.tool, self.cli)))}), self.assertRaisesRegex(
                    RuntimeError, "selected runtime PATH"):
            codex.validate_native_paths(self.node, self.prefix)
        self.executable(self.tool / "npm")
        with self.assertRaisesRegex(RuntimeError, "shadowed"):
            codex.validate_native_paths(self.node, self.prefix)

    def test_private_prefix_ownership_links_and_escape(self):
        for path in (self.home, self.prefix.parent, self.prefix, self.cli):
            with self.subTest(path=path):
                self.bad_owner = path
                with self.assertRaisesRegex(RuntimeError, "foreign package"):
                    codex.validate_native_paths(self.node, self.prefix)
                self.bad_owner = None
        with self.assertRaisesRegex(RuntimeError, "private CLI prefix"):
            codex.validate_native_paths(self.node, self.home / "cli/../escape")
        outside = self.home / "outside"
        outside.mkdir()
        (self.prefix / "lib").symlink_to(outside, target_is_directory=True)
        with patch.object(codex.subprocess, "run", side_effect=self.npm_run), \
                patch.object(api, "try_install_harness_cli") as install, \
                self.assertRaisesRegex(RuntimeError, "foreign package"):
            codex.provision(self.node, self.prefix)
        install.assert_not_called()

    def test_npm_link_escape_and_owner_refused(self):
        linked = self.node.parent / "lib/node_modules/npm/bin/npm-cli.js"
        self.executable(self.home / "foreign-npm")
        with patch.object(Path, "readlink", autospec=True, side_effect=lambda path:
                          self.home / "foreign-npm" if path == self.node / "npm"
                          else linked), self.assertRaisesRegex(RuntimeError, "escape"):
            codex.validate_native_paths(self.node, self.prefix)
        self.bad_owner = self.node / "npm"
        with self.assertRaisesRegex(RuntimeError, "npm link"):
            codex.validate_native_paths(self.node, self.prefix)

    def test_node_link_and_private_cli_bin_link_refused(self):
        alternate = self.store / "node/v24.1.0/bin"
        alternate.mkdir(parents=True)
        (alternate / "node").symlink_to(self.node / "node")
        with self.assertRaisesRegex(RuntimeError, "immutable Node executable"):
            codex.validate_native_paths(alternate, self.prefix)
        other_home = self.base / "linked-service"
        other_prefix = other_home / "cli/node-v22.1.0"
        other_prefix.mkdir(parents=True)
        (other_prefix / "bin").symlink_to(self.cli, target_is_directory=True)
        with patch.object(Path, "home", return_value=other_home), \
                self.assertRaisesRegex(RuntimeError, "foreign package"):
            codex.validate_native_paths(self.node, other_prefix)

    def test_selected_cli_package_link_escape_refused(self):
        package = self.prefix / "lib/node_modules/@openai/codex"
        package.mkdir(parents=True)
        foreign = self.home / "foreign-codex"
        self.executable(foreign)
        (self.cli / "codex").symlink_to(foreign)
        with patch.object(codex.subprocess, "run", side_effect=self.npm_run), \
                patch.object(api, "try_install_harness_cli") as install, \
                self.assertRaisesRegex(RuntimeError, "foreign codex target"):
            codex.provision(self.node, self.prefix)
        install.assert_not_called()

    def test_claude_private_sdk_anchor_slot_and_lower_priority(self):
        from omnigent.inner import claude_sdk_executor as executor

        root = self.home / "tools/python-3.13.1/omnigent"
        bundled = root / "sdk/claude"
        self.executable(bundled)
        lower = self.home / "unrelated/bin/claude"
        self.executable(lower)
        link = self.cli / "claude"
        with patch.object(codex.subprocess, "run", side_effect=self.npm_run), \
                patch.object(optional.sys, "prefix", str(root)), \
                patch.object(executor, "_find_bundled_claude", return_value=str(bundled)), \
                patch.object(api, "harness_cli_binary", side_effect=lambda key:
                             str(link) if link.exists() else None), \
                patch.object(api, "harness_cli_installed", return_value=True), \
                patch.object(api, "_harness_cli_version_satisfies", return_value=True), \
                patch.object(api, "try_install_harness_cli") as install, \
                patch.dict(os.environ, {"PATH": self.path + os.pathsep + str(lower.parent)}):
            self.assertTrue(optional.provision("claude-native", self.node, self.prefix))
            self.assertFalse(optional.provision("claude-native", self.node, self.prefix))
            self.assertEqual(link.readlink(), bundled)
            self.assertEqual(lower.read_text(), "synthetic executable\n")
            self.bad_owner = bundled.parent
            with self.assertRaisesRegex(RuntimeError, "foreign SDK"):
                optional.provision("claude-native", self.node, self.prefix)
            self.bad_owner = None
            with patch.object(api, "harness_cli_binary", return_value=str(lower)), \
                    self.assertRaisesRegex(RuntimeError, "foreign Claude"):
                optional.provision("claude-native", self.node, self.prefix)
            install.assert_not_called()

    @contextlib.contextmanager
    def claude_runtime(self, version):
        from omnigent.inner import claude_sdk_executor as executor

        tool = self.home / "tools" / f"python-{version}"
        root = tool / "omnigent"
        bundled = (root / "lib" / f"python{'.'.join(version.split('.')[:2])}"
                   / "site-packages/claude_agent_sdk/_bundled/claude")
        self.executable(bundled)
        (tool / "bin").mkdir(exist_ok=True)
        path = os.pathsep.join(map(str, (self.cli, tool / "bin", self.node)))
        link = self.cli / "claude"
        with patch.object(codex.subprocess, "run", side_effect=self.npm_run), \
                patch.object(optional.sys, "prefix", str(root)), \
                patch.object(executor, "_find_bundled_claude", return_value=str(bundled)), \
                patch.object(api, "harness_cli_binary", side_effect=lambda key:
                             str(link) if link.exists() else None), \
                patch.object(api, "harness_cli_installed", return_value=True), \
                patch.object(api, "_harness_cli_version_satisfies", return_value=True) as probe, \
                patch.object(api, "try_install_harness_cli") as install, \
                patch.dict(os.environ, {"PATH": path}):
            yield bundled, probe
            install.assert_not_called()

    def test_claude_python_only_switch_retains_old_trees_and_converges(self):
        receipt = self.prefix / ".claude-exposure.json"
        link = self.cli / "claude"
        with self.claude_runtime("3.13.1") as (old, _):
            self.assertTrue(optional.provision("claude-native", self.node, self.prefix))
            before = (receipt.read_bytes(), receipt.stat().st_mtime_ns,
                      link.lstat().st_mtime_ns)
            self.assertFalse(optional.provision("claude-native", self.node, self.prefix))
            self.assertEqual(before, (receipt.read_bytes(), receipt.stat().st_mtime_ns,
                                      link.lstat().st_mtime_ns))
        with self.claude_runtime("3.14.2") as (new, probe):
            self.assertTrue(optional.provision("claude-native", self.node, self.prefix))
            probe.assert_called_with(api.harness_install_spec("anthropic"), str(new))
            self.assertEqual(link.readlink(), new)
            self.assertEqual(json.loads(receipt.read_text()), {
                "schema": 1, "target": str(new), "pending": None})
            self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
            self.assertEqual(old.read_text(), "synthetic executable\n")
            self.assertTrue(old.parents[5].is_dir())
            self.assertTrue(self.node.is_dir())
            self.assertFalse(optional.provision("claude-native", self.node, self.prefix))

    def test_claude_adopts_only_current_matching_link_without_receipt(self):
        link = self.cli / "claude"
        with self.claude_runtime("3.13.1") as (old, _):
            link.symlink_to(old)
        with self.claude_runtime("3.14.2"), self.assertRaisesRegex(
                RuntimeError, "missing Claude exposure receipt"):
            optional.provision("claude-native", self.node, self.prefix)
        self.assertEqual(link.readlink(), old)
        with self.claude_runtime("3.13.1"):
            self.assertTrue(optional.provision("claude-native", self.node, self.prefix))
            self.assertFalse(optional.provision("claude-native", self.node, self.prefix))

    def test_claude_switch_validates_new_compatibility_before_receipt_mutation(self):
        receipt = self.prefix / ".claude-exposure.json"
        link = self.cli / "claude"
        with self.claude_runtime("3.13.1"):
            optional.provision("claude-native", self.node, self.prefix)
        before = (receipt.read_bytes(), link.readlink())
        with self.claude_runtime("3.14.2") as (_, probe):
            probe.return_value = False
            with self.assertRaisesRegex(RuntimeError, "incompatible SDK"):
                optional.provision("claude-native", self.node, self.prefix)
        self.assertEqual(before, (receipt.read_bytes(), link.readlink()))

    def test_claude_stale_foreign_and_unsafe_receipts_refuse(self):
        receipt = self.prefix / ".claude-exposure.json"
        link = self.cli / "claude"
        with self.claude_runtime("3.13.1") as (old, _):
            optional.provision("claude-native", self.node, self.prefix)
        original = receipt.read_bytes()
        with self.claude_runtime("3.14.2") as (new, _):
            for kind in ("stale", "foreign-target", "foreign-owner", "writable",
                         "foreign-link", "pending-other"):
                with self.subTest(kind=kind):
                    foreign = self.home / "unrelated-sdk/claude"
                    self.executable(foreign)
                    data = {"schema": 1, "target": str(old), "pending": None}
                    if kind == "stale":
                        data["target"] = str(new)
                    elif kind == "foreign-target":
                        data["target"] = str(foreign)
                    elif kind == "foreign-owner":
                        self.bad_owner = receipt
                    elif kind == "writable":
                        receipt.chmod(0o644)
                    elif kind == "pending-other":
                        data["pending"] = str(foreign)
                    if kind in ("foreign-link", "foreign-target"):
                        link.unlink()
                        link.symlink_to(foreign)
                    receipt.write_text(json.dumps(data))
                    before = (receipt.read_bytes(), link.readlink())
                    with self.assertRaisesRegex(RuntimeError, "receipt|foreign"):
                        optional.provision("claude-native", self.node, self.prefix)
                    self.assertEqual(before, (receipt.read_bytes(), link.readlink()))
                    self.bad_owner = None
                    receipt.chmod(0o600)
                    receipt.write_bytes(original)
                    link.unlink()
                    link.symlink_to(old)

    def test_claude_switch_rejects_foreign_old_sdk_tree(self):
        link = self.cli / "claude"
        with self.claude_runtime("3.13.1") as (old, _):
            optional.provision("claude-native", self.node, self.prefix)
        with self.claude_runtime("3.14.2"):
            for attribute in ("bad_owner", "bad_mode"):
                with self.subTest(attribute=attribute):
                    setattr(self, attribute, old.parent)
                    with self.assertRaisesRegex(RuntimeError, "foreign previous"):
                        optional.provision("claude-native", self.node, self.prefix)
                    self.assertEqual(link.readlink(), old)
                    setattr(self, attribute, None)

    def test_claude_interrupted_switch_converges_at_every_publication(self):
        receipt = self.prefix / ".claude-exposure.json"
        link = self.cli / "claude"
        with self.claude_runtime("3.13.1") as (old, _):
            optional.provision("claude-native", self.node, self.prefix)
        original = receipt.read_bytes()
        replace = os.replace
        with self.claude_runtime("3.14.2") as (new, _):
            for boundary in ("before-pending", "before-link", "before-settled",
                             "after-settled"):
                with self.subTest(boundary=boundary):
                    writes = 0

                    def interrupted(source, destination, boundary=boundary):
                        nonlocal writes
                        if destination == receipt:
                            writes += 1
                        if ((boundary == "before-pending" and writes == 1)
                                or (boundary == "before-link" and destination == link)
                                or (boundary == "before-settled" and writes == 2)):
                            raise OSError("synthetic interruption")
                        replace(source, destination)
                        if boundary == "after-settled" and writes == 2:
                            raise OSError("synthetic interruption")

                    with patch.object(optional.os, "replace", side_effect=interrupted), \
                            self.assertRaisesRegex(OSError, "synthetic interruption"):
                        optional.provision("claude-native", self.node, self.prefix)
                    self.assertEqual(optional.provision("claude-native", self.node,
                                                        self.prefix),
                                     boundary != "after-settled")
                    self.assertEqual(link.readlink(), new)
                    self.assertEqual(json.loads(receipt.read_text())["pending"], None)
                    self.assertFalse(optional.provision("claude-native", self.node,
                                                        self.prefix))
                    receipt.write_bytes(original)
                    link.unlink()
                    link.symlink_to(old)

    def test_claude_interrupted_initial_link_converges(self):
        link = self.cli / "claude"
        replace = os.replace
        with self.claude_runtime("3.13.1") as (target, _):
            def interrupted(source, destination):
                if destination == link:
                    raise OSError("synthetic interruption")
                replace(source, destination)

            with patch.object(optional.os, "replace", side_effect=interrupted), \
                    self.assertRaises(OSError):
                optional.provision("claude-native", self.node, self.prefix)
            self.assertFalse(link.is_symlink())
            self.assertTrue(optional.provision("claude-native", self.node, self.prefix))
            self.assertEqual(link.readlink(), target)

    def test_claude_receipt_links_refuse_without_changing_slot(self):
        receipt = self.prefix / ".claude-exposure.json"
        saved = self.prefix / "saved-receipt"
        link = self.cli / "claude"
        with self.claude_runtime("3.13.1") as (old, _):
            optional.provision("claude-native", self.node, self.prefix)
        os.replace(receipt, saved)
        with self.claude_runtime("3.14.2"):
            for kind in ("symlink", "hardlink"):
                with self.subTest(kind=kind):
                    if kind == "symlink":
                        receipt.symlink_to(saved)
                    else:
                        os.link(saved, receipt)
                    with self.assertRaisesRegex(RuntimeError, "unsafe Claude exposure"):
                        optional.provision("claude-native", self.node, self.prefix)
                    self.assertEqual(link.readlink(), old)
                    receipt.unlink()

    def test_codex_and_pi_reject_lower_priority_foreign_alternatives(self):
        lower = self.home / "unrelated/bin"
        for name, provision in (("codex", codex.provision),
                                ("pi", lambda n, p: optional.provision("pi", n, p))):
            self.executable(lower / name)
            with patch.dict(os.environ, {"PATH": self.path + os.pathsep + str(lower)}), \
                    patch.object(codex.subprocess, "run", side_effect=self.npm_run), \
                    patch.object(api, "try_install_harness_cli") as install, \
                    self.assertRaisesRegex(RuntimeError, "foreign"):
                provision(self.node, self.prefix)
            install.assert_not_called()

    def test_failed_pi_never_falls_back_to_claude(self):
        with patch.object(codex.subprocess, "run", side_effect=self.npm_run), \
                patch.object(api, "harness_cli_binary", return_value=None), \
                patch.object(api, "harness_cli_installed", return_value=False), \
                patch.object(api, "try_install_harness_cli", return_value=SimpleNamespace(
                    installed=False)) as install, self.assertRaisesRegex(
                        RuntimeError, "installation"):
            optional.provision("pi", self.node, self.prefix)
        install.assert_called_once_with("pi")


if __name__ == "__main__":
    unittest.main()
