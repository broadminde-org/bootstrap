"""Offline private-input projection and real renderer consumer regressions."""

import contextlib
import copy
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

STEP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STEP))

import project_inputs as inputs
import render_config as renderer


class PrivateInputTests(unittest.TestCase):
    def test_private_failure_reasons_are_actionable_and_screened(self):
        self.assertIn(
            "PRIVATE_OWNERSHIP",
            inputs.safe_input_reason(
                inputs.InputError(
                    "Private input must be service-owned non-linked 0600."
                )
            ),
        )
        self.assertIn(
            "PRIVATE_INFERENCE",
            inputs.safe_input_reason(
                inputs.InputError("Invalid private inference model allowlist.")
            ),
        )
        for error in (
            ValueError("synthetic-secret"),
            OSError("synthetic-secret"),
            inputs.InputError("synthetic-secret"),
        ):
            with self.subTest(error=type(error).__name__):
                self.assertNotIn("synthetic-secret", inputs.safe_input_reason(error))

    def test_captured_helper_failure_emits_only_safe_operation_reason(self):
        script = (STEP / "user-run.sh").read_text()
        function = script.split("helper_failed() {", 1)[1].split(
            "\nhelper_records()", 1
        )[0]
        result = subprocess.run(
            [
                "bash",
                "-c",
                'die() { printf "%s\\n" "$*" >&2; exit 1; }; '
                + "helper_failed() {"
                + function
                + '\nhelper_failed provider-render 42 "synthetic-secret PRIVATE_INFERENCE"',
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "operation=provider-render exit=42 reason=INPUT_REVIEW", result.stderr
        )
        self.assertNotIn("synthetic-secret", result.stdout + result.stderr)

    def test_success_helper_records_discard_both_stream_secrets(self):
        script = (STEP / "user-run.sh").read_text()
        function = script.split("helper_records() {", 1)[1].split("\nsafe_path()", 1)[0]
        result = subprocess.run(
            [
                "bash",
                "-c",
                "helper_records() {"
                + function
                + '\noutput="$( { printf "RESULT: changed config.yaml env .bootstrap-providers\\nstdout-secret\\nHARNESS_READY: pi\\n"; '
                'printf "stderr-secret\\nHARNESS_READY: pi secret\\n" >&2; } 2>&1)"\n'
                'helper_records "$output"',
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "RESULT: changed\nHARNESS_READY: pi\n")
        self.assertNotIn("secret", result.stdout + result.stderr)

    def setUp(self):
        scratch = Path.home() / ".tmpdir"
        self.root = Path(tempfile.mkdtemp(prefix="private-inputs-", dir=scratch))
        self.conf = self.root / "selected.yml"
        self.entry = {
            "kind": "key",
            "default": True,
            "openai": {
                "base_url": "https://example.invalid/v1",
                "api_key_ref": "env:KEY",
            },
        }
        self.configuration = {
            "omnigent": {"providers": {"managed": self.entry}, "inference": {}}
        }
        self.conf.write_text(
            yaml.safe_dump(
                {**self.configuration, "host": {"hostname": "not-projected"}}
            )
        )
        self.key = 'synthetic $dollar \\ "quoted" caf\u00e9'
        (self.root / ".env").write_text(
            "KEY='" + self.key + "'\nUNRELATED=synthetic-unrelated\n"
            "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME=synthetic-admin\n"
            "OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD=synthetic-password\n"
            "ACCOUNTS_INIT_ADMIN_PASSWORD=synthetic-alias\n"
        )
        self.paths = []
        for role in ("server", "runner"):
            directory = self.root / role
            directory.mkdir(mode=0o700)
            path = directory / ".bootstrap-input.json"
            path.touch(mode=0o600)
            self.paths.append(path)
        state = self.root / "root-state"
        state.mkdir(mode=0o700)
        self.env_paths = [
            state / name for name in ("server.environment", "runner.environment")
        ]
        for path in self.env_paths:
            path.touch(mode=0o600)
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def snapshots(self):
        return inputs.project(str(self.conf))

    def write(self):
        server, runner = self.snapshots()
        inputs.write_snapshots(server, runner, *(str(p) for p in self.paths))
        return server, runner

    def write_environments(self):
        snapshots = self.snapshots()
        inputs.write_snapshots(
            *snapshots,
            *(str(path) for path in self.paths),
            *(str(path) for path in self.env_paths),
        )
        return snapshots

    def test_pinned_narrow_projection_lossless_and_precedence(self):
        other = self.root / "other"
        other.mkdir()
        (other / ".env").write_text("KEY=wrong-config-key\n")
        server, runner = self.write()
        self.assertEqual(runner["configuration"], self.configuration)
        self.assertEqual(runner["environment"], {"KEY": self.key})
        self.assertEqual(set(server["environment"]), {"KEY", *renderer.ADMIN_ENV_NAMES})
        for path, expected in zip(self.paths, (server, runner)):
            self.assertEqual(inputs.load_service_input(str(path)), expected)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        before = [p.stat().st_mtime_ns for p in self.paths]
        self.write()
        self.assertEqual(before, [p.stat().st_mtime_ns for p in self.paths])
        with patch.dict(os.environ, {"KEY": "ambient-wins", "OTHER": "never-copy"}):
            self.assertEqual(
                self.snapshots()[1]["environment"], {"KEY": "ambient-wins"}
            )

    def test_admin_references_direct_and_alias_rejected_even_optional(self):
        for name in (
            *renderer.ADMIN_ENV_NAMES,
            "ACCOUNTS_INIT_ADMIN_USERNAME",
            "ACCOUNTS_INIT_ADMIN_PASSWORD",
        ):
            for spelling in ("env:" + name, "$" + name, "${" + name + "}"):
                with self.subTest(name=name, spelling=spelling):
                    config = copy.deepcopy(self.configuration)
                    entry = config["omnigent"]["providers"]["managed"]
                    entry["optional"] = True
                    block = entry["openai"]
                    field = "api_key_ref" if spelling.startswith("env:") else "api_key"
                    block.pop("api_key_ref")
                    block[field] = spelling
                    self.conf.write_text(yaml.safe_dump(config))
                    with (
                        contextlib.redirect_stderr(io.StringIO()),
                        self.assertRaises(SystemExit),
                    ):
                        self.snapshots()
        self.assertEqual(self.paths[0].read_bytes(), b"")

    def test_optional_missing_keeps_metadata_but_no_credentials(self):
        config = copy.deepcopy(self.configuration)
        config["omnigent"]["providers"]["managed"]["optional"] = True
        config["omnigent"]["providers"]["managed"]["openai"]["api_key_ref"] = (
            "env:ABSENT"
        )
        self.conf.write_text(yaml.safe_dump(config))
        with contextlib.redirect_stdout(io.StringIO()):
            server, runner = self.write()
            self.assertEqual(inputs.load_service_input(str(self.paths[1])), runner)
        self.assertEqual(runner["environment"], {})
        self.assertTrue(
            runner["configuration"]["omnigent"]["providers"]["managed"]["optional"]
        )
        self.assertEqual(set(server["environment"]), set(renderer.ADMIN_ENV_NAMES))

    def test_snapshot_unknown_fields_env_and_aliases_screened(self):
        server, runner = self.snapshots()
        variants = []
        for name in (
            "UNRELATED",
            *renderer.ADMIN_ENV_NAMES,
            "ACCOUNTS_INIT_ADMIN_PASSWORD",
            "OMNIGENT_KEY",
        ):
            value = copy.deepcopy(runner)
            value["environment"][name] = "synthetic-sensitive-value"
            variants.append(value)
        for location in (
            (),
            ("configuration",),
            ("configuration", "omnigent"),
            ("configuration", "omnigent", "inference"),
            ("configuration", "omnigent", "providers", "managed"),
        ):
            value = copy.deepcopy(server)
            target = value
            for name in location:
                target = target[name]
            target["synthetic-sensitive-field"] = "synthetic-sensitive-value"
            variants.append(value)
        for value in variants:
            with self.subTest(value=value):
                self.paths[1].write_text(json.dumps(value))
                with (
                    contextlib.redirect_stderr(io.StringIO()) as errors,
                    self.assertRaises(inputs.InputError) as failure,
                ):
                    inputs.load_service_input(str(self.paths[1]))
                self.assertEqual(errors.getvalue(), "")
                self.assertNotIn("synthetic-sensitive", str(failure.exception))
        self.paths[0].write_text(json.dumps(server))
        with self.assertRaises(inputs.InputError):
            inputs.load_service_input(str(self.paths[0]), role="runner")

    def test_destinations_must_preexist_private_and_no_links(self):
        snapshots = self.snapshots()
        server, runner = self.paths
        missing = runner.parent / "missing"
        symlink = runner.parent / "link"
        symlink.symlink_to(runner)
        hardlink = runner.parent / "hardlink"
        os.link(runner, hardlink)
        for target in (missing, symlink, hardlink, runner):
            with (
                self.subTest(target=target),
                self.assertRaises((OSError, inputs.InputError)),
            ):
                inputs.write_snapshots(*snapshots, str(server), str(target))
            self.assertEqual(server.read_bytes(), b"")
        # Use a fresh inode after the deliberate hard-link collision.
        private = runner.parent / "private"
        private.touch(mode=0o644)
        with self.assertRaises(inputs.InputError):
            inputs.write_snapshots(*snapshots, str(server), str(private))
        private.chmod(0o600)
        private.parent.chmod(0o750)
        with self.assertRaises(inputs.InputError):
            inputs.write_snapshots(*snapshots, str(server), str(private))

    def test_linked_parent_and_foreign_owner_refused(self):
        link = self.root / "linked-parent"
        link.symlink_to(self.paths[0].parent, target_is_directory=True)
        with self.assertRaises(OSError):
            inputs.open_private(str(link / self.paths[0].name))
        with (
            patch.object(inputs.os, "getuid", return_value=os.getuid() + 1),
            self.assertRaises(inputs.InputError),
        ):
            inputs.open_private(str(self.paths[0]))
        with (
            patch.object(inputs.os, "geteuid", return_value=0),
            self.assertRaises(inputs.InputError),
        ):
            self.write()  # Root must not allow server and runner with the same UID.

    def test_root_writer_checks_service_inode_without_chown(self):
        actual_fstat = os.fstat
        target_inode = self.paths[0].stat().st_ino
        private_inode = self.paths[0].parent.stat().st_ino

        def metadata(fd):
            original = actual_fstat(fd)
            fields = list(original)
            fields[4] = 12345 if original.st_ino in (target_inode, private_inode) else 0
            return os.stat_result(fields)

        with (
            patch.object(inputs.os, "geteuid", return_value=0),
            patch.object(inputs.os, "fstat", side_effect=metadata),
        ):
            descriptor = inputs.open_private(str(self.paths[0]), write=True)
            os.close(descriptor)
        with (
            patch.object(inputs.os, "geteuid", return_value=0),
            patch.object(
                inputs.os,
                "fstat",
                side_effect=lambda fd: os.stat_result(
                    [*list(actual_fstat(fd))[:4], 0, *list(actual_fstat(fd))[5:]]
                ),
            ),
            self.assertRaises(inputs.InputError),
        ):
            inputs.open_private(str(self.paths[0]), write=True)

    def test_root_projection_preserves_distinct_simulated_service_ownership(self):
        original_fstat = os.fstat
        owners = {}
        for uid, path in zip((12345, 12346), self.paths):
            owners[path.stat().st_ino] = uid
            owners[path.parent.stat().st_ino] = uid

        def metadata(fd):
            original = original_fstat(fd)
            fields = list(original)
            fields[4] = owners.get(original.st_ino, 0)
            return os.stat_result(fields)

        snapshots = self.snapshots()
        with (
            patch.object(inputs.os, "geteuid", return_value=0),
            patch.object(inputs.os, "fstat", side_effect=metadata),
        ):
            inputs.write_snapshots(*snapshots, *(str(path) for path in self.paths))
        for path, snapshot in zip(self.paths, snapshots):
            self.assertEqual(json.loads(path.read_text()), snapshot)
            self.assertEqual(path.stat().st_uid, os.getuid())

    def test_projection_rejects_unknown_inference_binding_and_invalid_providers(self):
        for providers in ([], "invalid", False):
            self.conf.write_text(yaml.safe_dump({"omnigent": {"providers": providers}}))
            with (
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                self.snapshots()
        config = copy.deepcopy(self.configuration)
        config["omnigent"]["inference"] = {
            "harnesses": {
                "pi-native": {
                    "provider": "managed",
                    "unrelated-secret-field": "synthetic-secret",
                }
            }
        }
        self.conf.write_text(yaml.safe_dump(config))
        with self.assertRaises(inputs.InputError):
            self.snapshots()

    def test_renderer_consumes_snapshot_without_host_or_ambient_inputs(self):
        _, runner = self.write()
        self.conf.rename(self.root / "unavailable.yml")
        (self.root / ".env").rename(self.root / "unavailable.env")
        argv = [
            "render_config.py",
            "--service-input",
            str(self.paths[1]),
            "--config",
            str(self.paths[1].parent / "config.yaml"),
            "--env-file",
            str(self.paths[1].parent / "env"),
            "--state",
            str(self.paths[1].parent / "state"),
        ]
        with (
            patch("sys.argv", argv),
            patch.object(
                renderer,
                "load_server_policy",
                side_effect=AssertionError("runner loaded server fragment"),
            ),
            patch.dict(
                os.environ,
                {
                    "KEY": "wrong-ambient",
                    renderer.ADMIN_ENV_NAMES[0]: "wrong-admin",
                    renderer.ADMIN_ENV_NAMES[1]: "wrong-password",
                },
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            renderer.main()
        content = (self.paths[1].parent / "env").read_text()
        self.assertEqual(content, renderer.systemd_env_line("KEY", self.key) + "\n")
        rendered = yaml.safe_load((self.paths[1].parent / "config.yaml").read_text())
        self.assertEqual(
            rendered["providers"], runner["configuration"]["omnigent"]["providers"]
        )
        self.assertNotIn("policies", rendered)

    def test_server_snapshot_enforces_sandbox_even_without_admin_seed(self):
        self.write()
        directory = self.paths[0].parent
        argv = [
            "render_config.py",
            "--service-input",
            str(self.paths[0]),
            "--config",
            str(directory / "config.yaml"),
            "--env-file",
            str(directory / "env"),
            "--state",
            str(directory / "state"),
            "--no-admin-seed",
        ]
        with patch("sys.argv", argv), contextlib.redirect_stdout(io.StringIO()):
            renderer.main()
        rendered = yaml.safe_load((directory / "config.yaml").read_text())
        self.assertEqual(
            rendered["policies"][renderer.SANDBOX_POLICY_NAME]["function"]["arguments"],
            {
                "sandbox_type": "linux_bwrap",
                "allow_network": True,
                "write_paths": ["."],
                "read_paths": [],
                "env_passthrough": [],
            },
        )
        self.assertNotIn("ADMIN", (directory / "env").read_text())

    def test_human_credentials_projected_only_to_separate_protected_handoff(self):
        handoff = self.paths[1].parent / ".runner-invite"
        handoff.touch(mode=0o600)
        metadata = handoff.stat()
        inode = f"{metadata.st_dev}:{metadata.st_ino}"
        result = subprocess.run(
            [
                "/usr/bin/python3",
                str(STEP / "project_inputs.py"),
                "--check",
                "--bootstrap-conf",
                str(self.conf),
                "--enrollment-output",
                str(handoff),
                "--enrollment-inode",
                inode,
            ],
            capture_output=True,
            text=True,
            env={},
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(
            json.loads(handoff.read_text()),
            {
                "username": "synthetic-admin",
                "password": "synthetic-password",
            },
        )
        original = handoff.read_bytes()
        mismatch = subprocess.run(
            [
                "/usr/bin/python3",
                str(STEP / "project_inputs.py"),
                "--check",
                "--bootstrap-conf",
                str(self.conf),
                "--enrollment-output",
                str(handoff),
                "--enrollment-inode",
                "0:0",
            ],
            capture_output=True,
            text=True,
            env={},
            check=False,
        )
        self.assertNotEqual(mismatch.returncode, 0)
        self.assertEqual(handoff.read_bytes(), original)
        self.assertNotIn("synthetic-password", mismatch.stdout + mismatch.stderr)
        _, runner = self.write_environments()
        self.assertNotIn("OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD", runner["environment"])
        self.assertNotIn("synthetic-password", self.env_paths[1].read_text())
        handoff.chmod(0o644)
        refused = subprocess.run(
            [
                "/usr/bin/python3",
                str(STEP / "project_inputs.py"),
                "--check",
                "--bootstrap-conf",
                str(self.conf),
                "--enrollment-output",
                str(handoff),
                "--enrollment-inode",
                inode,
            ],
            capture_output=True,
            text=True,
            env={},
            check=False,
        )
        self.assertNotEqual(refused.returncode, 0)
        self.assertNotIn("synthetic-password", refused.stdout + refused.stderr)

    def test_cli_silent_check_and_screened_invalid_conf(self):
        result = subprocess.run(
            [
                "/usr/bin/python3",
                str(STEP / "project_inputs.py"),
                "--check",
                "--bootstrap-conf",
                str(self.conf),
            ],
            capture_output=True,
            text=True,
            env={},
            check=False,
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.conf.write_text("omnigent: [synthetic-secret: bad\n")
        result = subprocess.run(
            [
                "/usr/bin/python3",
                str(STEP / "project_inputs.py"),
                "--check",
                "--bootstrap-conf",
                str(self.conf),
            ],
            capture_output=True,
            text=True,
            env={},
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("synthetic-secret", result.stderr)

    def test_system_python_projection_imports_no_service_package(self):
        command = [
            "/usr/bin/python3",
            "-c",
            (
                "import sys; sys.path.insert(0, sys.argv[1]); "
                "import project_inputs; "
                "assert not any(n == 'omnigent' or n.startswith('omnigent.') "
                "for n in sys.modules); "
                "sys.argv = ['project_inputs', '--bootstrap-conf', sys.argv[2], "
                "'--server-output', sys.argv[3], '--runner-output', sys.argv[4]]; "
                "project_inputs.main()"
            ),
            str(STEP),
            str(self.conf),
            *(str(path) for path in self.paths),
        ]
        result = subprocess.run(
            command, capture_output=True, text=True, env={}, check=False
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(
            inputs.load_service_input(str(self.paths[1]))["environment"],
            {"KEY": self.key},
        )

    def test_duplicate_json_and_unsafe_environment_are_rejected_silently(self):
        server, runner = self.snapshots()
        path = self.paths[1]
        content = json.dumps(runner)
        path.write_text(content[:-1] + ', "schema": 1}')
        with self.assertRaises(inputs.InputError):
            inputs.load_service_input(str(path))
        for value in ("synthetic\nnewline", "synthetic\rreturn", "synthetic\x00nul"):
            runner["environment"]["KEY"] = value
            path.write_text(json.dumps(runner))
            with self.assertRaises(inputs.InputError):
                inputs.load_service_input(str(path))
        self.assertEqual(server["environment"]["KEY"], self.key)

    def test_root_environment_whitelist_quoting_and_atomic_convergence(self):
        for path in self.env_paths:
            path.write_text("UNRELATED=synthetic-old-extra\n")
        original = [path.stat().st_ino for path in self.env_paths]
        snapshots = self.write_environments()
        for path, snapshot, inode in zip(self.env_paths, snapshots, original):
            expected = "".join(
                renderer.systemd_env_line(name, value) + "\n"
                for name, value in sorted(snapshot["environment"].items())
            )
            self.assertEqual(path.read_text(), expected)
            self.assertNotEqual(path.stat().st_ino, inode)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(path.stat().st_uid, os.getuid())
            self.assertNotIn("UNRELATED", path.read_text())
        self.assertEqual(
            self.env_paths[1].read_text(),
            renderer.systemd_env_line("KEY", self.key) + "\n",
        )
        before = [
            (path.stat().st_ino, path.stat().st_mtime_ns, path.read_bytes())
            for path in self.env_paths
        ]
        self.write_environments()
        self.assertEqual(
            before,
            [
                (path.stat().st_ino, path.stat().st_mtime_ns, path.read_bytes())
                for path in self.env_paths
            ],
        )
        with patch.dict(os.environ, {"KEY": "synthetic-changed-key"}):
            self.write_environments()
        for path, prior in zip(self.env_paths, before):
            self.assertNotEqual(path.stat().st_ino, prior[0])
            self.assertIn("KEY=synthetic-changed-key\n", path.read_text())
        self.assertEqual(
            {path.name for path in self.env_paths[0].parent.iterdir()},
            {"server.environment", "runner.environment"},
        )

    def test_service_file_edits_cannot_change_root_environment(self):
        self.write_environments()
        before = [path.read_bytes() for path in self.env_paths]
        for path in self.paths:
            path.write_text(
                '{"environment":{"LD_PRELOAD":"synthetic-evil",'
                '"KEY":"synthetic-service-key"}}'
            )
            (path.parent / "env").write_text(
                "LD_PRELOAD=synthetic-evil\nPYTHONPATH=synthetic-evil\n"
                "KEY=synthetic-service-key\n"
            )
        self.write_environments()
        self.assertEqual(before, [path.read_bytes() for path in self.env_paths])
        for path in self.env_paths:
            self.assertNotIn("synthetic-service-key", path.read_text())
            self.assertNotIn("LD_PRELOAD", path.read_text())
            self.assertNotIn("PYTHONPATH", path.read_text())

    def test_root_environment_paths_refuse_before_any_output_write(self):
        snapshots = self.snapshots()
        missing = self.env_paths[0].parent / "missing"
        symlink = self.env_paths[0].parent / "link"
        symlink.symlink_to(self.env_paths[1])
        directory = self.env_paths[0].parent / "directory"
        directory.mkdir(mode=0o700)
        bad_mode = self.env_paths[0].parent / "bad-mode"
        bad_mode.touch(mode=0o644)
        parent_link = self.root / "state-link"
        parent_link.symlink_to(self.env_paths[0].parent, target_is_directory=True)
        for path in (
            missing,
            symlink,
            directory,
            bad_mode,
            parent_link / self.env_paths[1].name,
        ):
            with (
                self.subTest(path=path),
                self.assertRaises((OSError, inputs.InputError)),
            ):
                inputs.write_snapshots(
                    *snapshots,
                    *(str(p) for p in self.paths),
                    str(self.env_paths[0]),
                    str(path),
                )
            self.assertTrue(
                all(p.read_bytes() == b"" for p in (*self.paths, *self.env_paths))
            )
        hardlink = self.env_paths[0].parent / "hardlink"
        os.link(self.env_paths[1], hardlink)
        with self.assertRaises(inputs.InputError):
            self.write_environments()
        self.assertTrue(
            all(p.read_bytes() == b"" for p in (*self.paths, *self.env_paths))
        )

    def test_root_environment_foreign_owner_and_writable_ancestors_refused(self):
        with (
            patch.object(inputs.os, "geteuid", return_value=os.geteuid() + 1),
            self.assertRaises(inputs.InputError),
        ):
            inputs.open_root_environment(str(self.env_paths[0]))
        self.env_paths[0].parent.chmod(0o750)
        with self.assertRaises(inputs.InputError):
            self.write_environments()
        self.env_paths[0].parent.chmod(0o700)
        self.root.chmod(0o770)
        with self.assertRaises(inputs.InputError):
            self.write_environments()
        self.assertTrue(
            all(p.read_bytes() == b"" for p in (*self.paths, *self.env_paths))
        )

    def test_root_environment_destinations_cannot_alias_each_other_or_snapshots(self):
        snapshots = self.snapshots()
        for outputs in (
            (self.env_paths[0], self.env_paths[0]),
            (self.paths[0], self.env_paths[1]),
            (self.env_paths[0], self.paths[1]),
        ):
            with self.subTest(outputs=outputs), self.assertRaises(inputs.InputError):
                inputs.write_snapshots(
                    *snapshots,
                    *(str(p) for p in self.paths),
                    *(str(p) for p in outputs),
                )
            self.assertTrue(
                all(p.read_bytes() == b"" for p in (*self.paths, *self.env_paths))
            )

    def test_root_uid_validates_root_env_and_distinct_service_inodes(self):
        original_fstat = os.fstat
        owners = {}
        for uid, path in zip((12345, 12346), self.paths):
            owners[path.stat().st_ino] = uid
            owners[path.parent.stat().st_ino] = uid

        def metadata(fd):
            original = original_fstat(fd)
            fields = list(original)
            fields[4] = owners.get(original.st_ino, 0)
            return os.stat_result(fields)

        with (
            patch.object(inputs.os, "geteuid", return_value=0),
            patch.object(inputs.os, "fstat", side_effect=metadata),
        ):
            self.write_environments()
        self.assertIn("KEY=", self.env_paths[1].read_text())
        owners[self.env_paths[0].stat().st_ino] = 12345
        with (
            patch.object(inputs.os, "geteuid", return_value=0),
            patch.object(inputs.os, "fstat", side_effect=metadata),
            self.assertRaises(inputs.InputError),
        ):
            self.write_environments()

    def test_root_environment_cli_pairing_silence_and_trusted_source(self):
        for path in self.paths:
            path.write_text("synthetic-service-controlled-not-json")
            (path.parent / "env").write_text("LD_PRELOAD=synthetic-service-value\n")
        command = [
            "/usr/bin/python3",
            str(STEP / "project_inputs.py"),
            "--bootstrap-conf",
            str(self.conf),
            "--server-output",
            str(self.paths[0]),
            "--runner-output",
            str(self.paths[1]),
        ]
        server_flag = ["--server-env-output", str(self.env_paths[0])]
        runner_flag = ["--runner-env-output", str(self.env_paths[1])]
        for flags in (server_flag, runner_flag):
            result = subprocess.run(
                command + flags, env={}, capture_output=True, text=True, check=False
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
        result = subprocess.run(
            command + server_flag + runner_flag,
            env={},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(
            self.env_paths[1].read_text(),
            renderer.systemd_env_line("KEY", self.key) + "\n",
        )
        result = subprocess.run(
            [
                "/usr/bin/python3",
                str(STEP / "project_inputs.py"),
                "--check",
                "--bootstrap-conf",
                str(self.conf),
                *server_flag,
                *runner_flag,
            ],
            env={},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")

    def test_atomic_environment_publish_failure_preserves_previous_file(self):
        self.write_environments()
        path = self.env_paths[0]
        before = (path.read_bytes(), path.stat().st_ino)
        destination = inputs.open_root_environment(str(path))
        try:
            with (
                patch.object(
                    inputs.os,
                    "replace",
                    side_effect=OSError("synthetic publication interruption"),
                ),
                self.assertRaises(OSError),
            ):
                inputs.publish_environment(destination, b"KEY=synthetic-new-key\n")
        finally:
            os.close(destination[0])
            os.close(destination[1])
        self.assertEqual((path.read_bytes(), path.stat().st_ino), before)
        self.assertEqual(
            {p.name for p in path.parent.iterdir()},
            {"server.environment", "runner.environment"},
        )
        destination = inputs.open_root_environment(str(path))
        try:
            inputs.publish_environment(destination, b"KEY=synthetic-new-key\n")
        finally:
            os.close(destination[0])
            os.close(destination[1])
        self.assertEqual(path.read_bytes(), b"KEY=synthetic-new-key\n")
        self.assertNotEqual(path.stat().st_ino, before[1])
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_unsafe_env_cli_refusal_is_screened_and_preserves_all_outputs(self):
        bad = self.root / "missing.environment"
        result = subprocess.run(
            [
                "/usr/bin/python3",
                str(STEP / "project_inputs.py"),
                "--bootstrap-conf",
                str(self.conf),
                "--server-output",
                str(self.paths[0]),
                "--runner-output",
                str(self.paths[1]),
                "--server-env-output",
                str(self.env_paths[0]),
                "--runner-env-output",
                str(bad),
            ],
            env={},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertNotIn(str(bad), result.stderr)
        self.assertNotIn(self.key, result.stderr)
        self.assertTrue(
            all(path.read_bytes() == b"" for path in (*self.paths, *self.env_paths))
        )


if __name__ == "__main__":
    unittest.main()
