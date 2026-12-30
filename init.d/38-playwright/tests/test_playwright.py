"""Offline production orchestration fixtures; no installation or namespaces."""

import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SOURCE = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "shared_playwright", SOURCE / "playwright.py"
)
pw = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pw)
PINS = {"cli": "1.66.1", "mcp": "0.0.88"}
ENGINES = {"cli": "1.66.1", "mcp": "1.67.0-alpha-2026-12-17"}
REVISIONS = {
    kind: {name: str(100 + i) for i, name in enumerate(pw.BROWSERS)} for kind in PINS
}


class PlaywrightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.geteuid() == 0:
            raise RuntimeError("offline suite must run as non-root")
        parent = Path.home() / ".tmpdir"
        if not parent.is_dir():
            raise RuntimeError("provisioned HOME/.tmpdir required")
        cls.scratch = Path(tempfile.mkdtemp(prefix="playwright-offline-", dir=parent))

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="case-", dir=self.scratch)) / "store"
        self.root.mkdir()
        self.runtime = self.root.parent / "runtimes"
        self.node = self.runtime / "node/v22.1.0/bin/node"
        self.node.parent.mkdir(parents=True)
        self.node.write_text("synthetic node")
        self.record = {
            "schema": 1,
            "request": "22",
            "version": "22.1.0",
            "node_bin": str(self.node.parent),
        }
        self.commands = []
        self.failure_token = None
        self.patches = [
            mock.patch.object(pw, "ROOT", self.root),
            mock.patch.object(pw, "RUNTIMES", self.runtime),
            mock.patch.object(pw, "check", side_effect=lambda path, **_kwargs: path),
            mock.patch.object(pw, "host_platform", return_value="ubuntu24.04-x64"),
            mock.patch.object(pw.os, "geteuid", return_value=0),
            mock.patch.object(pw.runtime, "validate_record", return_value=self.record),
            mock.patch.object(
                pw.runtime, "_validate_data", side_effect=lambda *_args: self.record
            ),
            mock.patch.object(
                pw.runtime, "validate_path", side_effect=lambda path, *_args: path
            ),
            mock.patch.object(
                pw.runtime, "component_lock", return_value=contextlib.nullcontext()
            ),
            mock.patch.object(pw, "execute", side_effect=self.execute),
            mock.patch.object(
                pw,
                "registry_package",
                side_effect=lambda _node, _npm, _env, name, request: {
                    "name": name,
                    "version": PINS["cli" if name == "@playwright/test" else "mcp"]
                    if request == "latest"
                    else request,
                },
            ),
            mock.patch.object(pw, "verify_install"),
        ]
        self.actual_atomic = pw.atomic
        self.patches.append(mock.patch.object(pw, "atomic", side_effect=self.atomic))
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)

    def atomic(self, path, content, mode=0o644):
        if path.parent == Path("/usr/local/bin"):
            path = self.root / path.name
        self.actual_atomic(path, content, mode)

    def execute(self, args, env, capture=False):
        args = [str(arg) for arg in args]
        self.commands.append((args, dict(env)))
        if self.failure_token and self.failure_token in args:
            raise subprocess.CalledProcessError(1, args)
        if "install" in args and "--prefix" in args:
            release = Path(args[args.index("--prefix") + 1])
            kind = "mcp" if args[-1].startswith("@playwright/mcp@") else "cli"
            package = (
                release
                / "node_modules"
                / ("@playwright/mcp" if kind == "mcp" else "@playwright/test")
            )
            package.mkdir(parents=True)
            (package / "package.json").write_text(
                json.dumps(
                    {"name": pw.PACKAGES[kind], "version": args[-1].rsplit("@", 1)[1]}
                )
            )
            (package / "cli.js").write_text("synthetic entrypoint")
            core = release / "node_modules/playwright-core"
            core.mkdir()
            (core / "package.json").write_text(
                json.dumps({"name": "playwright-core", "version": ENGINES[kind]})
            )
            (core / "browsers.json").write_text(
                json.dumps(
                    {
                        "browsers": [
                            {"name": name, "revision": version}
                            for name, version in REVISIONS[kind].items()
                        ]
                    }
                )
            )
            (core / "cli.js").write_text("synthetic engine")
            for name in pw.BROWSERS:
                binary = (
                    release
                    / "browsers"
                    / f"{name}-{REVISIONS[kind][name]}"
                    / "executable"
                )
                binary.parent.mkdir()
                binary.write_text("synthetic browser")
                binary.chmod(0o755)
        if capture and "require.resolve" in args[2]:
            modules = next(
                parent
                for parent in Path(args[-1]).parents
                if parent.name == "node_modules"
            )
            return str(modules / "playwright-core/package.json") + "\n"
        if capture and "executablePath" in args[2]:
            release = Path(args[-1]).parent.parent
            kind = "mcp" if release.name.startswith("mcp-") else "cli"
            return json.dumps(
                {
                    name: str(
                        release
                        / "browsers"
                        / f"{name}-{REVISIONS[kind][name]}"
                        / "executable"
                    )
                    for name in pw.BROWSERS
                }
            )
        return ""

    def apply(self):
        pw.apply("1.66.1", "0.0.88")
        return json.loads((self.root / "selection.json").read_text())

    def test_integrated_install_and_unchanged_rerun(self):
        record = self.apply()
        self.assertNotEqual(record["cli"]["release"], record["mcp"]["release"])
        self.assertEqual(record["node"], self.record)
        self.assertEqual(record["cli"]["engine"], "1.66.1")
        self.assertEqual(set(record["mcp"]["executables"]), set(pw.BROWSERS))
        selection = self.root / "selection.json"
        identity = selection.stat().st_ino
        count = len(self.commands)
        self.assertEqual(self.apply(), record)
        self.assertEqual(selection.stat().st_ino, identity)
        later = self.commands[count:]
        self.assertFalse(any("--prefix" in args for args, _ in later))
        self.assertEqual(sum("install-deps" in args for args, _ in later), 2)
        self.assertEqual(sum("bubblewrap" in args for args, _ in later), 2)
        self.assertTrue((self.root / "bootstrap-playwright-mcp").is_file())
        wrapper = self.root / "bootstrap-playwright-mcp-http"
        self.assertEqual(stat.S_IMODE(wrapper.stat().st_mode), 0o755)
        self.assertEqual(
            wrapper.read_text(),
            "#!/usr/bin/env bash\n# bootstrap-owned shared Playwright\n"
            "set -euo pipefail\n"
            f'exec /usr/bin/python3 -I {self.root}/dispatch.py mcp-http "$@"\n',
        )
        self.assertEqual(
            record["launcher"]["sha256"]["playwright.py"],
            hashlib.sha256((SOURCE / "playwright.py").read_bytes()).hexdigest(),
        )

    def test_install_commands_are_exact_gc_disabled_and_scrubbed(self):
        self.apply()
        self.assertEqual(
            len([args for args, _ in self.commands if "--prefix" in args]), 2
        )
        for args, env in self.commands:
            self.assertEqual(env["PLAYWRIGHT_SKIP_BROWSER_GC"], "1")
            self.assertNotIn("BOOTSTRAP_PASSWORD", env)
            self.assertNotIn("NODE_OPTIONS", env)
            if "--no-remove" in args:
                self.assertEqual(args[-3:], list(pw.BROWSERS))
        self.assertEqual(pw.runtime.validate_record.call_args.args[1], "node")

    def test_missing_node_has_step_25_guidance(self):
        pw.runtime.validate_record.side_effect = ValueError("missing")
        with self.assertRaisesRegex(ValueError, "25-node-runtime"):
            self.apply()
        self.assertFalse(self.commands)

    def test_node_below_minimum_refuses_before_install(self):
        self.record["version"] = "18.0.0"
        with self.assertRaisesRegex(ValueError, ">=20"):
            self.apply()
        self.assertFalse(self.commands)

    def test_invalid_pins_refuse(self):
        for pins in [
            ("1.66.1-alpha", "0.0.88"),
            ("1.66", "0.0.88"),
            ("", "0.0.89"),
            ("01.70.2", "0.0.88"),
            ("1.71.0-alpha..1", "0.0.88"),
            ("1.71.0-01", "0.0.88"),
        ]:
            with (
                self.subTest(pins=pins),
                self.assertRaisesRegex(ValueError, "exact pins"),
            ):
                pw.apply(*pins)
        self.assertFalse(self.commands)

    def test_missing_and_latest_pins_resolve_stable(self):
        pw.apply()
        record = pw.selection()
        self.assertEqual(record["cli"]["version"], PINS["cli"])
        self.assertEqual(record["mcp"]["version"], PINS["mcp"])
        self.assertTrue(
            any(
                call.args[-1] == "latest" for call in pw.registry_package.call_args_list
            )
        )

    def test_other_exact_pins_are_honored(self):
        pw.apply("1.70.2", "0.0.99")
        record = pw.selection()
        self.assertEqual(record["cli"]["version"], "1.70.2")
        self.assertEqual(record["mcp"]["version"], "0.0.99")

    def test_prerelease_latest_and_registry_failure_never_install(self):
        for value in (
            {"name": "@playwright/test", "version": "1.70.0-alpha"},
            ValueError("registry unavailable"),
        ):
            pw.registry_package.side_effect = (
                value if isinstance(value, Exception) else None
            )
            pw.registry_package.return_value = value
            with self.assertRaises(ValueError):
                pw.apply()
            self.assertFalse(self.commands)
            self.assertFalse((self.root / "selection.json").exists())

    def test_install_failure_never_publishes(self):
        self.failure_token = "--no-remove"
        with self.assertRaises(subprocess.CalledProcessError):
            self.apply()
        self.assertFalse((self.root / "selection.json").exists())
        self.failure_token = None
        self.apply()
        self.assertEqual(len(list((self.root / "releases").glob(".interrupted-*"))), 1)

    def test_completion_publication_interruption_rebuilds(self):
        actual = self.atomic

        def interrupted(path, content, mode=0o644):
            if path.name == ".complete":
                raise OSError("completion publication interrupted")
            return actual(path, content, mode)

        with (
            mock.patch.object(pw, "atomic", side_effect=interrupted),
            self.assertRaisesRegex(OSError, "publication interrupted"),
        ):
            self.apply()
        self.assertFalse((self.root / "selection.json").exists())
        self.apply()
        self.assertEqual(len(list((self.root / "releases").glob(".interrupted-*"))), 1)

    def test_exact_unchanged_reuse_never_queries_registry(self):
        original = self.apply()
        pw.registry_package.reset_mock()
        pw.registry_package.side_effect = ValueError("offline registry")
        self.assertEqual(self.apply(), original)
        pw.registry_package.assert_not_called()

    def test_legacy_completion_and_floating_still_require_registry(self):
        original = self.apply()
        for kind in ("cli", "mcp"):
            (Path(original[kind]["release"]) / ".complete").write_text("1\n")
        pw.registry_package.side_effect = ValueError("offline registry")
        with self.assertRaisesRegex(ValueError, "offline registry"):
            self.apply()
        with self.assertRaisesRegex(ValueError, "offline registry"):
            pw.apply()

    def test_tampered_legacy_offline_never_executes_installed_code(self):
        original = self.apply()
        release = Path(original["cli"]["release"])
        (release / ".complete").write_text("1\n")
        (Path(original["cli"]["core"]) / "index.js").write_text("tampered JS")
        self.commands.clear()
        pw.registry_package.side_effect = ValueError("offline registry")
        with self.assertRaisesRegex(ValueError, "legacy release"):
            pw.selection()
        self.assertFalse(self.commands)
        with self.assertRaisesRegex(ValueError, "offline registry"):
            self.apply()
        self.assertFalse(self.commands)

    def test_legacy_registry_integrity_failure_precedes_engine_probe(self):
        original = self.apply()
        (Path(original["cli"]["release"]) / ".complete").write_text("1\n")
        self.commands.clear()
        pw.verify_install.side_effect = ValueError("registry integrity mismatch")
        with self.assertRaisesRegex(ValueError, "integrity mismatch"):
            self.apply()
        self.assertFalse(self.commands)

    def test_legacy_apply_migrates_only_after_registry_verification(self):
        original = self.apply()
        release = Path(original["cli"]["release"])
        (release / ".complete").write_text("1\n")
        self.commands.clear()

        def verified(*_args):
            self.assertFalse(self.commands)

        pw.verify_install.side_effect = verified
        self.assertEqual(self.apply(), original)
        self.assertIsNotNone(pw.completion(release))
        self.assertEqual(pw.selection(), original)

    def test_immutable_link_into_apply_home_refuses_before_code(self):
        original = self.apply()
        release = Path(original["cli"]["release"])
        target = release / "apply-home/module.js"
        target.write_text("synthetic JS")
        link = Path(original["cli"]["core"]) / "module.js"
        link.symlink_to(target)
        with self.assertRaisesRegex(ValueError, "excluded content"):
            pw.release_hashes(release)
        target.write_text("changed JS")
        self.commands.clear()
        with self.assertRaisesRegex(ValueError, "excluded content"):
            self.apply()
        self.assertFalse(self.commands)

    def test_valid_internal_link_fingerprints_target_and_reuses(self):
        original = self.apply()
        release = Path(original["cli"]["release"])
        core = Path(original["cli"]["core"])
        (core / "internal.js").symlink_to("cli.js")
        receipt = json.loads((release / ".complete").read_text())
        receipt["hashes"] = pw.release_hashes(release)
        (release / ".complete").write_text(json.dumps(receipt))
        pw.registry_package.side_effect = ValueError("offline registry")
        self.assertEqual(self.apply(), original)
        (core / "cli.js").write_text("changed target")
        self.commands.clear()
        with self.assertRaisesRegex(ValueError, "integrity mismatch"):
            self.apply()
        self.assertFalse(self.commands)

    def test_rerun_dependency_failure_preserves_selection(self):
        self.apply()
        old = (self.root / "selection.json").read_bytes()
        self.failure_token = "install-deps"
        with self.assertRaises(subprocess.CalledProcessError):
            self.apply()
        self.assertEqual((self.root / "selection.json").read_bytes(), old)
        self.failure_token = None
        self.apply()

    def test_foreign_partial_metadata_refuses_before_execution(self):
        self.failure_token = "--no-remove"
        with self.assertRaises(subprocess.CalledProcessError):
            self.apply()
        self.commands.clear()
        release = next((self.root / "releases").glob("cli-*"))
        original_check = pw.check.side_effect

        def refuse(path, **kwargs):
            if path == release:
                raise ValueError("foreign, linked or writable path")
            return original_check(path, **kwargs)

        pw.check.side_effect = refuse
        with self.assertRaisesRegex(ValueError, "foreign, linked or writable"):
            self.apply()
        self.assertFalse(self.commands)

    def test_completion_tamper_refuses_before_any_code(self):
        original = self.apply()
        (
            Path(original["cli"]["release"]) / "node_modules/playwright-core/cli.js"
        ).write_text("tamper")
        self.commands.clear()
        with self.assertRaisesRegex(ValueError, "integrity mismatch"):
            self.apply()
        self.assertFalse(self.commands)

    def test_unmarked_partial_refuses_without_execution(self):
        release = self.root / "releases/cli-1.66.1-node-22.1.0-ubuntu24.04-x64"
        release.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "authentic provenance"):
            self.apply()
        self.assertFalse(self.commands)

    def test_partial_wrong_identity_refuses(self):
        self.failure_token = "--no-remove"
        with self.assertRaises(subprocess.CalledProcessError):
            self.apply()
        release = next((self.root / "releases").glob("cli-*"))
        (release / ".intent").write_text("{}")
        self.commands.clear()
        with self.assertRaisesRegex(ValueError, "authentic provenance"):
            self.apply()
        self.assertFalse(self.commands)

    def test_failed_new_node_install_retains_selection(self):
        original = self.apply()
        old = (self.root / "selection.json").read_bytes()
        self.record = dict(
            self.record,
            version="24.0.0",
            node_bin=str(self.runtime / "node/v24.0.0/bin"),
        )
        pw.runtime.validate_record.return_value = self.record
        self.failure_token = "--no-remove"
        with self.assertRaises(subprocess.CalledProcessError):
            self.apply()
        self.assertEqual((self.root / "selection.json").read_bytes(), old)
        self.assertTrue(Path(original["cli"]["release"]).exists())
        self.failure_token = None
        recovered = self.apply()
        self.assertEqual(recovered["node"], self.record)
        self.assertTrue(Path(original["cli"]["release"]).exists())

    def test_package_engine_revision_tampering_refuses(self):
        record = self.apply()
        core = Path(record["mcp"]["core"])
        (core / "package.json").write_text('{"version":"1.66.1"}')
        with self.assertRaisesRegex(ValueError, "integrity mismatch"):
            pw.selection()

    def test_retained_node_does_not_follow_new_record(self):
        record = self.apply()
        pw.runtime.validate_record.return_value = {"version": "99.0.0"}
        pw.runtime.validate_record.reset_mock()
        self.assertEqual(pw.selection()["node"], record["node"])
        pw.runtime.validate_record.assert_not_called()
        self.assertEqual(pw.runtime._validate_data.call_args.args[2], record["node"])

    def test_launcher_tamper_refuses(self):
        record = self.apply()
        (Path(record["launcher"]["root"]) / "smoke.cjs").write_text("foreign")
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            pw.selection()

    def test_mcp_bwrap_contract_all_browsers(self):
        record = self.apply()
        with (
            mock.patch.object(
                pw,
                "system_mounts",
                return_value=[
                    ("/usr/lib/x86_64-linux-gnu", "/usr/lib/x86_64-linux-gnu")
                ],
            ),
            mock.patch.object(
                Path, "stat", return_value=SimpleNamespace(st_mode=0o755)
            ),
        ):
            for browser in pw.BROWSERS:
                command = pw.sandbox_command(record, "mcp", browser, 17)
                self.assertIn("--clearenv", command)
                self.assertIn("--unshare-user", command)
                self.assertIn("--unshare-pid", command)
                self.assertNotIn("--unshare-net", command)
                self.assertNotIn("--disable-userns", command)
                self.assertNotIn("--no-sandbox", command)
                self.assertNotIn("--bind", command)
                self.assertNotIn(str(Path.home()), command)
                self.assertNotIn(str(Path.cwd()), command)
                self.assertNotIn("--ro-bind", command[-4:])
                self.assertEqual(command[-2:], ["--config", "/mcp.json"])
                self.assertIn("--ro-bind-data", command)

    def test_missing_bwrap_and_bad_selectors_fail_closed(self):
        record = self.apply()
        with self.assertRaisesRegex(ValueError, "invalid browser"):
            pw.sandbox_command(record, "mcp", "chrome", 17)
        pw.check.side_effect = FileNotFoundError("bwrap")
        with self.assertRaises(FileNotFoundError):
            pw.sandbox_command(record, "mcp", "chromium", 17)

    def test_consumer_argument_and_root_refusals(self):
        with self.assertRaisesRegex(ValueError, "non-root"):
            pw.launch("mcp", [])
        record = self.apply()
        with (
            mock.patch.object(pw.os, "geteuid", return_value=1001),
            mock.patch.object(pw, "selection", return_value=record),
        ):
            for args in [
                ["--port", "8080"],
                ["--config", "/private"],
                ["--no-sandbox"],
                ["chrome"],
            ]:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    pw.launch("mcp", args)
            for args in [["install"], ["uninstall"]]:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    pw.launch("cli", args)

    def test_owned_mcp_config_and_fd_environment_scrubbing(self):
        record = self.apply()
        captured = {}

        def command(_record, _kind, browser, fd):
            captured.update(json.loads(os.read(fd, 65536)))
            self.assertEqual(browser, "firefox")
            return ["/synthetic/bwrap"]

        with (
            mock.patch.object(pw.os, "geteuid", return_value=1001),
            mock.patch.object(pw, "selection", return_value=record),
            mock.patch.object(pw, "sandbox_command", side_effect=command),
            mock.patch.object(
                pw.subprocess, "run", return_value=SimpleNamespace(returncode=42)
            ) as run,
        ):
            self.assertEqual(pw.launch("mcp", ["firefox"]), 42)
        self.assertTrue(captured["browser"]["isolated"])
        self.assertTrue(captured["browser"]["launchOptions"]["chromiumSandbox"])
        self.assertFalse(captured["webmcp"])
        self.assertTrue(captured["ignoreRoots"])
        self.assertEqual(captured["capabilities"], [])
        self.assertNotIn("server", captured)
        self.assertEqual(run.call_args.kwargs["env"], {})
        self.assertTrue(run.call_args.kwargs["close_fds"])
        self.assertEqual(len(run.call_args.kwargs["pass_fds"]), 1)

    def test_http_endpoint_refusals_before_selection(self):
        with self.assertRaisesRegex(ValueError, "non-root"):
            pw.launch("mcp-http", ["172.20.0.1", "8931"])
        with (
            mock.patch.object(pw.os, "geteuid", return_value=1001),
            mock.patch.object(pw, "selection") as selection,
            mock.patch.object(pw.subprocess, "run") as run,
        ):
            for arguments in (
                [],
                ["--version"],
                ["172.20.0.1"],
                ["172.20.0.1", "8932"],
                ["172.20.0.1", "08931"],
                ["172.20.0.1", "8931", "chromium"],
                ["--host", "172.20.0.1", "--port", "8931"],
                ["172.20.0.1", "8931", "--config", "/caller.json"],
            ):
                with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                    pw.launch("mcp-http", arguments)
            for gateway in (
                "0.0.0.0",
                "127.0.0.1",
                "8.8.8.8",
                "169.254.1.1",
                "100.64.0.1",
                "224.0.0.1",
                "255.255.255.255",
                "192.0.0.1",
                "198.18.0.1",
                "172.15.0.1",
                "172.32.0.1",
                "::1",
                "::",
                "::ffff:172.20.0.1",
                "localhost",
                "172.020.0.1",
                "172.20.0",
                "172.20.0.1/16",
                "172.20.0.1:8931",
                " 172.20.0.1",
                "--config",
            ):
                with self.subTest(gateway=gateway), self.assertRaises(ValueError):
                    pw.launch("mcp-http", [gateway, "8931"])
            selection.assert_not_called()
            run.assert_not_called()

    def test_http_owned_config_and_exact_stdio_sandbox_closure(self):
        record = self.apply()
        sandbox_command = pw.sandbox_command
        captured = {}

        def command(actual_record, kind, browser, fd):
            self.assertIs(actual_record, record)
            self.assertEqual(kind, "mcp-http")
            self.assertEqual(browser, "chromium")
            captured.clear()
            captured.update(json.loads(os.read(fd, 65536)))
            self.assertEqual(
                fcntl.fcntl(fd, fcntl.F_GET_SEALS),
                fcntl.F_SEAL_WRITE
                | fcntl.F_SEAL_GROW
                | fcntl.F_SEAL_SHRINK
                | fcntl.F_SEAL_SEAL,
            )
            with self.assertRaises(OSError):
                os.write(fd, b"caller override")
            os.lseek(fd, 0, os.SEEK_SET)
            http = sandbox_command(record, kind, browser, fd)
            self.assertEqual(http, sandbox_command(record, "mcp", browser, fd))
            self.assertEqual(
                http[http.index("--ro-bind-data") :],
                [
                    "--ro-bind-data",
                    str(fd),
                    "/mcp.json",
                    "--",
                    str(self.node),
                    record["mcp"]["entrypoint"],
                    "--config",
                    "/mcp.json",
                ],
            )
            return http

        with (
            mock.patch.object(pw.os, "geteuid", return_value=1001),
            mock.patch.object(pw, "selection", return_value=record),
            mock.patch.object(pw, "system_mounts", return_value=[]),
            mock.patch.object(
                Path, "stat", return_value=SimpleNamespace(st_mode=0o755)
            ),
            mock.patch.object(pw, "sandbox_command", side_effect=command),
            mock.patch.dict(os.environ, {"NODE_OPTIONS": "caller", "TOKEN": "caller"}),
            mock.patch.object(
                pw.subprocess, "run", return_value=SimpleNamespace(returncode=42)
            ) as run,
        ):
            for gateway in ("10.0.0.1", "172.20.0.1", "192.168.10.1"):
                with self.subTest(gateway=gateway):
                    self.assertEqual(pw.launch("mcp-http", [gateway, "8931"]), 42)
                    self.assertEqual(
                        captured["server"],
                        {
                            "host": gateway,
                            "port": 8931,
                            "allowedHosts": [f"{gateway}:8931"],
                        },
                    )
                    self.assertEqual(
                        run.call_args.kwargs,
                        {
                            "check": False,
                            "env": {},
                            "close_fds": True,
                            "pass_fds": run.call_args.kwargs["pass_fds"],
                        },
                    )
                    passed = run.call_args.kwargs["pass_fds"]
                    self.assertEqual(len(passed), 1)
                    with self.assertRaises(OSError):
                        os.fstat(passed[0])
        self.assertEqual(
            captured["browser"],
            {
                "browserName": "chromium",
                "isolated": True,
                "launchOptions": {
                    "headless": True,
                    "chromiumSandbox": True,
                    "executablePath": record["mcp"]["executables"]["chromium"],
                },
            },
        )
        self.assertFalse(captured["webmcp"])
        self.assertEqual(
            set(captured),
            {
                "browser",
                "webmcp",
                "ignoreRoots",
                "capabilities",
                "outputDir",
                "imageResponses",
                "server",
            },
        )
        with self.assertRaisesRegex(ValueError, "HTTP requires Chromium"):
            sandbox_command(record, "mcp-http", "firefox", 17)

    def test_versions_and_main_http_kind_dispatch(self):
        record = self.apply()
        with (
            mock.patch.object(pw.os, "geteuid", return_value=1001),
            mock.patch.object(pw, "selection", return_value=record),
            mock.patch("builtins.print") as output,
        ):
            for kind in ("cli", "mcp"):
                self.assertEqual(pw.launch(kind, ["--version"]), 0)
                output.assert_called_with(record[kind]["version"])
        with (
            mock.patch.object(
                pw.sys, "argv", ["playwright.py", "mcp-http", "10.0.0.1", "8931"]
            ),
            mock.patch.object(pw, "launch", return_value=42) as launch,
        ):
            self.assertEqual(pw.main(), 42)
            launch.assert_called_once_with("mcp-http", ["10.0.0.1", "8931"])

    def test_static_run_gate_order(self):
        source = (SOURCE / "run.sh").read_text()
        expected = [
            'validate_capabilities "$_DEFAULT_CONF"',
            "load_conf",
            'validate_playwright_versions "$_DEFAULT_CONF"',
            'step_requires_caps "$STEP_DIR"',
        ]
        offsets = [source.index(item) for item in expected]
        self.assertEqual(offsets, sorted(offsets))
        self.assertEqual((SOURCE / ".requires").read_text(), "playwright\n")

    def test_native_cli_is_separate_from_confined_mcp(self):
        record = self.apply()
        with (
            mock.patch.object(pw.os, "geteuid", return_value=os.getuid()),
            mock.patch.object(pw, "selection", return_value=record),
            mock.patch.object(
                pw.subprocess, "run", return_value=SimpleNamespace(returncode=0)
            ) as run,
        ):
            self.assertEqual(pw.launch("cli", ["test", "--list"]), 0)
        self.assertEqual(run.call_args.args[0][1], record["cli"]["entrypoint"])
        self.assertEqual(run.call_args.args[0][-2:], ["test", "--list"])
        self.assertNotIn("NODE_OPTIONS", run.call_args.kwargs["env"])
        self.assertEqual(
            run.call_args.kwargs["env"]["PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD"], "1"
        )
        self.assertNotIn("/usr/bin/bwrap", run.call_args.args[0])

    def test_failed_final_publication_preserves_previous_selection(self):
        record = self.apply()
        old = (self.root / "selection.json").read_bytes()
        replacement = dict(self.record, request="latest")
        pw.runtime.validate_record.return_value = replacement
        actual = self.atomic

        def failing(path, content, mode=0o644):
            if path.name == "selection.json":
                raise OSError("synthetic publication interruption")
            return actual(path, content, mode)

        with (
            mock.patch.object(pw, "atomic", side_effect=failing),
            self.assertRaisesRegex(OSError, "publication interruption"),
        ):
            self.apply()
        self.assertEqual((self.root / "selection.json").read_bytes(), old)
        self.assertTrue(Path(record["cli"]["release"]).is_dir())

    def test_production_shell_gating_with_non_root_fixture(self):
        fixture = self.root.parent / "bootstrap"
        step = fixture / "init.d/38-playwright"
        library = fixture / "init.d/lib"
        step.mkdir(parents=True)
        library.mkdir()
        for filename in ("run.sh", ".requires", "playwright.py"):
            shutil.copyfile(SOURCE / filename, step / filename)
        shutil.copyfile(SOURCE.parent / "lib/conf.sh", library / "conf.sh")
        shutil.copyfile(SOURCE.parent / "lib/runtime.py", library / "runtime.py")
        shutil.copyfile(
            SOURCE.parents[1] / "example.bootstrap.conf.yml",
            fixture / "example.bootstrap.conf.yml",
        )
        # Only the fixture's root guard is neutralized; production apply still
        # refuses the actual non-root process before any package command.
        (library / "common.sh").write_text("# synthetic offline root guard\n:\n")
        config = fixture / "bootstrap.conf.yml"
        for capability in ("  playwright: false\n", "", "  playwright: true\n"):
            config.write_text(
                "capabilities:\n"
                + capability
                + 'versions:\n  playwright: "1.66.1"\n  playwright_mcp: "0.0.88"\n'
            )
            result = subprocess.run(
                ["/usr/bin/bash", str(step / "run.sh")],
                env={"PATH": "/usr/bin:/bin", "BOOTSTRAP_CONFIG_FILE": str(config)},
                capture_output=True,
                text=True,
                check=False,
            )
            if "true" in capability:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("operator root invocation", result.stderr)
            else:
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Skipping shared Playwright", result.stdout)
        for pin in ('"1.66.1-alpha"', '"1.66"'):
            config.write_text(
                "capabilities:\n  playwright: true\nversions:\n  playwright: "
                + pin
                + '\n  playwright_mcp: "0.0.88"\n'
            )
            result = subprocess.run(
                ["/usr/bin/bash", str(step / "run.sh")],
                env={"PATH": "/usr/bin:/bin", "BOOTSTRAP_CONFIG_FILE": str(config)},
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("operator root invocation", result.stderr)


class MetadataTests(unittest.TestCase):
    def test_strict_semver_identities(self):
        for version in (
            "01.70.2",
            "1.071.0",
            "1.71.00",
            "1.71.0-alpha..1",
            "1.71.0-01",
            "1.71.0-",
            "1.71.0+",
            "1.71.0+build..1",
        ):
            with self.subTest(version=version):
                self.assertFalse(pw.valid_version(version))
        for version in (
            "1.71.0",
            "0.0.88",
            "1.67.0-alpha-2026-12-17",
            "1.71.0-alpha.0",
            "1.71.0+build.01",
        ):
            with self.subTest(version=version):
                self.assertTrue(pw.valid_version(version))
        self.assertFalse(pw.valid_version("1.67.0-alpha-2026-12-17", stable=True))

    def test_both_success_and_failure_streams_are_screened(self):
        stdout = "installed successfully\nAuthorization: Bearer synthetic-auth\nCookie: session=synthetic-cookie; other=hidden\n"
        stderr = "useful diagnostic\nProxy-Authorization: Basic synthetic-proxy\nSet-Cookie: session=synthetic-set-cookie\nX-Api-Key: synthetic-api\n"
        for capture in (False, True):
            with (
                mock.patch.object(
                    pw.subprocess,
                    "run",
                    return_value=SimpleNamespace(stdout=stdout, stderr=stderr),
                ) as run,
                mock.patch("builtins.print") as output,
            ):
                result = pw.execute(["/node", "install"], {}, capture)
                self.assertTrue(run.call_args.kwargs["capture_output"])
                rendered = " ".join(str(call.args[0]) for call in output.call_args_list)
                self.assertIn("useful diagnostic", rendered)
                if not capture:
                    self.assertIn("installed successfully", rendered)
                    self.assertEqual(result, "")
                else:
                    self.assertEqual(result, stdout)
                self.assertNotIn("synthetic-", rendered)
            error = subprocess.CalledProcessError(
                42, ["/node"], output=stdout, stderr=stderr
            )
            with (
                mock.patch.object(pw.subprocess, "run", side_effect=error),
                self.assertRaises(ValueError) as raised,
            ):
                pw.execute(["/node", "install"], {}, capture)
            self.assertIn("installed successfully", str(raised.exception))
            self.assertIn("useful diagnostic", str(raised.exception))
            self.assertNotIn("synthetic-", str(raised.exception))

    def test_registry_index_errors_and_prerelease_only_refuse(self):
        for versions in (
            [],
            ["1.71.0-alpha"],
            ["garbage"],
            {},
            ["1.70.2", None],
            ["01.70.2"],
            ["1.71.0-alpha..1"],
            ["1.71.0-01"],
        ):
            with (
                mock.patch.object(pw, "execute", return_value=json.dumps(versions)),
                self.assertRaisesRegex(ValueError, "official registry"),
            ):
                pw.registry_package(
                    Path("/node"), Path("/npm"), {}, "@playwright/test", "latest"
                )
        with (
            mock.patch.object(
                pw, "execute", side_effect=ValueError("registry unavailable")
            ),
            self.assertRaisesRegex(
                ValueError, "official registry.*registry unavailable"
            ),
        ):
            pw.registry_package(
                Path("/node"), Path("/npm"), {}, "@playwright/test", "latest"
            )

    def test_production_integrity_lock_validation(self):
        release = Path(
            tempfile.mkdtemp(
                prefix="playwright-integrity-", dir=Path.home() / ".tmpdir"
            )
        )
        package = release / "node_modules/@playwright/test"
        package.mkdir(parents=True)
        data = {
            "name": "@playwright/test",
            "version": "1.70.2",
            "engines": {"node": ">=20"},
            "dist": {
                "integrity": "sha512-" + "A" * 86 + "==",
                "tarball": "https://registry.npmjs.org/test.tgz",
            },
        }
        (package / "package.json").write_text(json.dumps(data))
        entry = {
            "version": data["version"],
            "integrity": data["dist"]["integrity"],
            "resolved": data["dist"]["tarball"],
        }
        lock = release / "package-lock.json"
        lock.write_text(
            json.dumps({"packages": {"": {}, "node_modules/@playwright/test": entry}})
        )
        with mock.patch.object(pw, "registry_package", return_value=data):
            pw.verify_install(release, Path("/node"), Path("/npm"), {}, data)
            for field in ("integrity", "resolved", "version"):
                lock.write_text(
                    json.dumps(
                        {
                            "packages": {
                                "node_modules/@playwright/test": entry
                                | {field: "foreign"}
                            }
                        }
                    )
                )
                with self.subTest(field=field), self.assertRaises(ValueError):
                    pw.verify_install(release, Path("/node"), Path("/npm"), {}, data)

    def test_official_registry_identity_integrity_and_stable_tag(self):
        data = {
            "name": "@playwright/test",
            "version": "1.70.2",
            "dist": {
                "integrity": "sha512-" + "A" * 86 + "==",
                "tarball": "https://registry.npmjs.org/@playwright/test/-/test-1.70.2.tgz",
            },
        }
        with mock.patch.object(
            pw,
            "execute",
            side_effect=[
                json.dumps(["1.69.0", "1.71.0-alpha", "1.70.2"]),
                json.dumps(data),
            ],
        ) as execute:
            self.assertEqual(
                pw.registry_package(
                    Path("/node"), Path("/npm"), {}, data["name"], "latest"
                ),
                data,
            )
            self.assertIn("@playwright/test@1.70.2", execute.call_args.args[0])
        for change in (
            {"name": "foreign"},
            {"version": "garbage"},
            {"dist": {}},
            {
                "dist": {
                    "integrity": "sha512-bad",
                    "tarball": "https://registry.npmjs.org/file",
                }
            },
        ):
            with (
                mock.patch.object(
                    pw,
                    "execute",
                    side_effect=[json.dumps(["1.70.2"]), json.dumps(data | change)],
                ),
                self.assertRaisesRegex(ValueError, "official registry"),
            ):
                pw.registry_package(
                    Path("/node"), Path("/npm"), {}, data["name"], "latest"
                )

    def test_captured_failure_is_contextual_and_sanitized(self):
        error = subprocess.CalledProcessError(
            42,
            ["/node"],
            stderr="registry unavailable token=synthetic-secret https://user:pass@example.net/x",
        )
        with (
            mock.patch.object(pw.subprocess, "run", side_effect=error),
            self.assertRaises(ValueError) as raised,
        ):
            pw.execute(["/node"], {}, True)
        self.assertIn("status 42", str(raised.exception))
        self.assertIn("registry unavailable", str(raised.exception))
        self.assertNotIn("synthetic-secret", str(raised.exception))
        self.assertNotIn("user:pass", str(raised.exception))

    def test_system_mounts_bind_only_resolved_dns_file(self):
        directory = Path("/run/systemd/resolve")
        for name in ("resolv.conf", "stub-resolv.conf"):
            source = directory / name
            entries = {
                directory: SimpleNamespace(
                    st_uid=990, st_mode=stat.S_IFDIR | 0o755, st_nlink=2
                ),
                source: SimpleNamespace(
                    st_uid=990, st_mode=stat.S_IFREG | 0o644, st_nlink=1
                ),
            }
            with (
                self.subTest(name=name),
                mock.patch.object(pw.platform, "machine", return_value="x86_64"),
                mock.patch.object(
                    pw.pwd, "getpwnam", return_value=SimpleNamespace(pw_uid=990)
                ),
                mock.patch.object(
                    Path,
                    "exists",
                    autospec=True,
                    side_effect=lambda p: p == Path("/etc/resolv.conf"),
                ),
                mock.patch.object(Path, "resolve", autospec=True, return_value=source),
                mock.patch.object(
                    Path,
                    "is_dir",
                    autospec=True,
                    side_effect=lambda p: p == Path("/usr/lib/x86_64-linux-gnu"),
                ),
                mock.patch.object(
                    Path,
                    "lstat",
                    autospec=True,
                    side_effect=lambda p, entries=entries: entries[p],
                ),
                mock.patch.object(pw, "check") as root_check,
            ):
                self.assertEqual(
                    pw.system_mounts(), [(str(source), "/etc/resolv.conf")]
                )
                root_check.assert_called_once_with(directory.parent)

    def test_systemd_resolver_exact_service_owned_data(self):
        directory = Path("/run/systemd/resolve")
        entries = {
            directory: SimpleNamespace(
                st_uid=990, st_mode=stat.S_IFDIR | 0o755, st_nlink=2
            ),
        }
        with (
            mock.patch.object(
                pw.pwd, "getpwnam", return_value=SimpleNamespace(pw_uid=990)
            ),
            mock.patch.object(
                Path, "lstat", autospec=True, side_effect=lambda p: entries[p]
            ),
            mock.patch.object(pw, "check") as root_check,
        ):
            for name in ("resolv.conf", "stub-resolv.conf"):
                source = directory / name
                for uid in (0, 990):
                    entries[source] = SimpleNamespace(
                        st_uid=uid, st_mode=stat.S_IFREG | 0o644, st_nlink=1
                    )
                    entries[directory].st_uid = uid
                    with self.subTest(name=name, uid=uid):
                        self.assertEqual(pw.check_resolver(source), source)
                        root_check.assert_called_with(directory.parent)
            for foreign in (
                Path("/home/synthetic/resolv.conf"),
                directory / "other.conf",
            ):
                pw.check_resolver(foreign)
                root_check.assert_called_with(foreign)
            for entry, safe, changes in (
                (source, entries[source], {"st_uid": 1001}),
                (source, entries[source], {"st_mode": stat.S_IFREG | 0o664}),
                (source, entries[source], {"st_mode": stat.S_IFREG | 0o600}),
                (source, entries[source], {"st_mode": stat.S_IFREG | 0o4644}),
                (source, entries[source], {"st_mode": stat.S_IFLNK | 0o777}),
                (source, entries[source], {"st_mode": stat.S_IFIFO | 0o644}),
                (source, entries[source], {"st_nlink": 2}),
                (directory, entries[directory], {"st_uid": 1001}),
                (directory, entries[directory], {"st_mode": stat.S_IFDIR | 0o775}),
                (directory, entries[directory], {"st_mode": stat.S_IFDIR | 0o750}),
                (directory, entries[directory], {"st_mode": stat.S_IFDIR | 0o2755}),
                (directory, entries[directory], {"st_mode": stat.S_IFLNK | 0o755}),
            ):
                entries[entry] = SimpleNamespace(**(vars(safe) | changes))
                with (
                    self.subTest(entry=entry, changes=changes),
                    self.assertRaises(ValueError),
                ):
                    pw.check_resolver(source)
                entries[entry] = safe
            root_check.side_effect = ValueError("unsafe root ancestor")
            with self.assertRaisesRegex(ValueError, "unsafe root ancestor"):
                pw.check_resolver(source)

    def test_systemd_resolver_requires_system_account(self):
        source = Path("/run/systemd/resolve/resolv.conf")
        for uid in (0, 1000):
            with (
                self.subTest(uid=uid),
                mock.patch.object(
                    pw.pwd, "getpwnam", return_value=SimpleNamespace(pw_uid=uid)
                ),
                self.assertRaisesRegex(ValueError, "system account"),
            ):
                pw.check_resolver(source)
        with (
            mock.patch.object(pw.pwd, "getpwnam", side_effect=KeyError),
            self.assertRaises(KeyError),
        ):
            pw.check_resolver(source)

    def test_foreign_writable_hardlink_and_special_modes(self):
        path = Path("/synthetic/file")
        safe = SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o644, st_nlink=1)
        for changes in [
            {"st_uid": 1001},
            {"st_mode": stat.S_IFREG | 0o666},
            {"st_nlink": 2},
            {"st_mode": stat.S_IFREG | 0o4644},
        ]:
            value = SimpleNamespace(**(vars(safe) | changes))
            with (
                self.subTest(changes=changes),
                mock.patch.object(
                    Path, "resolve", side_effect=lambda *_args, **_kwargs: path
                ),
                mock.patch.object(Path, "lstat", return_value=value),
                self.assertRaises(ValueError),
            ):
                pw.check(path)

    def test_linked_or_noncanonical_path_refuses(self):
        with (
            mock.patch.object(Path, "resolve", return_value=Path("/foreign")),
            self.assertRaisesRegex(ValueError, "noncanonical"),
        ):
            pw.check(Path("/synthetic/link"))

    def test_unsafe_tool_remains_accepted_not_gateway_filtered(self):
        source = (SOURCE / "playwright.py").read_text()
        self.assertNotIn("tools/call", source)
        self.assertNotIn("browser_run_code_unsafe", source)
        self.assertIn("browser_run_code_unsafe", (SOURCE / "acceptance.py").read_text())

    def test_acceptance_client_is_import_only_and_uses_synthetic_write_probes(self):
        spec = importlib.util.spec_from_file_location(
            "acceptance_client", SOURCE / "acceptance.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(
            module.text({"content": [{"type": "text", "text": "synthetic"}]}),
            "synthetic",
        )
        source = (SOURCE / "acceptance.py").read_text()
        self.assertIn(".bootstrap-synthetic-write-probe", source)
        self.assertNotIn('fs.writeFileSync(p.execPath,"', source)
        self.assertIn("pass_fds=(sentinel_fd,)", source)


if __name__ == "__main__":
    unittest.main()
