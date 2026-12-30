"""Offline exact-release reuse, refusal and shell install decision tests."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

STEP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STEP))
import runner_environment as runner


class RunnerEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(
            tempfile.mkdtemp(prefix="runner-environment-", dir=Path.home() / ".tmpdir")
        )
        self.environment = self.root / "omnigent"
        (self.environment / "bin").mkdir(parents=True)
        (self.root / "bin").mkdir()
        self.python = self.root / "managed-python"
        self.python.write_text("synthetic interpreter")
        self.python.chmod(0o700)
        (self.environment / "bin/python").symlink_to(self.python)
        (self.environment / "bin/omni").write_text("synthetic entrypoint")
        (self.root / "bin/omni").symlink_to(self.environment / "bin/omni")
        self.receipt = self.environment / "uv-receipt.toml"
        (self.environment / "pyvenv.cfg").write_text(
            "include-system-site-packages = false\n"
        )
        self.receipt.write_text(
            '[tool]\nrequirements = [{name = "omnigent", specifier = "==0.27.0"}]\n'
            f'python = "{self.python}"\n'
            'entrypoints = [{name = "omni", from = "omnigent", '
            f'install-path = "{self.root / "bin/omni"}"}}]\n'
            '[tool.options]\nlink-mode = "copy"\n'
        )
        for path in self.root.rglob("*"):
            if not path.is_symlink():
                path.chmod(0o700 if path.is_dir() else 0o600)
        self.probe = subprocess.CompletedProcess(
            [],
            0,
            json.dumps(
                [
                    "0.27.0",
                    str(self.python),
                    "cpython",
                    [3, 13, 18],
                    str(self.environment),
                ]
            ),
            "",
        )

    def decision(self, python=None, release="0.27.0"):
        with (
            patch.object(runner.subprocess, "run", return_value=self.probe),
            patch.object(runner, "validate_runtime"),
        ):
            return runner.needs_install(self.root, python or self.python, release)

    def test_same_release_preserves_all_mtimes(self):
        paths = list(self.environment.rglob("*")) + [self.receipt]
        before = [(p.lstat().st_mtime_ns, p.lstat().st_ino) for p in paths]
        self.assertFalse(self.decision())
        self.assertEqual(
            before, [(p.lstat().st_mtime_ns, p.lstat().st_ino) for p in paths]
        )

    def test_release_and_runtime_changes_install(self):
        self.assertTrue(self.decision(release="0.28.0"))
        other = self.root / "new-python"
        other.write_text("new runtime")
        self.assertTrue(self.decision(python=other))

    def test_fresh_installs(self):
        fresh = self.root / "fresh"
        fresh.mkdir()
        self.assertTrue(runner.needs_install(fresh, self.python, "0.27.0"))

    def attempt(self):
        fresh = self.root / "attempt"
        fresh.mkdir(mode=0o700)
        (fresh / "bin").mkdir(mode=0o700)
        self.assertTrue(runner.prepare_install(fresh, self.python, "0.27.0"))
        partial = fresh / "omnigent"
        partial.mkdir(mode=0o700)
        (partial / "interrupted").touch(mode=0o600)
        return fresh, partial

    def test_owned_attempt_recovers_and_retains_partial(self):
        fresh, partial = self.attempt()
        inode = partial.stat().st_ino
        self.assertTrue(runner.prepare_install(fresh, self.python, "0.27.0"))
        retained = list(fresh.glob(".omnigent-interrupted-*"))
        self.assertEqual(len(retained), 1)
        self.assertEqual(retained[0].stat().st_ino, inode)
        self.assertTrue((retained[0] / "interrupted").exists())
        self.assertFalse(partial.exists())

    def test_unmarked_partial_refuses(self):
        fresh, partial = self.attempt()
        (fresh / ".omnigent-attempt.json").unlink()
        with self.assertRaises(ValueError):
            runner.prepare_install(fresh, self.python, "0.27.0")
        self.assertTrue(partial.exists())

    def test_tampered_attempts_refuse_without_quarantine(self):
        for mutation in ("receipt", "mode", "link", "hardlink", "owner"):
            with self.subTest(mutation=mutation):
                self.setUp()
                fresh, partial = self.attempt()
                marker = fresh / ".omnigent-attempt.json"
                if mutation == "receipt":
                    marker.write_text("{}")
                elif mutation == "mode":
                    marker.chmod(0o644)
                elif mutation == "link":
                    (partial / "foreign").symlink_to(self.python)
                elif mutation == "hardlink":
                    os.link(partial / "interrupted", partial / "linked")
                with (
                    patch.object(
                        runner.os,
                        "getuid",
                        return_value=-1 if mutation == "owner" else os.getuid(),
                    ),
                    self.assertRaises(ValueError),
                ):
                    runner.prepare_install(fresh, self.python, "0.27.0")
                self.assertTrue(partial.exists())
                self.assertEqual(list(fresh.glob(".omnigent-interrupted-*")), [])

    def test_completed_environment_is_not_quarantined(self):
        with patch.object(runner, "needs_install", return_value=True):
            runner.prepare_install(self.root, self.python, "0.27.0")
        with patch.object(runner, "needs_install", return_value=False):
            self.assertFalse(runner.prepare_install(self.root, self.python, "0.27.0"))
        self.assertTrue(self.receipt.exists())
        self.assertFalse((self.root / ".omnigent-attempt.json").exists())
        self.assertEqual(list(self.root.glob(".omnigent-interrupted-*")), [])

    def test_post_quarantine_crash_reconciles_only_admitted_links(self):
        fresh, partial = self.attempt()
        entry = fresh / "bin/omni"
        entry.symlink_to(partial / "bin/omni")
        retained = fresh / ".omnigent-interrupted-fixture"
        partial.rename(retained)
        foreign = fresh / "bin/omnigent"
        foreign.symlink_to(self.python)
        with self.assertRaises(ValueError):
            runner.prepare_install(fresh, self.python, "0.27.0")
        self.assertTrue(entry.is_symlink())
        self.assertTrue(foreign.is_symlink())
        foreign.unlink()
        self.assertTrue(runner.prepare_install(fresh, self.python, "0.27.0"))
        self.assertFalse(entry.is_symlink())
        self.assertTrue(retained.exists())

    def test_changed_root_identity_refuses(self):
        fresh, partial = self.attempt()
        marker = fresh / ".omnigent-attempt.json"
        data = json.loads(marker.read_text())
        data["inode"] += 1
        marker.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            runner.prepare_install(fresh, self.python, "0.27.0")
        self.assertTrue(partial.exists())

    def test_recognized_mounts_refuse_before_quarantine(self):
        for mounted in ("root", "bin", "partial"):
            with self.subTest(mounted=mounted):
                self.setUp()
                fresh, partial = self.attempt()
                target = {"root": fresh, "bin": fresh / "bin", "partial": partial}[
                    mounted
                ]
                with (
                    patch.object(
                        Path,
                        "is_mount",
                        autospec=True,
                        side_effect=lambda path, target=target: path == target,
                    ),
                    self.assertRaises(ValueError),
                ):
                    runner.prepare_install(fresh, self.python, "0.27.0")
                self.assertTrue(partial.exists())

    def test_foreign_receipt_runtime_refuses(self):
        other = self.root / "new-python"
        other.write_text("new runtime")
        with (
            patch.dict(os.environ, {"UV_PYTHON_INSTALL_DIR": str(self.root)}),
            self.assertRaisesRegex(ValueError, "receipt runtime"),
        ):
            runner.validate_runtime(self.python, other)

    def test_foreign_environment_owner_refuses_before_probe(self):
        with (
            patch.object(runner.os, "getuid", return_value=-1),
            patch.object(runner.subprocess, "run") as probe,
            self.assertRaisesRegex(ValueError, "ownership"),
        ):
            runner.needs_install(self.root, self.python, "0.27.0")
        probe.assert_not_called()

    def test_broken_metadata_and_probe_refuse(self):
        self.probe.stdout = json.dumps(
            ["0.26.0", str(self.python), "cpython", [3, 13, 18], str(self.environment)]
        )
        with self.assertRaises(ValueError):
            self.decision()
        with (
            patch.object(runner.subprocess, "run", side_effect=OSError("secret")),
            self.assertRaises(OSError),
        ):
            runner.needs_install(self.root, self.python, "0.27.0")

    def test_foreign_or_tampered_state_refuses_before_probe(self):
        for mutation in ("writable", "receipt", "entrypoint", "external-link"):
            with self.subTest(mutation=mutation):
                self.setUp()
                if mutation == "writable":
                    self.receipt.chmod(0o666)
                elif mutation == "receipt":
                    self.receipt.write_text("[tool]\nrequirements = []\n")
                elif mutation == "entrypoint":
                    os.replace(self.root / "bin/omni", self.root / "saved")
                    (self.root / "bin/omni").symlink_to(self.python)
                else:
                    (self.environment / "foreign").symlink_to(self.python)
                with patch.object(runner.subprocess, "run") as probe:
                    with self.assertRaises((ValueError, KeyError)):
                        runner.needs_install(self.root, self.python, "0.27.0")
                    probe.assert_not_called()

    def test_shell_reuse_never_invokes_uv_and_install_does(self):
        script = (STEP / "user-run.sh").read_text()
        block = script.split('environment_out="$(', 1)[1].split(
            '\nafter="$(fingerprint)"', 1
        )[0]
        block = 'environment_out="$(' + block
        for decision in ("reuse", "install", "refuse"):
            with self.subTest(decision=decision):
                result = subprocess.run(
                    [
                        "bash",
                        "-c",
                        """
set -euo pipefail
die() { exit 1; }
helper_failed() { exit 1; }
fingerprint() { printf stable; }
fake_python() {
  if [[ "$decision" == refuse ]]; then return 1; fi
  if [[ -e "$marker" ]]; then printf reuse; else printf '%s' "$decision"; fi
}
fake_uv() { printf 'UV_INVOKED\n' >&3; : > "$marker"; }
exec 3>&1
python_bin=fake_python uv=fake_uv step_dir=unused tool_root=unused release=0.27.0
"""
                        + block,
                    ],
                    env={
                        **os.environ,
                        "decision": decision,
                        "marker": str(self.root / decision),
                    },
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 1 if decision == "refuse" else 0)
                self.assertEqual(
                    result.stdout, "UV_INVOKED\n" if decision == "install" else ""
                )


if __name__ == "__main__":
    unittest.main()
