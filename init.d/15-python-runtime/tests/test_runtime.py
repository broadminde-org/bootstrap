"""Offline fixtures: no real installer, privilege transition or artifact execution."""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

STEP = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("python_installer", STEP / "install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)
runtime = installer.runtime
SCRATCH = Path.home() / ".tmpdir"


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        previous_umask = os.umask(0o022)
        self.addCleanup(os.umask, previous_umask)
        self.base = Path(tempfile.mkdtemp(prefix="runtime-tests-", dir=SCRATCH))
        self.base.chmod(0o755)
        self.root = self.base / "runtimes"
        self.root.mkdir(mode=0o755)
        original_lstat = Path.lstat

        def fixture_ancestors(path, *args, **kwargs):
            info = original_lstat(path, *args, **kwargs)
            if path in {Path.home(), SCRATCH}:
                values = list(info)
                values[0] |= 0o005
                return os.stat_result(values)
            return info

        self.addCleanup(patch.stopall)
        patch.object(Path, "lstat", fixture_ancestors).start()
        original = runtime._safe_entry

        def fixture_uid(path, uid, readable=False):
            expected = os.getuid() if path.is_relative_to(Path.home()) else uid
            original(path, expected, readable)

        patch.object(runtime, "_safe_entry", side_effect=fixture_uid).start()
        original_fstat = os.fstat

        def fixture_lock_uid(descriptor):
            info = original_fstat(descriptor)
            try:
                lock = (self.root / "python/.lock").lstat()
            except FileNotFoundError:
                return info
            if (info.st_dev, info.st_ino) == (
                lock.st_dev,
                lock.st_ino,
            ) and info.st_uid == os.getuid():
                values = list(info)
                values[4] = 0
                return os.stat_result(values)
            return info

        patch.object(installer.os, "fstat", side_effect=fixture_lock_uid).start()
        patch.object(installer.os, "geteuid", return_value=0).start()
        self.probe = patch.object(
            runtime.subprocess, "check_output", side_effect=self.command
        ).start()
        self.commands = []
        self.catalog = "cpython-3.14.3-linux-x86_64-gnu <download available>\n"
        self.install_version = "3.13.4"
        self.downloads = []
        self.uv_archive = self.archive()
        patch.object(installer, "download", side_effect=self.download).start()
        patch.object(installer.platform, "machine", return_value="x86_64").start()
        patch.object(installer.platform, "system", return_value="Linux").start()

    def executable(self, path, version, component):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        path.write_text(f"{component}:{version}\n")
        path.chmod(0o755)
        return path

    def python(self, version):
        return self.executable(
            self.root
            / "python"
            / f"cpython-{version}-linux-x86_64-gnu"
            / "bin"
            / "python3.13",
            version,
            "python",
        )

    def uv(self, version="0.8.13"):
        return self.executable(self.root / "uv" / version / "bin/uv", version, "uv")

    def record(self, version="3.13.4"):
        return {
            "schema": 1,
            "request": "3.13",
            "version": version,
            "uv_version": "0.8.13",
            "uv": str(self.uv()),
            "python": str(self.python(version)),
            "install_dir": str(self.root / "python"),
        }

    def command(self, argv, **kwargs):
        self.commands.append((argv, kwargs))
        if argv[-1] == "--version":
            component, version = Path(argv[0]).read_text().strip().split(":")
            return {
                "python": f"Python {version}",
                "uv": f"uv {version}",
                "node": f"v{version}",
            }[component]
        if "--help" in argv:
            return "--no-bin --install-dir --no-config"
        if "list" in argv:
            return self.catalog
        if "install" in argv:
            lock = self.root / "python/.lock"
            if not lock.exists():
                lock.touch()
                lock.chmod(0o666)
            binary = self.python(self.install_version)
            minor = ".".join(self.install_version.split(".")[:2])
            alias = self.root / "python" / f"cpython-{minor}-linux-x86_64-gnu"
            if not alias.is_symlink():
                alias.symlink_to(binary.parent.parent)
            return ""
        raise AssertionError(f"unexpected subprocess: {argv}")

    def archive(self):
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz") as tar:
            content = b"uv:0.8.13\n"
            info = tarfile.TarInfo("uv-x86_64-unknown-linux-gnu/uv")
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
        return stream.getvalue()

    def download(self, url):
        self.downloads.append(url)
        if url.endswith("/latest"):
            return b'{"tag_name":"0.8.13"}'
        archive = self.uv_archive
        if url.endswith(".sha256"):
            return hashlib.sha256(archive).hexdigest().encode()
        return archive

    def test_version_requests(self):
        for request, expected in [
            ("3", True),
            ("3.13", True),
            ("3.13.4", True),
            ("latest", True),
            ("v3.13", True),
            ("3.12", False),
        ]:
            with self.subTest(request=request):
                self.assertEqual(runtime.matches("3.13.4", request), expected)
        for request in ["", "3.13rc1", "3.13.*", "3.13.4.1", "03.13", "latest\n"]:
            with self.subTest(request=request), self.assertRaises(ValueError):
                runtime.matches("3.13.4", request)

    def test_publish_actual_versions_atomic_and_unchanged(self):
        record = self.record()
        runtime.publish_record(self.root, "python", record)
        path = self.root / "python.json"
        before = path.stat().st_mtime_ns
        runtime.publish_record(self.root, "python", record)
        self.assertEqual(before, path.stat().st_mtime_ns)
        self.assertEqual(path.stat().st_mode & 0o777, 0o644)
        self.assertEqual(
            runtime.validate_record(self.root, "python", "3.13", "0.8.13"), record
        )
        self.assertTrue(all(call[1]["env"]["HOME"] == "/" for call in self.commands))

    def test_wrong_actual_version_refuses_publication(self):
        record = self.record()
        Path(record["python"]).write_text("python:3.13.5\n")
        with self.assertRaises(ValueError):
            runtime.publish_record(self.root, "python", record)
        self.assertFalse((self.root / "python.json").exists())

    def test_record_request_and_uv_mismatch(self):
        runtime.publish_record(self.root, "python", self.record())
        for request, uv in [("3.12", "latest"), ("latest", "0.8.14")]:
            with self.subTest(request=request), self.assertRaises(ValueError):
                runtime.validate_record(self.root, "python", request, uv)

    def test_foreign_uid_refused(self):
        record = self.record()
        original = Path.lstat

        def foreign_lstat(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            if path == Path(record["python"]):
                values = list(info)
                values[4] = os.getuid() + 100
                return os.stat_result(values)
            return info

        with patch.object(Path, "lstat", foreign_lstat), self.assertRaises(ValueError):
            runtime.publish_record(self.root, "python", record)

    def test_import_is_safe_without_subprocess_or_provisioning(self):
        spec = importlib.util.spec_from_file_location(
            "safe_runtime", STEP.parent / "lib/runtime.py"
        )
        module = importlib.util.module_from_spec(spec)
        with patch.object(subprocess, "check_output", side_effect=AssertionError):
            spec.loader.exec_module(module)
        self.assertEqual(module.version_tuple("3.13.4"), (3, 13, 4))

    def test_major_request_reuses_actual_managed_interpreter(self):
        self.uv()
        self.python("3.12.7")
        selected = installer.provision(self.root, "3", "0.8.13")
        self.assertEqual(selected["version"], "3.12.7")

    def test_latest_fresh_install_uses_exact_catalog_candidate(self):
        self.install_version = "3.14.3"
        selected = installer.provision(self.root, "latest", "latest")
        self.assertEqual(selected["version"], "3.14.3")
        install_calls = [argv for argv, _ in self.commands if "--no-bin" in argv]
        self.assertEqual(install_calls[0][-1], "cpython@3.14.3")

    def test_malformed_latest_uv_and_unsupported_platform(self):
        with (
            patch.object(installer, "download", return_value=b'{"tag_name":"bogus"}'),
            self.assertRaises(ValueError),
        ):
            installer.provision(self.root, "3.13", "latest")
        with (
            patch.object(installer.platform, "machine", return_value="unsupported"),
            self.assertRaises(ValueError),
        ):
            installer.provision(self.root, "3.13", "0.8.13")
        self.assertFalse((self.root / "python.json").exists())

    def test_unsafe_archive_refused_before_execution(self):
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz") as archive:
            member = tarfile.TarInfo("../uv")
            member.size = 1
            archive.addfile(member, io.BytesIO(b"x"))
        self.uv_archive = stream.getvalue()
        with self.assertRaises(ValueError):
            installer.provision(self.root, "3.13", "0.8.13")
        self.assertFalse(self.commands)

    def test_foreign_managed_prefix_precedes_uv_download(self):
        foreign = self.root / "python/foreign"
        foreign.mkdir(parents=True)
        with self.assertRaises(ValueError):
            installer.provision(self.root, "3.13", "0.8.13")
        self.assertFalse(self.downloads)

    def test_group_writable_tree_and_ancestors_refused_before_execution(self):
        for target in ["python-library", "root"]:
            record = self.record()
            path = (
                self.root
                if target == "root"
                else Path(record["python"]).parent / "library"
            )
            if target != "root":
                path.write_text("unsafe")
            path.chmod(0o775 if path.is_dir() else 0o664)
            self.commands.clear()
            with self.subTest(target=target), self.assertRaises(ValueError):
                runtime.publish_record(self.root, "python", record)
            self.assertFalse(self.commands)
            path.chmod(0o755 if path.is_dir() else 0o644)

    def test_service_unreadable_tree_refused(self):
        record = self.record()
        Path(record["python"]).parent.chmod(0o700)
        with self.assertRaises(ValueError):
            runtime.publish_record(self.root, "python", record)

    def test_service_unreadable_external_ancestor_refused(self):
        record = self.record()
        self.base.chmod(0o700)
        self.commands.clear()
        with self.assertRaises(ValueError):
            runtime.publish_record(self.root, "python", record)
        self.assertFalse(self.commands)

    def test_service_unexecutable_owned_binary_refused(self):
        record = self.record()
        Path(record["python"]).chmod(0o744)
        with self.assertRaises(ValueError):
            runtime.publish_record(self.root, "python", record)

    def test_symlink_internal_valid_escape_dangling_and_record_alias_refused(self):
        record = self.record()
        binary = Path(record["python"])
        alias = binary.parent / "python3"
        alias.symlink_to(binary.name)
        runtime.publish_record(self.root, "python", record)
        record["python"] = str(alias)
        with self.assertRaises(ValueError):
            runtime.publish_record(self.root, "python", record)
        alias.unlink()
        alias.symlink_to(self.base / "outside")
        with self.assertRaises((ValueError, OSError)):
            runtime.validate_record(self.root, "python", "latest")
        (self.base / "outside").write_text("foreign")
        with self.assertRaises(ValueError):
            runtime.validate_record(self.root, "python", "latest")

    def test_cross_component_dependency_link_refused(self):
        record = self.record()
        outside = self.root / "shared-lib"
        outside.mkdir()
        (Path(record["python"]).parent / "lib").symlink_to(outside)
        with self.assertRaises(ValueError):
            runtime.publish_record(self.root, "python", record)

    def test_download_rejects_http_and_https_downgrade(self):
        downloader = ORIGINAL_DOWNLOAD
        with self.assertRaises(ValueError):
            downloader("http://invalid.example/artifact")
        with self.assertRaises(ValueError):
            installer.HTTPSRedirect().redirect_request(
                None, None, 302, "redirect", {}, "http://invalid.example/artifact"
            )

    def test_foreign_record_and_lock_refused(self):
        record = self.record()
        target = self.base / "foreign.json"
        target.write_text(json.dumps(record))
        (self.root / "python.json").symlink_to(target)
        with self.assertRaises(ValueError):
            runtime.publish_record(self.root, "python", record)
        (self.root / "python.json").unlink()
        (self.root / ".python.lock").unlink()
        (self.root / ".python.lock").symlink_to(target)
        with self.assertRaises(ValueError):
            runtime.publish_record(self.root, "python", record)

    def test_installed_matching_reused_without_patch_upgrade(self):
        self.uv()
        self.python("3.13.2")
        selected = installer.provision(self.root, "3.13", "0.8.13")
        self.assertEqual(selected["version"], "3.13.2")
        self.assertFalse(self.downloads)
        self.assertFalse(
            any("install" in argv and "--help" not in argv for argv, _ in self.commands)
        )

    def test_uv_created_lock_and_minor_alias_allow_fresh_install_and_rerun(self):
        selected = installer.provision(self.root, "3.13.4", "0.8.13")
        lock = self.root / "python/.lock"
        alias = self.root / "python/cpython-3.13-linux-x86_64-gnu"
        self.assertEqual(stat.S_IMODE(lock.stat().st_mode), 0o644)
        self.assertTrue(alias.is_symlink())
        self.assertEqual(selected["python"], str(alias.resolve() / "bin/python3.13"))
        record = self.root / "python.json"
        before = record.read_bytes(), record.stat().st_mtime_ns, lock.stat().st_ino
        self.commands.clear()
        self.assertEqual(installer.provision(self.root, "3.13.4", "0.8.13"), selected)
        self.assertEqual(
            before, (record.read_bytes(), record.stat().st_mtime_ns, lock.stat().st_ino)
        )
        self.assertFalse(
            any("install" in argv and "--help" not in argv for argv, _ in self.commands)
        )

    def test_partial_install_uv_lock_is_normalized_without_reinstall(self):
        self.uv()
        binary = self.python("3.13.4")
        alias = self.root / "python/cpython-3.13-linux-x86_64-gnu"
        alias.symlink_to(binary.parent.parent)
        lock = self.root / "python/.lock"
        lock.touch()
        for mode in (0o666, 0o777):
            with self.subTest(mode=oct(mode)):
                lock.chmod(mode)
                inode = lock.stat().st_ino
                selected = installer.provision(self.root, "3.13", "0.8.13")
                self.assertEqual(selected["version"], "3.13.4")
                self.assertEqual(lock.stat().st_ino, inode)
                self.assertEqual(stat.S_IMODE(lock.stat().st_mode), 0o644)
                self.assertFalse(self.downloads)
                self.assertFalse(
                    any(
                        "install" in argv and "--help" not in argv
                        for argv, _ in self.commands
                    )
                )

    def test_uv_lock_foreign_links_content_and_modes_refuse_without_repair(self):
        self.uv()
        self.python("3.13.4")
        lock = self.root / "python/.lock"
        for kind in (
            "owner",
            "symlink",
            "hardlink",
            "directory",
            "fifo",
            "content",
            "mode",
        ):
            with self.subTest(kind=kind):
                target = self.base / f"lock-{kind}"
                target.touch()
                target.chmod(0o666)
                if kind == "symlink":
                    lock.symlink_to(target)
                elif kind == "hardlink":
                    os.link(target, lock)
                elif kind == "directory":
                    lock.mkdir(mode=0o755)
                elif kind == "fifo":
                    os.mkfifo(lock, 0o666)
                else:
                    lock.write_text("foreign" if kind == "content" else "")
                    lock.chmod(0o664 if kind == "mode" else 0o666)
                before = lock.lstat()
                original_fstat = os.fstat

                def metadata(descriptor, kind=kind, original_fstat=original_fstat):
                    info = original_fstat(descriptor)
                    if kind == "owner":
                        values = list(info)
                        values[4] = 12345
                        return os.stat_result(values)
                    return info

                with (
                    patch.object(installer.os, "fstat", side_effect=metadata),
                    self.assertRaises((ValueError, OSError)),
                ):
                    installer.provision(self.root, "3.13", "0.8.13")
                after = lock.lstat()
                self.assertEqual(
                    (before.st_ino, before.st_mode), (after.st_ino, after.st_mode)
                )
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o666)
                self.assertFalse(self.downloads)
                self.assertFalse((self.root / "python.json").exists())
                if kind == "directory":
                    lock.rmdir()
                else:
                    lock.unlink()

    def test_managed_minor_alias_escape_refuses_before_execution(self):
        self.uv()
        (self.root / "python").mkdir(mode=0o755)
        outside = self.root / "node/cpython-3.13.4-linux-x86_64-gnu"
        outside.mkdir(parents=True)
        alias = self.root / "python/cpython-3.13-linux-x86_64-gnu"
        alias.symlink_to(outside)
        with self.assertRaises(ValueError):
            installer.provision(self.root, "3.13", "0.8.13")
        self.assertFalse(self.commands)
        self.assertFalse(self.downloads)

    def test_fresh_checksum_verified_install_no_links_or_home(self):
        selected = installer.provision(self.root, "3.13.4", "0.8.13")
        self.assertEqual(selected["version"], "3.13.4")
        self.assertTrue(any(url.endswith(".sha256") for url in self.downloads))
        for argv, kwargs in self.commands:
            if "install" in argv and "--help" not in argv:
                self.assertIn("--no-bin", argv)
                self.assertNotIn("--force", argv)
                self.assertEqual(
                    kwargs["env"]["UV_PYTHON_INSTALL_DIR"], str(self.root / "python")
                )
                self.assertNotEqual(kwargs["env"]["HOME"], str(Path.home()))

    def test_latest_catalog_reuses_matching_series(self):
        self.uv()
        self.python("3.14.1")
        self.catalog += "cpython-3.15.0rc1-linux-x86_64-gnu <download>\n"
        record = installer.provision(self.root, "latest", "latest")
        self.assertEqual(record["version"], "3.14.1")
        self.assertEqual(record["request"], "latest")

    def test_latest_missing_or_failed_catalog_no_fallback(self):
        self.uv()
        for catalog in ["", "pypy-3.14.1-linux-x86_64 <download>"]:
            self.catalog = catalog
            with self.subTest(catalog=catalog), self.assertRaises(ValueError):
                installer.provision(self.root, "latest", "0.8.13")
        with (
            patch.object(
                installer,
                "uv_command",
                side_effect=subprocess.CalledProcessError(1, "uv"),
            ),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            installer.provision(self.root, "latest", "0.8.13")
        self.assertFalse((self.root / "python.json").exists())

    def test_exact_install_retains_previous_tree(self):
        self.uv()
        old = self.python("3.12.7")
        installer.provision(self.root, "3.13.4", "0.8.13")
        self.assertTrue(old.exists())

    def test_checksum_and_download_failure_no_execution(self):
        for failure in [b"0" * 64, OSError("download failed")]:
            with self.subTest(failure=str(failure)):
                self.commands.clear()
                if isinstance(failure, bytes):

                    def broken(url, failure=failure):
                        return failure if url.endswith(".sha256") else self.archive()
                else:

                    def broken(_url, failure=failure):
                        raise failure

                with (
                    patch.object(installer, "download", side_effect=broken),
                    self.assertRaises((ValueError, OSError)),
                ):
                    installer.provision(self.root, "3.13", "0.8.13")
                self.assertFalse(self.commands)

    def test_foreign_uv_prefix_refuses_instead_of_repair(self):
        self.uv().parent.chmod(0o777)
        with self.assertRaises(ValueError):
            installer.provision(self.root, "3.13", "0.8.13")
        self.assertFalse(self.downloads)

    def test_selected_uv_missing_flags_refused(self):
        self.uv()
        with (
            patch.object(installer, "uv_command", return_value="--install-dir"),
            self.assertRaises(ValueError),
        ):
            installer.provision(self.root, "3.13", "0.8.13")
        self.assertFalse((self.root / "python.json").exists())

    def test_install_failure_and_missing_artifact_refused(self):
        self.uv()
        original = self.command

        def fail(argv, **kwargs):
            if "install" in argv and "--help" not in argv:
                raise subprocess.CalledProcessError(1, argv)
            return original(argv, **kwargs)

        with (
            patch.object(runtime.subprocess, "check_output", side_effect=fail),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            installer.provision(self.root, "3.13", "0.8.13")
        with (
            patch.object(installer, "find_python", return_value=None),
            self.assertRaises(ValueError),
        ):
            installer.provision(self.root, "3.13", "0.8.13")

    def test_cli_only_six_validated_lines_and_fail_closed(self):
        record = self.record()
        runtime.publish_record(self.root, "python", record)
        node_bin = self.root / "node/v22.4.1/bin"
        self.executable(node_bin / "node", "22.4.1", "node")
        runtime.publish_record(
            self.root,
            "node",
            {
                "schema": 1,
                "request": "22",
                "version": "22.4.1",
                "node_bin": str(node_bin),
            },
        )
        args = [
            "runtime.py",
            "validate",
            "--root",
            str(self.root),
            "--python-request",
            "3.13",
            "--node-request",
            "22",
            "--uv-request",
            "0.8.13",
        ]
        output = io.StringIO()
        with patch.object(sys, "argv", args), contextlib.redirect_stdout(output):
            self.assertEqual(runtime.main(), 0)
        self.assertEqual(len(output.getvalue().splitlines()), 6)
        args[-1] = "0.8.14"
        output = io.StringIO()
        with (
            patch.object(sys, "argv", args),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(runtime.main(), 1)
        self.assertEqual(output.getvalue(), "")

    def test_shell_env_conf_precedence_and_capability_skip(self):
        conf = self.base / "bootstrap.conf.yml"
        conf.write_text(
            'capabilities:\n  omnigent: true\nversions:\n  python: "3.13"\n  uv: "0.8.13"\n'
        )
        shell = 'id() { printf "0\\n"; }; exec() { printf "%s\\n" "$@"; }; source "$1"'
        env = {**os.environ, "BOOTSTRAP_CONFIG_FILE": str(conf)}
        env.pop("EE_UV_VERSION", None)
        env.pop("EE_PYTHON_VERSION", None)
        # Restore real subprocess only for this non-privileged shell; exec is mocked.
        with patch.object(
            subprocess, "check_output", self.probe._mock_wraps or REAL_CHECK_OUTPUT
        ):
            output = subprocess.check_output(
                ["bash", "-c", shell, "bash", str(STEP / "run.sh")], env=env, text=True
            )
            self.assertIn("3.13\n", output)
            env["EE_PYTHON_VERSION"] = "3.12.8"
            output = subprocess.check_output(
                ["bash", "-c", shell, "bash", str(STEP / "run.sh")], env=env, text=True
            )
            self.assertIn("3.12.8\n", output)
            conf.write_text("capabilities:\n  omnigent: false\n")
            output = subprocess.check_output(
                ["bash", "-c", shell, "bash", str(STEP / "run.sh")], env=env, text=True
            )
            self.assertIn("skipping", output)
            self.assertNotIn("install.py", output)


REAL_CHECK_OUTPUT = subprocess.check_output
ORIGINAL_DOWNLOAD = installer.download

if __name__ == "__main__":
    unittest.main()
