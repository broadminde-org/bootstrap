"""Offline tests against the authentic installed v0.27.0 runner source."""

import asyncio
import contextlib
import hashlib
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from omnigent.spec.types import AgentSpec, BuiltinToolConfig, ExecutorSpec, ToolsConfig
from omnigent.tools.builtins.web_fetch import build_researcher_spec

import omnigent

STEP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STEP))
import provision_native_web as web


class NativeWebTests(unittest.TestCase):
    def setUp(self):
        old_umask = os.umask(0o077)
        self.addCleanup(os.umask, old_umask)
        self.root = Path(tempfile.mkdtemp(
            prefix="native-web-", dir=Path.home() / ".tmpdir"))
        self.path = self.root / web.SOURCE
        self.path.parent.mkdir()
        source = (Path(omnigent.__file__).parent / web.SOURCE).read_bytes()
        if source.count(web.NEW) == 1:
            source = source.replace(web.NEW, web.OLD)
        self.assertEqual(hashlib.sha256(source).hexdigest(), web.ORIGINAL_SHA256)
        self.original = source
        self.path.write_bytes(source)
        for mock in (patch.object(Path, "home", return_value=self.root),
                     patch.object(web.sys, "prefix", str(self.root))):
            mock.start()
            self.addCleanup(mock.stop)

    def module(self, source):
        module = types.ModuleType("bootstrap_test_native_web")
        with patch.dict(sys.modules, {module.__name__: module}):
            exec(compile(source, str(self.path), "exec"), module.__dict__)  # noqa: S102 - authenticated offline fixture
        return module

    def spec(self, harness="claude-native", builtins=None):
        return AgentSpec(
            name="native-test", spec_version=1,
            executor=ExecutorSpec(config={"harness": harness}),
            tools=ToolsConfig(builtins=builtins if builtins is not None else [
                BuiltinToolConfig("web_search", {"search_provider": "duckduckgo"}),
                BuiltinToolConfig("web_read", {"read_provider": "jina"}),
                BuiltinToolConfig("web_fetch")]),
        )

    def test_atomic_checked_rerun_and_foreign_rejection(self):
        self.path.chmod(0o640)
        with patch.object(web.os, "replace") as publish:
            self.assertTrue(web.provision(self.root, "0.27.0", check=True))
        publish.assert_not_called()
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertTrue(web.provision(self.root, "0.27.0"))
        self.assertFalse(web.provision(self.root, "0.27.0"))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o640)
        for content in (self.original + b"\n# foreign\n",
                        self.path.read_bytes() + b"\n# foreign\n"):
            self.path.write_bytes(content)
            with patch.object(web.tempfile, "mkstemp") as stage, \
                    self.assertRaises(ValueError):
                web.provision(self.root, "0.27.0")
            stage.assert_not_called()
            self.assertEqual(self.path.read_bytes(), content)
        with self.assertRaises(ValueError):
            web.provision(self.root, "0.28.0")

    def test_unsafe_paths_and_failed_staging(self):
        self.path.parent.chmod(0o777)
        with self.assertRaises(ValueError):
            web.provision(self.root, "0.27.0")
        self.path.parent.chmod(0o700)
        with patch.object(web.os, "replace", side_effect=OSError("interrupted")), \
                self.assertRaises(OSError):
            web.provision(self.root, "0.27.0")
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertTrue(web.provision(self.root, "0.27.0"))
        self.path.rename(self.path.with_suffix(".real"))
        self.path.symlink_to(self.path.with_suffix(".real"))
        with self.assertRaises(ValueError):
            web.provision(self.root, "0.27.0")

    def test_foreign_owner_hardlink_and_short_write_refuse(self):
        real_lstat = Path.lstat

        def foreign_metadata(path):
            metadata = real_lstat(path)
            if path == self.path:
                values = list(metadata)
                values[4] = os.getuid() + 1
                return os.stat_result(values)
            return metadata

        with patch.object(Path, "lstat", foreign_metadata), \
                self.assertRaises(ValueError):
            web.provision(self.root, "0.27.0")
        alias = self.path.with_suffix(".alias")
        os.link(self.path, alias)
        with self.assertRaises(ValueError):
            web.provision(self.root, "0.27.0")
        # Retain the linked evidence; use a fresh single-link source for retry.
        self.path.rename(self.path.with_suffix(".linked"))
        self.path.write_bytes(self.original)
        fdopen = os.fdopen

        @contextlib.contextmanager
        def short_writer(descriptor, mode):
            with fdopen(descriptor, mode) as handle:
                yield SimpleNamespace(write=lambda data: handle.write(data[:10]))

        with patch.object(web.os, "fdopen", short_writer), \
                patch.object(web.os, "replace") as publish, \
                self.assertRaises(OSError):
            web.provision(self.root, "0.27.0")
        publish.assert_not_called()
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertTrue(web.provision(self.root, "0.27.0"))

    def test_actual_schema_builder_preserves_gates_and_dispatch(self):
        original = self.module(self.original)
        web.provision(self.root, "0.27.0")
        corrected = self.module(self.path.read_bytes())
        names = {"web_search", "web_read", "web_fetch"}
        for harness in ("claude-native", "codex-native", "pi-native"):
            spec = self.spec(harness)
            with patch("omnigent.tools.builtins.web_fetch.shutil.which",
                       return_value="/usr/bin/bwrap"):
                before = original.build_native_relay_tool_schemas(spec)
                after = corrected.build_native_relay_tool_schemas(spec)
                disabled = corrected.build_native_relay_tool_schemas(
                    self.spec(harness, []))
            self.assertEqual({row["name"] for row in after} -
                             {row["name"] for row in before}, names)
            self.assertEqual([row for row in after if row["name"] not in names], before)
            self.assertFalse(names & {row["name"] for row in disabled})
            self.assertFalse(any(row["name"].startswith("sys_os_") for row in after))
            self.assertTrue(all(corrected.should_dispatch_locally(n, spec) for n in names))
        self.assertEqual(original.build_native_relay_tool_schemas(None),
                         corrected.build_native_relay_tool_schemas(None))
        # No dispatch, policy, sandbox, or researcher implementation is changed.
        self.assertEqual(self.path.read_bytes().replace(web.NEW, web.OLD), self.original)

    def test_actual_search_read_and_fetch_dispatch(self):
        web.provision(self.root, "0.27.0")
        dispatch = self.module(self.path.read_bytes())
        spec = self.spec()
        for name, argument, backend in (
            ("search", {"query": "synthetic"}, "duckduckgo"),
            ("read", {"url": "https://example.test"}, "jina"),
        ):
            cls = f"omnigent.tools.builtins.web_{name}.Web{name.title()}Tool"
            with patch(cls) as tool:
                tool.return_value.invoke.return_value = "synthetic result"
                result = asyncio.run(getattr(dispatch, f"_execute_web_{name}_tool")(
                    argument, agent_spec=spec, conversation_id="parent"))
                self.assertEqual(result, "synthetic result")
                self.assertEqual(tool.call_args.kwargs["config"][f"{name}_provider"], backend)
                tool.return_value.invoke.assert_called_once()
        with patch.object(dispatch, "_execute_subagent_tool", new_callable=AsyncMock,
                          return_value="research result") as spawn:
            result = asyncio.run(dispatch._execute_web_fetch_tool(
                {"query": "synthetic"}, server_client=None, conversation_id="parent",
                agent_spec=spec, task_id="task"))
            self.assertEqual(result, "research result")
            self.assertEqual(spawn.call_args.args[0]["agent"], "__web_researcher")
            self.assertIs(spawn.call_args.kwargs["agent_spec"], spec)
        for harness in ("claude-native", "codex-native", "pi-native"):
            parent = self.spec(harness)
            with patch("omnigent.tools.builtins.web_fetch.shutil.which",
                       return_value="/usr/bin/bwrap"):
                child = build_researcher_spec(parent)
            self.assertEqual(child.executor.harness_kind, harness)
            self.assertIsNone(child.executor.model)
            self.assertIsNone(child.executor.auth)
            self.assertIsNone(child.os_env.sandbox)

    def test_actual_parent_selection_and_sandbox_inheritance(self):
        from omnigent.inner.datamodel import OSEnvSandboxSpec, OSEnvSpec

        dispatch = self.module(self.original.replace(web.OLD, web.NEW))
        for harness, model in (("claude-native", "claude-sonnet-4-5"),
                               ("codex-native", "gpt-5"),
                               ("pi-native", "kimi-k2")):
            parent = self.spec(harness)
            parent.os_env = OSEnvSpec(sandbox=OSEnvSandboxSpec(type="linux_bwrap"))
            child = build_researcher_spec(parent)
            self.assertIs(child.os_env.sandbox, parent.os_env.sandbox)
            self.assertIs(child.executor.auth, parent.executor.auth)
            response = SimpleNamespace(status_code=200, json=lambda model=model, harness=harness: {
                "model_override": model, "harness": harness})
            with patch.object(dispatch, "_get_session_metadata", new_callable=AsyncMock,
                              return_value=response), \
                    patch.object(dispatch, "_find_subagent_spec", return_value=child):
                inherited = asyncio.run(dispatch._inherited_parent_model(
                    server_client=None, conversation_id="parent",
                    sub_agent_name="__web_researcher", agent_spec=parent,
                    child_harness=harness))
            self.assertEqual(inherited, model)

    def test_integration_reused_environment_and_activation_fingerprint(self):
        user = (STEP / "user-run.sh").read_text()
        runner = (STEP / "run.sh").read_text()
        self.assertLess(user.index('fi\nafter="$(fingerprint)"'),
                        user.index('web_out="$('))
        self.assertIn('[[ "$web_out" == *"RESULT: changed"* ]] && changed=true', user)
        self.assertEqual(runner.count("provision_native_web.py"), 2)
        self.assertIn("picker|native-web", runner)


if __name__ == "__main__":
    unittest.main()
