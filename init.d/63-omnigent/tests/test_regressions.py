"""Offline regressions using the installed Omnigent tool interpreter."""

import contextlib
import copy
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import yaml

STEP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STEP))


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, STEP / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


renderer = load_module("render_config")
EXPECTED_SANDBOX_POLICY = {
    "type": "function",
    "function": {
        "path": "omnigent.policies.builtins.safety.enforce_sandbox",
        "arguments": {"sandbox_type": "linux_bwrap", "allow_network": True,
                      "write_paths": ["."], "read_paths": [], "env_passthrough": []},
    },
}
preflight = load_module("caddy_preflight")
acme_dns = load_module("acme_dns")
enrollment = load_module("enroll_host")
codex = load_module("provision_codex")
optional_runtime = load_module("provision_optional")


class RegressionTests(unittest.TestCase):
    def test_server_sandbox_without_providers_preserves_extras_and_converges(self):
        config = self.root / "config.yaml"
        extra = {"type": "function", "function":
                 "omnigent.policies.builtins.safety.ask_on_os_tools"}
        config.write_text(yaml.safe_dump({
            "policies": {renderer.SANDBOX_POLICY_NAME: extra, "user_guard": extra},
            "unrelated": "preserve", "providers": {"user": self.entry},
        }))
        self.render_bindings({})
        rendered = yaml.safe_load(config.read_text())
        self.assertEqual(rendered["unrelated"], "preserve")
        self.assertEqual(rendered["providers"], {"user": self.entry})
        self.assertEqual(rendered["policies"]["user_guard"], extra)
        self.assertEqual(list(rendered["policies"]),
                         ["user_guard", renderer.SANDBOX_POLICY_NAME])
        self.assertEqual(rendered["policies"][renderer.SANDBOX_POLICY_NAME],
                          EXPECTED_SANDBOX_POLICY)
        before = (config.read_bytes(), config.stat().st_mtime_ns)
        self.assertIn("RESULT: unchanged", self.render_bindings({}))
        self.assertEqual(before, (config.read_bytes(), config.stat().st_mtime_ns))

    def test_sandbox_policy_transform_and_server_parser(self):
        from omnigent.policies.builtins.safety import enforce_sandbox
        from omnigent.spec import parse_default_policies

        baseline = renderer.load_server_policy()
        self.assertEqual(baseline, EXPECTED_SANDBOX_POLICY)
        parsed = parse_default_policies({renderer.SANDBOX_POLICY_NAME: baseline})
        self.assertEqual(len(parsed), 1)
        policy = enforce_sandbox(**baseline["function"]["arguments"])
        sandbox = {"type": "none", "allow_network": False,
                   "write_paths": ["/foreign"], "read_paths": ["/home/foreign"],
                   "env_passthrough": ["SECRET"], "write_files": ["extra"],
                   "egress_rules": [{"host": "example.invalid"}]}
        event = {"type": "tool_call", "data": {"name": "sys_agent_start",
                 "arguments": {"sandbox": sandbox, "harness": "claude-native"}}}
        forced = policy(event)["data"]["arguments"]["sandbox"]
        self.assertEqual(forced, {**sandbox, "type": "linux_bwrap",
                         "allow_network": True, "write_paths": ["."],
                         "read_paths": [], "env_passthrough": []})
        self.assertEqual(sandbox["type"], "none")
        self.assertEqual(policy({"type": "request"}), {"result": "ALLOW"})
        event["data"]["arguments"].pop("sandbox")
        self.assertEqual(policy(event)["data"]["arguments"]["sandbox"], {
            "type": "linux_bwrap", "allow_network": True, "write_paths": ["."],
            "read_paths": [], "env_passthrough": []})

    def test_invalid_existing_server_policies_write_nothing(self):
        config = self.root / "config.yaml"
        for policies in ([], {"broken": {"type": "not-a-policy"}}):
            config.write_text(yaml.safe_dump({"policies": policies}))
            before = config.read_bytes()
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.render_bindings({})
            self.assertEqual(config.read_bytes(), before)

    def test_invalid_server_fragment_preserves_all_outputs(self):
        sibling = self.root / "renderer"
        sibling.mkdir()
        fragment = sibling / "server-config.yaml"
        outputs = [self.root / name for name in
                   ("config.yaml", "env", "state", "state.inference")]
        self.render_bindings({})
        for path in outputs:
            if not path.exists():
                path.write_text("existing\n")
        before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in outputs]
        invalid = [None, "[", "", "policies: {}", "extra: true",
                   "policies:\n  admin__bootstrap_sandbox: {}"]
        for key, value in (("read_paths", None), ("env_passthrough", None),
                           ("allow_network", "true"), ("write_paths", "."),
                           ("unknown", True)):
            policy = copy.deepcopy(EXPECTED_SANDBOX_POLICY)
            arguments = policy["function"]["arguments"]
            if value is None:
                arguments.pop(key)
            else:
                arguments[key] = value
            invalid.append(yaml.safe_dump({"policies": {
                renderer.SANDBOX_POLICY_NAME: policy}}))
        for text in invalid:
            with self.subTest(fragment=text):
                if text is not None:
                    fragment.write_text(text)
                with patch.object(renderer, "__file__", str(sibling / "render_config.py")), \
                        contextlib.redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit):
                    self.render_bindings({})
                self.assertEqual(before, [(p.read_bytes(), p.stat().st_mtime_ns)
                                          for p in outputs])

    def test_missing_server_fragment_creates_no_outputs(self):
        with patch.object(renderer, "__file__", str(self.root / "render_config.py")), \
                contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit):
            self.render_bindings({})
        for name in ("config.yaml", "env", "state", "state.inference"):
            self.assertFalse((self.root / name).exists())

    def render_bindings(self, section):
        conf = self.root / "bootstrap.yaml"
        conf.write_text(yaml.safe_dump({"omnigent": section}))
        argv = ["render_config.py", "--bootstrap-conf", str(conf),
                "--config", str(self.root / "config.yaml"),
                "--env-file", str(self.root / "env"),
                "--state", str(self.root / "state"),
                "--dotenv", str(self.root / "absent.env")]
        with patch("sys.argv", argv), patch.dict(os.environ, {
                "TEST_OMNIGENT_KEY": "synthetic-key"}, clear=True), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            renderer.main()
        return output.getvalue()

    def test_binding_render_converges_removes_owned_and_preserves_unmanaged(self):
        config = self.root / "config.yaml"
        unmanaged = {"provider": "managed", "default_model": "user-model"}
        config.write_text(yaml.safe_dump({"inference": {"harnesses": {
            "codex-native": unmanaged}}, "unrelated": "preserve"}))
        binding = {"provider": "managed", "default_model": "kimi-model",
                   "model_allowlist": ["kimi-model", "other-model"]}
        section = {"providers": {"managed": self.entry},
                   "inference": {"harnesses": {"pi-native": binding}}}
        self.render_bindings(section)
        rendered = yaml.safe_load(config.read_text())
        self.assertEqual(rendered["inference"]["harnesses"], {
            "pi-native": binding, "codex-native": unmanaged})
        paths = [self.root / name for name in
                 ("config.yaml", "env", "state", "state.inference")]
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
        self.assertIn("RESULT: unchanged", self.render_bindings(section))
        self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths})
        section.pop("inference")
        self.render_bindings(section)
        self.assertEqual(yaml.safe_load(config.read_text())["inference"]["harnesses"],
                         {"codex-native": unmanaged})
        self.assertFalse((self.root / "state.inference").exists())

    def test_binding_only_and_remove_all_owned(self):
        config = self.root / "config.yaml"
        config.write_text(yaml.safe_dump({"providers": {"user": self.entry}}))
        self.render_bindings({"inference": {"harnesses": {
            "pi-native": {"provider": "user", "model_allowlist": []}}}})
        self.assertIn("inference", yaml.safe_load(config.read_text()))
        self.render_bindings({})
        self.assertNotIn("inference", yaml.safe_load(config.read_text()))
        self.assertIn("user", yaml.safe_load(config.read_text())["providers"])

    def test_invalid_native_bindings_and_optional_skip_write_nothing(self):
        good = {"provider": "managed", "default_model": "model",
                "model_allowlist": ["model"]}
        section = {"providers": {"managed": self.entry},
                   "inference": {"harnesses": {"pi-native": good}}}
        self.render_bindings(section)
        paths = [self.root / n for n in ("config.yaml", "env", "state", "state.inference")]
        before = {p: p.read_bytes() for p in paths}
        cases = [
            {"harnesses": {"pi-native": {**good, "provider": "absent"}}},
            {"harnesses": {"pi-native": {**good, "default_model": "outside"}}},
            {"harnesses": {"pi-native": {**good, "model_allowlist": "model"}}},
            {"harnesses": {"pi-native": {**good, "unknown": True}}},
            {"harnesses": {"unsupported": good}},
            {"harnesses": {"pi-native": good, "native-pi": good}},
            {"harnesses": []}, {"unknown": {}},
        ]
        for inference in cases:
            with self.subTest(inference=inference), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.render_bindings({**section, "inference": inference})
            self.assertEqual(before, {p: p.read_bytes() for p in paths})
        optional = copy.deepcopy(self.entry)
        optional["optional"] = True
        optional["openai"]["api_key_ref"] = "env:MISSING_SYNTHETIC_KEY"
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.render_bindings({**section, "providers": {"managed": optional}})
        self.assertEqual(before, {p: p.read_bytes() for p in paths})

    def test_optional_readiness_and_invalid_settings(self):
        entry = copy.deepcopy(self.entry)
        entry["optional"] = True
        entry["openai"]["base_url"] = "$TEST_ENDPOINT"
        for missing in ("TEST_ENDPOINT", "TEST_OMNIGENT_KEY"):
            for value in (None, "", "   "):
                values = {"TEST_ENDPOINT": "https://example.invalid/v1",
                          "TEST_OMNIGENT_KEY": "synthetic-key"}
                values.pop(missing)
                if value is not None:
                    values[missing] = value
                with self.subTest(missing=missing, value=value), \
                        patch.dict(os.environ, values, clear=True), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(renderer.ready_providers({"Azure_Kimi": entry}, {}),
                                     ({}, {}))
        values = {"TEST_ENDPOINT": "https://example.invalid/v1",
                  "TEST_OMNIGENT_KEY": "synthetic-key"}
        with patch.dict(os.environ, values, clear=True):
            ready, resolved = renderer.ready_providers({"Azure_Kimi": entry}, {})
            self.assertNotIn("optional", ready["Azure_Kimi"])
            self.assertEqual(set(resolved), set(values))
            for invalid in ("not-a-url", "$NESTED", "https://host.invalid:bad"):
                with patch.dict(os.environ, {"TEST_ENDPOINT": invalid}), \
                        contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    renderer.ready_providers({"Azure_Kimi": entry}, {})
        entry["openai"]["wire_api"] = "invalid"
        with patch.dict(os.environ, {}, clear=True), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            renderer.ready_providers({"Azure_Kimi": entry}, {})
        entry["openai"]["wire_api"] = "chat"
        with patch.dict(os.environ, {"TEST_ENDPOINT": "not-a-url"}, clear=True), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            renderer.ready_providers({"Azure_Kimi": entry}, {})
        entry.pop("optional")
        with patch.dict(os.environ, {}, clear=True), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            renderer.ready_providers({"Azure_AI": entry}, {})

    def test_optional_skip_removes_previous_provider_and_env(self):
        entry = copy.deepcopy(self.entry)
        entry["optional"] = True
        config, env, state, conf = (self.root / n for n in
                                    ("config.yaml", "env", "state", "bootstrap.yaml"))
        conf.write_text(yaml.safe_dump({"omnigent": {"providers": {"Azure_Kimi": entry}}}))
        config.write_text(yaml.safe_dump({"providers": {"Azure_Kimi": self.entry},
                                         "unrelated": "preserve"}))
        env.write_text("TEST_OMNIGENT_KEY=synthetic-old\n")
        state.write_text("Azure_Kimi\n")
        argv = ["render_config.py", "--bootstrap-conf", str(conf), "--config", str(config),
                "--env-file", str(env), "--state", str(state), "--dotenv", str(self.root / ".env")]
        with patch("sys.argv", argv), patch.dict(os.environ, {}, clear=True), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            renderer.main()
        self.assertNotIn("Azure_Kimi", config.read_text())
        self.assertIn("preserve", config.read_text())
        self.assertFalse(env.exists())
        self.assertIn("HARNESS_READY:\n", output.getvalue())

    def test_native_claude_exposes_owned_bundle_without_install(self):
        from omnigent.inner import claude_sdk_executor as executor
        from omnigent.onboarding import harness_install as api

        root = self.root / "tool"
        target = root / "sdk/_bundled/claude"
        target.parent.mkdir(parents=True)
        target.write_text("synthetic CLI")
        target.chmod(0o700)
        node = self.root / "cli/node-v22.1.0/bin"
        node.mkdir(parents=True)
        link = node / "claude"
        lower = self.root / ".local/bin/claude"
        lower.parent.mkdir(parents=True)
        lower.write_text("retained unrelated CLI")
        lower.chmod(0o700)
        with patch.object(Path, "home", return_value=self.root), \
                patch.object(optional_runtime, "validate_native_paths", return_value=node), \
                patch.dict(os.environ, {"PATH": str(node)}), \
                patch.object(optional_runtime.sys, "prefix", str(root)), \
                patch.object(executor, "_find_bundled_claude", return_value=str(target)) as bundle, \
                patch.object(executor, "_find_system_claude", return_value=None) as system, \
                patch.object(api, "harness_cli_binary", side_effect=lambda key: str(link) if link.exists() else None), \
                patch.object(api, "harness_cli_installed", return_value=True) as native, \
                patch.object(api, "_harness_cli_version_satisfies", return_value=True) as version, \
                patch.object(api, "try_install_harness_cli") as install:
            self.assertTrue(optional_runtime.provision("claude-native", node, node.parent))
            self.assertEqual(link.readlink(), target)
            self.assertFalse(optional_runtime.provision("claude-native", node, node.parent))
            with patch.dict(os.environ, {"PATH": os.pathsep.join((str(node), str(lower.parent)))}):
                self.assertFalse(optional_runtime.provision("claude-native", node, node.parent))
                self.assertEqual(lower.read_text(), "retained unrelated CLI")
                self.assertEqual(lower.stat().st_mode & 0o777, 0o700)
            with patch.object(api, "harness_cli_binary", return_value=str(lower)), \
                    self.assertRaisesRegex(RuntimeError, "foreign"):
                optional_runtime.provision("claude-native", node, node.parent)
            with patch.object(optional_runtime.shutil, "which", return_value=str(lower)), \
                    self.assertRaisesRegex(RuntimeError, "foreign"):
                optional_runtime.provision("claude-native", node, node.parent)
            install.assert_not_called()
            native.assert_called_with("anthropic")
            version.return_value = False
            with self.assertRaisesRegex(RuntimeError, "incompatible"):
                optional_runtime.provision("claude-native", node, node.parent)
            bundle.return_value = None
            with self.assertRaisesRegex(RuntimeError, "missing SDK"):
                optional_runtime.provision("claude-native", node, node.parent)
            bundle.return_value = str(target)
            system.return_value = "/foreign/claude"
            version.return_value = True
            self.assertFalse(optional_runtime.provision("claude-native", node, node.parent))
            self.assertEqual(link.readlink(), target)
            system.return_value = None
            native.return_value = False
            with self.assertRaisesRegex(RuntimeError, "readiness"):
                optional_runtime.provision("claude-native", node, node.parent)
            install.assert_not_called()

    def test_native_claude_refuses_foreign_destinations_before_mutation(self):
        from omnigent.inner import claude_sdk_executor as executor
        from omnigent.onboarding import harness_install as api

        root = self.root / "tool"
        bundle = root / "sdk/claude"
        bundle.parent.mkdir(parents=True)
        bundle.write_text("synthetic CLI")
        bundle.chmod(0o700)
        for kind in ("regular", "wrong-link", "dangling-link", "linked-parent"):
            home = self.root / kind
            node = home / "cli/node-v22.1.0/bin"
            node.mkdir(parents=True)
            target = node / "claude"
            if kind == "regular":
                target.write_text("foreign CLI")
            elif kind in ("wrong-link", "dangling-link"):
                foreign = home / "foreign"
                if kind == "wrong-link":
                    foreign.write_text("foreign CLI")
                target.symlink_to(foreign)
            else:
                outside = home / "outside"
                outside.mkdir()
                target = outside / "claude"
                node = node / "linked"
                node.symlink_to(outside, target_is_directory=True)
            before = target.readlink() if target.is_symlink() else (
                target.read_bytes() if target.exists() else None)
            with patch.object(Path, "home", return_value=home), \
                    patch.object(optional_runtime, "validate_native_paths", side_effect=(
                        RuntimeError("linked parent") if kind == "linked-parent" else None),
                        return_value=node), \
                    patch.object(optional_runtime.sys, "prefix", str(root)), \
                    patch.object(optional_runtime, "owned_tree", return_value=True), \
                    patch.dict(os.environ, {"PATH": str(node)}), \
                    patch.object(executor, "_find_bundled_claude", return_value=str(bundle)), \
                    patch.object(executor, "_find_system_claude", return_value=None), \
                    patch.object(api, "harness_cli_binary", return_value=None), \
                    patch.object(api, "_harness_cli_version_satisfies", return_value=True), \
                    patch.object(api, "try_install_harness_cli") as install, \
                    self.assertRaises(RuntimeError):
                optional_runtime.provision("claude-native", node, node.parent)
            install.assert_not_called()
            after = target.readlink() if target.is_symlink() else (
                target.read_bytes() if target.exists() else None)
            self.assertEqual(before, after)

    def test_native_claude_gateway_selection_and_scoped_defaults(self):
        from omnigent.harnesses.claude_native.main import (
            _provider_config_for_native_claude,
        )
        from omnigent.onboarding import harness_readiness, provider_config

        config = {"providers": {
            "Azure_AI": self.entry,
            "Azure_Kimi": {"kind": "gateway", "default": "pi", "openai": {
                "base_url": "https://kimi.example.invalid/openai/v1",
                "api_key_ref": "env:TEST_KIMI_KEY", "wire_api": "chat",
                "models": {"default": "synthetic-kimi"}}},
            "Azure_Claude": {"kind": "gateway", "default": "anthropic", "anthropic": {
                "base_url": "https://claude.example.invalid/anthropic",
                "api_key_ref": "env:TEST_CLAUDE_KEY",
                "models": {"default": "claude-haiku-5-5"}}},
        }}
        with patch.dict(os.environ, {"TEST_CLAUDE_KEY": "synthetic-claude-key",
                                     "TEST_KIMI_KEY": "synthetic-kimi-key",
                                     "TEST_OMNIGENT_KEY": "synthetic-gpt-key"}):
            for harness, name in (("claude-native", "Azure_Claude"),
                                  ("pi", "Azure_Kimi"), ("codex", "Azure_AI")):
                self.assertEqual(provider_config.default_provider_for_harness(
                    config, harness).name, name)
            entry = provider_config.load_providers(config)["Azure_Claude"]
            native = _provider_config_for_native_claude(entry)
            self.assertEqual(native.env["ANTHROPIC_BASE_URL"],
                             "https://claude.example.invalid/anthropic")
            self.assertEqual(native.model, "claude-haiku-5-5")
            self.assertIn("claude-haiku-5-5", native.routable_models)
            self.assertEqual(native.api_key_helper, "printf %s synthetic-claude-key")
            with patch.object(harness_readiness, "load_config", return_value=config):
                self.assertTrue(harness_readiness._family_provider_configured("claude-native"))
                with patch.object(harness_readiness, "_binary_availability_reason", return_value=True), \
                        patch("omnigent.onboarding.harness_install.harness_cli_logged_in") as login:
                    self.assertIs(harness_readiness._cli_family_availability(
                        "claude-native", "anthropic"), True)
                    login.assert_not_called()

    def test_pi_install_and_failure_contract(self):
        from omnigent.onboarding import harness_install as api

        node = self.root / "cli/node-v22.1.0/bin"
        node.mkdir(parents=True)
        npm = node / "npm"
        npm.write_text("synthetic npm")
        npm.chmod(0o700)
        package = node.parent / "lib/node_modules/@earendil-works/pi-coding-agent"
        package.mkdir(parents=True)
        binary = package / "pi.js"
        binary.write_text("synthetic CLI")
        target = node / "pi"
        target.symlink_to(binary)
        with patch.object(Path, "home", return_value=self.root), \
                patch.object(optional_runtime, "validate_native_paths", return_value=node), \
                patch.dict(os.environ, {"PATH": str(node)}), \
                patch.object(api, "harness_cli_binary", return_value=str(target)), \
                patch.object(api, "harness_cli_installed", side_effect=[False, True]) as ready, \
                patch.object(api, "try_install_harness_cli", return_value=SimpleNamespace(installed=True)) as install:
            self.assertTrue(optional_runtime.provision("pi", node, node.parent))
            install.assert_called_once_with("pi")
            ready.side_effect = [True, True]
            install.reset_mock()
            self.assertFalse(optional_runtime.provision("pi", node, node.parent))
            install.assert_not_called()
            ready.side_effect = [False]
            install.return_value.installed = False
            with self.assertRaisesRegex(RuntimeError, "installation"):
                optional_runtime.provision("pi", node, node.parent)
            ready.side_effect = [False, False]
            install.return_value.installed = True
            with self.assertRaisesRegex(RuntimeError, "readiness"):
                optional_runtime.provision("pi", node, node.parent)
            with patch.object(api, "harness_cli_binary", return_value="/foreign/pi"), \
                    self.assertRaisesRegex(RuntimeError, "foreign"):
                optional_runtime.provision("pi", node, node.parent)
            ready.side_effect = [False]
            with patch.object(api, "harness_install_command", return_value=["bash", "-c", "foreign"]), \
                    self.assertRaisesRegex(RuntimeError, "installer contract"):
                optional_runtime.provision("pi", node, node.parent)
    def test_codex_missing_package_rejects_foreign_destination_ancestors(self):
        from omnigent.onboarding import harness_install as api

        for relative in ("lib", "lib/node_modules", "lib/node_modules/@openai"):
            for kind in ("symlink", "foreign-owner"):
                with self.subTest(ancestor=relative, kind=kind):
                    home = self.root / (relative.replace("/", "-") + kind)
                    node = home / "cli/node-v22.1.0/bin"
                    node.mkdir(parents=True)
                    npm = node / "npm"
                    npm.write_text("synthetic npm")
                    npm.chmod(0o700)
                    ancestor = node.parent / relative
                    ancestor.parent.mkdir(parents=True, exist_ok=True)
                    if kind == "symlink":
                        outside = home / "outside"
                        outside.mkdir()
                        ancestor.symlink_to(outside, target_is_directory=True)
                    else:
                        ancestor.mkdir()
                    real_lstat = Path.lstat
                    def metadata(path, ancestor=ancestor, kind=kind, real_lstat=real_lstat):
                        result = real_lstat(path)
                        if path == ancestor and kind == "foreign-owner":
                            values = list(result)
                            values[4] = os.getuid() + 1
                            return os.stat_result(values)
                        return result

                    with patch.object(Path, "home", return_value=home), \
                            patch.object(codex, "validate_native_paths", return_value=node), \
                            patch.object(Path, "lstat", metadata), \
                            patch.dict(os.environ, {"PATH": str(node)}), \
                            patch.object(codex.subprocess, "run", return_value=SimpleNamespace(
                                stdout=str(node.parent))), \
                            patch.object(api, "try_install_harness_cli") as install, \
                            self.assertRaisesRegex(RuntimeError, "foreign package destination"):
                        codex.provision(node, node.parent)
                    install.assert_not_called()

    def test_codex_fresh_install_with_missing_owned_destination(self):
        from omnigent.onboarding import harness_install as api

        node = self.root / "cli/node-v22.1.0/bin"
        node.mkdir(parents=True)
        npm = node / "npm"
        npm.write_text("synthetic npm")
        npm.chmod(0o700)
        target = node / "codex"

        def install(key):
            self.assertEqual(key, "openai")
            package = node.parent / "lib/node_modules/@openai/codex"
            package.mkdir(parents=True)
            binary = package / "codex.js"
            binary.write_text("synthetic CLI")
            target.symlink_to(binary)
            return SimpleNamespace(installed=True)

        with patch.object(Path, "home", return_value=self.root), \
                patch.object(codex, "validate_native_paths", return_value=node), \
                patch.dict(os.environ, {"PATH": str(node)}), \
                patch.object(codex.subprocess, "run", return_value=SimpleNamespace(
                    stdout=str(node.parent))), \
                patch.object(api, "harness_cli_binary", side_effect=[None, str(target)]), \
                patch.object(api, "harness_cli_installed", side_effect=[False, True]), \
                patch.object(api, "try_install_harness_cli", side_effect=install):
            self.assertTrue(codex.provision(node, node.parent))

    def test_provider_export_is_read_only_and_excludes_admin_and_unrelated_secrets(self):
        conf = self.root / "export.yaml"
        section = {"providers": {"managed": self.entry}}
        conf.write_text(yaml.safe_dump({"omnigent": section}))
        dotenv = self.root / "source.env"
        dotenv.write_text("TEST_OMNIGENT_KEY=synthetic-provider\n"
                          "UNRELATED_SECRET=must-not-cross\n"
                          "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME=admin\n"
                          "OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD=admin-secret\n")
        argv = ["render_config.py", "--bootstrap-conf", str(conf),
                "--config", str(self.root / "config.yaml"), "--env-file", str(self.root / "env"),
                "--state", str(self.root / "state"), "--dotenv", str(dotenv), "--export-env"]
        with patch("sys.argv", argv), patch.dict(os.environ, {}, clear=True), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            renderer.main()
        self.assertEqual(json.loads(output.getvalue()),
                         {"TEST_OMNIGENT_KEY": "synthetic-provider"})
        self.assertFalse((self.root / "config.yaml").exists())
        self.assertFalse((self.root / "env").exists())
        self.assertNotIn("UNRELATED_SECRET", output.getvalue())
        for name in ("OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD",
                     "ACCOUNTS_INIT_ADMIN_PASSWORD",
                     "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME",
                     "ACCOUNTS_INIT_ADMIN_USERNAME"):
            for field, value in (("api_key_ref", f"env:{name}"),
                                 ("base_url", f"https://${{{name}}}.invalid/v1")):
                forbidden = copy.deepcopy(self.entry)
                forbidden["optional"] = True
                forbidden["openai"][field] = value
                conf.write_text(yaml.safe_dump({"omnigent": {
                    "providers": {"managed": forbidden}}}))
                for mode in ("--export-env", "--no-admin-seed"):
                    with self.subTest(name=name, field=field, mode=mode), \
                            patch("sys.argv", argv[:-1] + [mode]), \
                            patch.dict(os.environ, {}, clear=True), \
                            patch.object(renderer, "resolve_env") as resolve, \
                            contextlib.redirect_stderr(io.StringIO()), \
                            contextlib.redirect_stdout(io.StringIO()) as refused, \
                            self.assertRaises(SystemExit):
                        renderer.main()
                    resolve.assert_not_called()
                    self.assertEqual(refused.getvalue(), "")

    def test_provider_json_roundtrip_preserves_escaped_values_and_optional_skip(self):
        conf = self.root / "export.yaml"
        optional = copy.deepcopy(self.entry)
        optional["optional"] = True
        optional["default"] = False
        optional["openai"]["api_key_ref"] = "env:MISSING_SYNTHETIC_KEY"
        conf.write_text(yaml.safe_dump({"omnigent": {"providers": {
            "managed": self.entry, "optional": optional}}}))
        dotenv = self.root / "source.env"
        secret = 'synthetic \\key "quoted" $literal #hash'
        dotenv.write_text(f"TEST_OMNIGENT_KEY='{secret}'\n")
        argv = ["render_config.py", "--bootstrap-conf", str(conf),
                "--config", str(self.root / "config.yaml"),
                "--env-file", str(self.root / "env"),
                "--state", str(self.root / "state")]
        with patch("sys.argv", argv + ["--dotenv", str(dotenv), "--export-env"]), \
                patch.dict(os.environ, {}, clear=True), \
                contextlib.redirect_stdout(io.StringIO()) as output, \
                contextlib.redirect_stderr(io.StringIO()) as notices:
            renderer.main()
        self.assertEqual(json.loads(output.getvalue()), {"TEST_OMNIGENT_KEY": secret})
        self.assertIn("skipped optional provider", notices.getvalue())
        self.assertNotIn(secret, notices.getvalue())
        handoff = self.root / "provider-input.json"
        handoff.write_text(output.getvalue())
        handoff.chmod(0o600)
        self.assertEqual(renderer.load_provider_input(str(handoff)),
                         {"TEST_OMNIGENT_KEY": secret})
        with patch("sys.argv", argv + ["--provider-input", str(handoff)]), \
                patch.dict(os.environ, {}, clear=True), \
                contextlib.redirect_stdout(io.StringIO()) as rendered:
            renderer.main()
        self.assertEqual((self.root / "env").read_text(),
                         renderer.systemd_env_line("TEST_OMNIGENT_KEY", secret) + "\n")
        self.assertNotIn(secret, rendered.getvalue())
        before = (self.root / "env").read_bytes()
        with patch("sys.argv", argv + ["--provider-input", str(handoff)]), \
                patch.dict(os.environ, {}, clear=True), \
                contextlib.redirect_stdout(io.StringIO()) as rerun:
            renderer.main()
        self.assertIn("RESULT: unchanged", rerun.getvalue())
        self.assertEqual((self.root / "env").read_bytes(), before)

    def test_provider_json_input_rejects_unsafe_files_and_invalid_mappings(self):
        handoff = self.root / "provider-input.json"
        for value in ([], {"BAD-NAME": "synthetic"}, {"TEST_KEY": 1},
                      {"ACCOUNTS_INIT_ADMIN_PASSWORD": "synthetic"}):
            with self.subTest(value=value):
                handoff.write_text(json.dumps(value))
                handoff.chmod(0o600)
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    renderer.load_provider_input(str(handoff))
        handoff.write_text('{"TEST_KEY": "synthetic"}')
        handoff.chmod(0o644)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            renderer.load_provider_input(str(handoff))
        handoff.chmod(0o600)
        linked = self.root / "linked-input"
        linked.symlink_to(handoff)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            renderer.load_provider_input(str(linked))

    def test_runner_unit_maps_identity_paths_and_root_gate(self):
        server = (STEP / "omnigent.service").read_text()
        runner = (STEP / "omnigent-host.service").read_text()
        self.assertIn("User=omnigent\nGroup=omnigent\n", server)
        self.assertIn("User=omnigent-runner\nGroup=omnigent-runner\n", runner)
        self.assertIn("ExecStartPre=+/usr/bin/python3", server)
        self.assertIn("OMNIGENT_DATA_DIR=/var/lib/omnigent/data", server)
        self.assertIn("OMNIGENT_DATA_DIR=/var/lib/omnigent-runner/data", runner)
        for text in (server, runner):
            self.assertIn("ProtectHome=true", text)
            self.assertIn("NoNewPrivileges=true", text)
            self.assertIn("PrivateTmp=true", text)
            self.assertIn("ProtectSystem=strict", text)
            self.assertIn("UMask=0077", text)
            self.assertNotIn("/home/luke", text)

    def test_runner_refuses_foreign_token_destination(self):
        data = self.root / "data"
        data.mkdir(mode=0o700)
        target = data / "auth_tokens.json"
        target.write_text("synthetic")
        target.chmod(0o600)
        real_lstat = Path.lstat
        for foreign in (data, target):
            with self.subTest(path=foreign):
                def metadata(path, foreign=foreign, real_lstat=real_lstat):
                    result = real_lstat(path)
                    if path == foreign:
                        values = list(result)
                        values[4] = os.getuid() + 1
                        return os.stat_result(values)
                    return result
                with patch.dict(os.environ, {"OMNIGENT_DATA_DIR": str(data)}), \
                        patch.object(Path, "lstat", metadata), \
                        self.assertRaisesRegex(enrollment.EnrollmentError, "unsafe"):
                    enrollment.runner_token_path()

    def test_runner_refuses_unsafe_tokens_before_load_or_refresh(self):
        for kind in ("mode", "hardlink", "symlink", "directory"):
            with self.subTest(kind=kind):
                data = self.root / f"tokens-{kind}"
                data.mkdir(mode=0o700)
                target = data / "auth_tokens.json"
                target.write_text("synthetic")
                target.chmod(0o600)
                if kind == "mode":
                    target.chmod(0o644)
                elif kind == "hardlink":
                    os.link(target, data / "linked")
                elif kind == "symlink":
                    target.rename(data / "original")
                    target.symlink_to(data / "original")
                else:
                    data.chmod(0o755)
                auth = MagicMock()
                client = MagicMock()
                with patch.dict(os.environ, {"OMNIGENT_DATA_DIR": str(data)}), \
                        self.assertRaisesRegex(enrollment.EnrollmentError, "unsafe"):
                    enrollment.runner_token(client, "https://omni.example.invalid", auth)
                auth.load_token.assert_not_called()
                auth.refresh_stored_token.assert_not_called()
                client.get.assert_not_called()

    def test_codex_installs_only_owned_selected_private_cli(self):
        from omnigent.onboarding import harness_install as api

        node = self.root / "cli/node-v22.1.0/bin"
        node.mkdir(parents=True)
        npm = node / "npm"
        npm.write_text("synthetic executable")
        npm.chmod(0o700)
        package = node.parent / "lib/node_modules/@openai/codex"
        package.mkdir(parents=True)
        binary = package / "codex.js"
        binary.write_text("synthetic CLI")
        target = node / "codex"
        target.symlink_to(binary)
        with patch.object(Path, "home", return_value=self.root), \
                patch.object(codex, "validate_native_paths", return_value=node) as paths, \
                patch.dict(os.environ, {"PATH": str(node)}), \
                patch.object(codex.subprocess, "run", return_value=SimpleNamespace(
                    stdout=str(node.parent))), \
                patch.object(api, "harness_cli_binary", return_value=str(target)), \
                patch.object(api, "invalidate_harness_probe_caches") as invalidate, \
                patch.object(api, "harness_cli_installed", return_value=True) as ready, \
                patch.object(api, "try_install_harness_cli", return_value=SimpleNamespace(
                    installed=True)) as install:
            self.assertFalse(codex.provision(node, node.parent))
            install.assert_not_called()
            self.assertEqual(ready.call_count, 2)
            self.assertEqual(invalidate.call_count, 2)
            paths.assert_called_with(node, node.parent)
            ready.side_effect = [False, True]
            self.assertTrue(codex.provision(node, node.parent))
            install.assert_called_once_with("openai")
            ready.side_effect = [False]
            install.return_value.installed = False
            with self.assertRaisesRegex(RuntimeError, "installation"):
                codex.provision(node, node.parent)
            install.return_value.installed = True
            ready.side_effect = [False, False]
            with self.assertRaisesRegex(RuntimeError, "readiness"):
                codex.provision(node, node.parent)
            ready.side_effect = RuntimeError("internal API failure")
            with self.assertRaisesRegex(RuntimeError, "internal API failure"):
                codex.provision(node, node.parent)
            ready.side_effect = None
            with patch.object(api, "harness_cli_binary", return_value="/foreign/codex"), \
                    self.assertRaisesRegex(RuntimeError, "foreign codex"):
                codex.provision(node, node.parent)
            with patch.object(api, "try_install_harness_cli", None), \
                    self.assertRaisesRegex(RuntimeError, "api"):
                codex.provision(node, node.parent)

    def setUp(self):
        previous_umask = os.umask(0o077)
        self.addCleanup(os.umask, previous_umask)
        scratch = Path.home() / ".tmpdir"
        self.assertTrue(scratch.is_dir())
        self.root = Path(tempfile.mkdtemp(prefix="omnigent-regression-", dir=scratch))
        self.entry = {
            "kind": "gateway", "default": True,
            "openai": {"base_url": "https://example.invalid/v1",
                       "api_key_ref": "env:TEST_OMNIGENT_KEY"},
        }

    def test_worker_enrollment_login_reuse_and_conflicts(self):
        from omnigent.host import identity

        from omnigent import cli_auth

        server = "https://omni.example.invalid"
        data = self.root / "data"
        data.mkdir(mode=0o700)
        invite = self.root / "invite"
        invite.write_text(json.dumps({"username": "test-admin", "password": "synthetic-password"}))
        invite.chmod(0o600)
        server_config = self.root / "server-config"
        server_config.mkdir(mode=0o700)
        server_input = server_config / ".bootstrap-input.json"
        server_input.write_text(json.dumps({
            "schema": 1, "role": "server",
            "configuration": {"omnigent": {"providers": {}, "inference": {}}},
            "environment": {
                "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME": "test-admin",
                "OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD": "synthetic-password",
            },
        }))
        server_input.chmod(0o600)
        account = {"id": "test-admin", "is_admin": True}
        client = MagicMock()
        client.get.side_effect = lambda path, **kw: SimpleNamespace(
            status_code=200, json=lambda: (
                {"status": "ok"} if path == "/health" else
                account if path == "/auth/me" else {"status": "online"}))
        client.post.return_value = SimpleNamespace(status_code=200, json=lambda: {
            "token": "synthetic-token", "refresh_token": "synthetic-refresh",
            "expires_in": 3600, "user": account})
        http = MagicMock()
        http.__enter__.return_value = client
        def persist(**values):
            (data / "auth_tokens.json").write_text(json.dumps(values))
        with patch.dict(os.environ, {"OMNIGENT_DATA_DIR": str(data)}), \
                patch.object(enrollment.httpx, "Client", return_value=http), \
                patch.object(cli_auth, "load_token", return_value=None), \
                patch.object(cli_auth, "refresh_stored_token", return_value=None), \
                patch.object(cli_auth, "_load_entry", return_value={}), \
                patch.object(cli_auth, "store_token", side_effect=persist) as store:
            output = io.StringIO()
            with contextlib.redirect_stdout(output), patch.object(identity, "load_host_identity_if_present", return_value=None):
                enrollment.enroll_runner(server, str(invite), "test-admin")
            register = client.post.call_args_list[0].kwargs["json"]
            self.assertEqual(client.post.call_args.args[0], "/auth/login")
            self.assertEqual(client.post.call_count, 1)
            self.assertEqual(register["username"], "test-admin")
            self.assertEqual(register["password"], "synthetic-password")
            self.assertEqual(store.call_args.kwargs["refresh_token"], "synthetic-refresh")
            self.assertNotIn("synthetic-token", output.getvalue())
            self.assertNotIn(register["password"], output.getvalue())
            self.assertNotIn("synthetic-password", (data / "auth_tokens.json").read_text())
            self.assertEqual(stat.S_IMODE((data / "auth_tokens.json").stat().st_mode), 0o600)
            client.post.reset_mock()
            with patch.object(cli_auth, "load_token", return_value="synthetic-token"), \
                    patch.object(cli_auth, "_load_entry", return_value={"refresh_token": "existing", "user_id": "test-admin"}), \
                    patch.object(identity, "load_host_identity_if_present",
                                 return_value=SimpleNamespace(host_id="host_existing")):
                enrollment.enroll_runner(server, str(invite), "test-admin")
                enrollment.verify_runner(server, "test-admin")
            client.post.assert_not_called()
            account.update(id="omnigent-runner", is_admin=False)
            with patch.object(cli_auth, "load_token", return_value="synthetic-token"), \
                    self.assertRaisesRegex(enrollment.EnrollmentError, "configured human admin"):
                enrollment.enroll_runner(server, str(invite), "test-admin")

    def test_human_enrollment_refuses_cross_owner_host_and_stored_grant(self):
        from omnigent.host import identity

        from omnigent import cli_auth

        data = self.root / "data"
        data.mkdir(mode=0o700)
        client = MagicMock()
        with patch.dict(os.environ, {"OMNIGENT_DATA_DIR": str(data)}), \
                patch.object(cli_auth, "_load_entry", return_value={"user_id": "other-account"}), \
                patch.object(cli_auth, "load_token") as load, \
                patch.object(cli_auth, "refresh_stored_token") as refresh, \
                self.assertRaisesRegex(enrollment.EnrollmentError, "another account"):
            enrollment.runner_token(client, "https://example.invalid", cli_auth, "test-admin")
        load.assert_not_called()
        refresh.assert_not_called()
        with patch.object(identity, "load_host_identity_if_present", return_value=SimpleNamespace(host_id="host_existing")):
            for status in (403, 404, 409, 500):
                client.get.return_value.status_code = status
                with self.subTest(status=status), self.assertRaisesRegex(enrollment.EnrollmentError, "preserve host ID"):
                    enrollment.check_existing_host(client, "synthetic-token")
            client.get.return_value.status_code = 200
            enrollment.check_existing_host(client, "synthetic-token")

    def test_runner_verification_waits_for_initial_identity_and_enforces_stability(self):
        from omnigent.host import identity

        from omnigent import cli_auth

        host = SimpleNamespace(host_id="host_existing")
        cases = [
            ([None, None, host, host], ["offline", "online"], None, 2),
            ([None] * 61, [], "did not connect", 59),
            ([None, host, None], ["offline"], "changed unexpectedly", 1),
            ([host, SimpleNamespace(host_id="host_changed")], [],
             "changed unexpectedly", 0),
        ]
        for identities, statuses, error, sleeps in cases:
            client = MagicMock()
            client.get.side_effect = [SimpleNamespace(
                status_code=200, json=lambda status=status: {"status": status}
            ) for status in statuses]
            http = MagicMock()
            http.__enter__.return_value = client
            with self.subTest(error=error, identities=identities), \
                    patch.object(enrollment.httpx, "Client", return_value=http), \
                    patch.object(enrollment, "wait_for_health"), \
                    patch.object(enrollment, "runner_token", return_value="runner-token"), \
                    patch.object(cli_auth, "load_token", return_value="runner-token"), \
                    patch.object(identity, "load_host_identity_if_present",
                                 side_effect=identities), \
                    patch.object(enrollment.time, "sleep") as sleep, \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                if error:
                    with self.assertRaisesRegex(enrollment.EnrollmentError, error):
                        enrollment.verify_runner("https://omni.example.invalid")
                else:
                    enrollment.verify_runner("https://omni.example.invalid")
                    self.assertIn("authenticated and connected", output.getvalue())
                self.assertEqual(sleep.call_count, sleeps)
                self.assertEqual(client.get.call_count, len(statuses))
                for call in client.get.call_args_list:
                    self.assertEqual(call.args[0], "/v1/hosts/host_existing")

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
        with patch.object(preflight.os, "access", return_value=False), \
                self.assertRaises(preflight.PreflightError):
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
            with self.subTest(path=path), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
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
                        with contextlib.redirect_stderr(io.StringIO()), \
                                self.assertRaises(SystemExit):
                            renderer.validate_providers({"managed": entry})
                    else:
                        needed = renderer.validate_providers({"managed": entry})
                        self.assertEqual(needed, {"TEST_KEY"} if "$" in value else set())

    def test_azure_placeholder_providers_coexist_without_changing_gpt_default(self):
        example = (STEP.parents[1] / "example.bootstrap.conf.yml").read_text()
        block = example.split("#   providers:\n", 1)[1].split("# These commented", 1)[0]
        providers = yaml.safe_load(
            "providers:\n" + "\n".join(line[4:] for line in block.splitlines())
        )["providers"]
        providers.pop("ollama")
        config, env, state, conf = (
            self.root / name for name in ("config.yaml", "env", "state", "bootstrap.yaml")
        )
        conf.write_text(yaml.safe_dump({"omnigent": {"providers": providers}}))
        values = {
            "AZURE_OPENAI_BASE_URL": "https://azure-gpt.example.invalid/openai/v1/",
            "AZURE_OPENAI_API_KEY": "synthetic-gpt-key",
            "AZURE_KIMI_API_KEY": "synthetic-kimi-key",
            "AZURE_CLAUDE_API_KEY": "synthetic-claude-key",
        }
        argv = ["render_config.py", "--bootstrap-conf", str(conf),
                "--config", str(config), "--env-file", str(env),
                "--state", str(state), "--dotenv", str(self.root / ".env")]
        output = io.StringIO()
        with patch("sys.argv", argv), patch.dict(os.environ, values, clear=True), \
                contextlib.redirect_stdout(output):
            renderer.main()
        rendered = yaml.safe_load(config.read_text())["providers"]
        self.assertIn("HARNESS_READY: pi claude-native", output.getvalue())
        self.assertNotIn("optional", rendered["Azure_Kimi"])
        self.assertNotIn("optional", rendered["Azure_Claude"])
        self.assertEqual(set(rendered), {"Azure_AI", "Azure_Kimi", "Azure_Claude"})
        self.assertTrue(rendered["Azure_AI"]["default"])
        self.assertEqual(rendered["Azure_AI"]["openai"]["models"]["default"], "gpt-6.1-sol")
        self.assertEqual(rendered["Azure_AI"]["openai"]["wire_api"], "responses")
        self.assertEqual(rendered["Azure_Kimi"]["openai"]["wire_api"], "chat")
        self.assertTrue(rendered["Azure_Claude"]["anthropic"]["base_url"].endswith("/anthropic"))
        self.assertNotIn("wire_api", rendered["Azure_Claude"]["anthropic"])
        for name, family, key in (
            ("Azure_AI", "openai", "AZURE_OPENAI_API_KEY"),
            ("Azure_Kimi", "openai", "AZURE_KIMI_API_KEY"),
            ("Azure_Claude", "anthropic", "AZURE_CLAUDE_API_KEY"),
        ):
            self.assertEqual(rendered[name][family]["api_key_ref"], f"env:{key}")
            self.assertIn(f"{key}={values[key]}", env.read_text())
            self.assertNotIn(values[key], config.read_text() + output.getvalue())
            if name != "Azure_AI":
                self.assertEqual(rendered[name]["default"],
                                 "pi" if name == "Azure_Kimi" else "anthropic")
                self.assertTrue(rendered[name][family]["models"]["default"].startswith(
                    "REPLACE_WITH_AZURE_"))

    def test_endpoint_rendering_converges_and_preserves_unmanaged_providers(self):
        config, env, state, conf = (
            self.root / name for name in ("config.yaml", "env", "state", "bootstrap.yaml")
        )
        unmanaged = copy.deepcopy(self.entry)
        unmanaged["default"] = False
        unmanaged["openai"]["base_url"] = "$USER_ENDPOINT"
        config.write_text(yaml.safe_dump({
            "providers": {"user_owned": unmanaged}, "unrelated": "preserve",
        }))
        entry = copy.deepcopy(self.entry)
        entry["openai"]["base_url"] = "${TEST_ENDPOINT}/$TEST_API_PATH"
        conf.write_text(yaml.safe_dump({"omnigent": {"providers": {"managed": entry}}}))
        argv = ["render_config.py", "--bootstrap-conf", str(conf),
                "--config", str(config), "--env-file", str(env),
                "--state", str(state), "--dotenv", str(self.root / ".env")]
        values = {"TEST_OMNIGENT_KEY": "synthetic-placeholder",
                  "TEST_ENDPOINT": "https://example.invalid", "TEST_API_PATH": "v1"}
        with patch("sys.argv", argv), patch.dict(os.environ, values, clear=True), \
                patch.object(renderer, "validate_with_omnigent") as validate:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                renderer.main()
            rendered = yaml.safe_load(config.read_text())
            self.assertEqual(rendered["providers"]["managed"]["openai"]["base_url"],
                             "https://example.invalid/v1")
            self.assertEqual(rendered["providers"]["managed"]["openai"]["api_key_ref"],
                             "env:TEST_OMNIGENT_KEY")
            self.assertEqual(rendered["providers"]["user_owned"], unmanaged)
            self.assertEqual(rendered["unrelated"], "preserve")
            validate.assert_called_with(str(self.root), rendered)
            self.assertNotIn("synthetic-placeholder", config.read_text())
            self.assertNotIn("synthetic-placeholder", output.getvalue())
            before = {path: path.read_bytes() for path in (config, env, state)}
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                renderer.main()
            self.assertIn("RESULT: unchanged", output.getvalue())
            self.assertEqual(before, {path: path.read_bytes() for path in before})
            os.environ["TEST_ENDPOINT"] = "https://changed.example.invalid"
            with contextlib.redirect_stdout(io.StringIO()):
                renderer.main()
            self.assertEqual(
                yaml.safe_load(config.read_text())["providers"]["managed"]["openai"]["base_url"],
                "https://changed.example.invalid/v1",
            )
            before = {path: path.read_bytes() for path in (config, env, state)}
            for value in (None, "$NESTED_ENDPOINT", "${TEST_ENDPOINT:-fallback}"):
                with self.subTest(value=value):
                    if value is None:
                        os.environ.pop("TEST_ENDPOINT", None)
                    else:
                        os.environ["TEST_ENDPOINT"] = value
                    with contextlib.redirect_stdout(io.StringIO()), \
                            contextlib.redirect_stderr(io.StringIO()), \
                            self.assertRaises(SystemExit):
                        renderer.main()
                    self.assertEqual(before, {path: path.read_bytes() for path in before})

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
        }), contextlib.redirect_stderr(error), contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaises(SystemExit):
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
