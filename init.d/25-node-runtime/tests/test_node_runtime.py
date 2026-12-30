"""Offline tests exercise the real installer with network/UID/probe boundaries mocked."""

import hashlib
import importlib.util
import io
import json
import os
import stat
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

STEP = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "provision_node", STEP / "provision_node.py"
)
node = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(node)
ORIGINAL_ARCHITECTURE = node.architecture
ORIGINAL_DOWNLOAD = node.download


def index_entry(version, lts="Test", files=None):
    return {
        "version": f"v{version}",
        "lts": lts,
        "files": files if files is not None else ["linux-x64", "linux-arm64"],
    }


def archive(version="22.9.1", extra=None):
    prefix = f"node-v{version}-linux-x64"
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:xz") as target:
        for name, data in {
            "bin/node": b"synthetic executable\n",
            "lib/node_modules/npm/bin/npm-cli.js": b"synthetic npm\n",
            "lib/node_modules/npm/bin/npx-cli.js": b"synthetic npx\n",
        }.items():
            entry = tarfile.TarInfo(f"{prefix}/{name}")
            entry.size = len(data)
            entry.mode = 0o755
            target.addfile(entry, io.BytesIO(data))
        for name in ("npm", "npx"):
            entry = tarfile.TarInfo(f"{prefix}/bin/{name}")
            entry.type = tarfile.SYMTYPE
            entry.linkname = f"../lib/node_modules/npm/bin/{name}-cli.js"
            target.addfile(entry)
        if extra is not None:
            target.addfile(extra, io.BytesIO(b"x") if extra.isfile() else None)
    return output.getvalue()


class NodeRuntimeTests(unittest.TestCase):
    def setUp(self):
        previous_umask = os.umask(0o022)
        self.addCleanup(os.umask, previous_umask)
        self.scratch = Path(
            tempfile.mkdtemp(
                prefix="node-runtime-",
                dir=Path.home() / ".tmpdir",
            )
        )
        self.scratch.chmod(0o755)
        self.root = self.scratch / "runtimes"
        self.index = [
            index_entry("23.3.0", False),
            index_entry("22.9.1"),
            index_entry("22.8.0"),
            index_entry("20.19.0"),
        ]
        self.downloads = []
        self.bad_checksum = False
        self.bad_archive = False
        self.wrong_version = False
        safe_entry = node.runtime._safe_entry
        fstat = os.fstat
        original_lstat = Path.lstat

        def simulated_ancestors(path, *args, **kwargs):
            info = original_lstat(path, *args, **kwargs)
            # Only external private scratch ancestors stand in for traversable /opt.
            if path in {Path.home(), Path.home() / ".tmpdir"}:
                values = list(info)
                values[0] |= 0o005
                return os.stat_result(values)
            return info

        def simulated_entry(path, uid, readable=False):
            # Only fixture paths and their actual ancestors simulate root ownership.
            simulated = (
                path.is_relative_to(self.scratch) or path in self.scratch.parents
            )
            return safe_entry(path, path.lstat().st_uid if simulated else uid, readable)

        def simulated_fstat(fd):
            info = fstat(fd)
            values = {
                name: getattr(info, name)
                for name in dir(info)
                if name.startswith("st_")
            }
            values["st_uid"] = 0
            return SimpleNamespace(**values)

        def probe(command, **kwargs):
            version = self.probe_version(command[0])
            return f"v{version}\n"

        def execute(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, probe(command), "")

        for mock in (
            patch.object(Path, "lstat", simulated_ancestors),
            patch.object(node.os, "geteuid", return_value=0),
            patch.object(node.os, "fstat", side_effect=simulated_fstat),
            patch.object(node.runtime, "_safe_entry", side_effect=simulated_entry),
            patch.object(node, "architecture", return_value="x64"),
            patch.object(node, "download", side_effect=self.fake_download),
            patch.object(node.subprocess, "run", side_effect=execute),
            patch.object(node.subprocess, "check_output", side_effect=probe),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def probe_version(self, executable):
        marker = Path(executable).parent.parent / ".bootstrap-node.json"
        version = json.loads(marker.read_text())["version"]
        return "0.0.0" if self.wrong_version else version

    def fake_download(self, url):
        self.downloads.append(url)
        if url.endswith("index.json"):
            return json.dumps(self.index).encode()
        version = url.split("/")[-2].removeprefix("v")
        data = b"not an archive" if self.bad_archive else archive(version)
        if url.endswith("SHASUMS256.txt"):
            digest = "0" * 64 if self.bad_checksum else hashlib.sha256(data).hexdigest()
            return f"{digest}  node-v{version}-linux-x64.tar.xz\n".encode()
        return data

    def test_version_selection(self):
        for request, expected in (
            ("latest", "22.9.1"),
            ("22", "22.9.1"),
            ("22.8", "22.8.0"),
            ("23.3.0", "23.3.0"),
        ):
            with self.subTest(request=request):
                self.assertEqual(
                    node.select_version(self.index, request, "x64"), expected
                )
        with self.assertRaises(ValueError):
            node.select_version(self.index, "999", "x64")

    def test_official_prereleases_are_skipped_in_mixed_index(self):
        self.index.insert(0, index_entry("27.0.0-alpha.0.5.0", False))
        self.index.insert(1, index_entry("22.10.0-rc.1", "Test"))
        for request, expected in (("latest", "22.9.1"), ("22", "22.9.1")):
            with self.subTest(request=request):
                self.assertEqual(
                    node.select_version(self.index, request, "x64"), expected
                )
        for request in ("27", "22.10", "27.0.0", "27.0.0-alpha.0.5.0"):
            with self.subTest(request=request), self.assertRaises(ValueError):
                node.select_version(self.index, request, "x64")
        selected = node.provision("latest", self.root)
        self.assertEqual(selected["version"], "22.9.1")
        self.assertFalse(any("alpha" in url or "rc.1" in url for url in self.downloads))

    def test_malformed_versions_and_prerelease_metadata_still_refuse(self):
        invalid = [
            index_entry("garbage", False),
            index_entry("27.0.0-", False),
            index_entry("27.0.0-alpha..1", False),
            index_entry("27.0.0-alpha.1", True),
            index_entry("27.0.0-alpha.1", False, files="linux-x64"),
            {"version": None, "lts": False, "files": ["linux-x64"]},
        ]
        for entry in invalid:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                node.select_version([entry, *self.index], "latest", "x64")

    def test_invalid_index_and_requests(self):
        for index in (
            {},
            [],
            [index_entry("22.9.1-rc.1")],
            [index_entry("22.9.1", True)],
            [{"version": "v22.9.1"}],
        ):
            with self.subTest(index=index), self.assertRaises(ValueError):
                node.select_version(index, "latest", "x64")
        for request in ("lts/*", "22;false", "", "22.0.0.0"):
            with self.subTest(request=request), self.assertRaises(ValueError):
                node.select_version(self.index, request, "x64")
        with self.assertRaises(ValueError):
            node.select_version([index_entry("23.3.0", False)], "latest", "x64")

    def test_platform_selection(self):
        index = [index_entry("24.1.0", files=["linux-x64"]), index_entry("22.9.1")]
        self.assertEqual(node.select_version(index, "latest", "arm64"), "22.9.1")
        with (
            patch.object(node.platform, "system", return_value="Linux"),
            patch.object(node.platform, "machine", return_value="aarch64"),
        ):
            self.assertEqual(ORIGINAL_ARCHITECTURE(), "arm64")
        with (
            patch.object(node.platform, "system", return_value="Darwin"),
            self.assertRaises(ValueError),
        ):
            ORIGINAL_ARCHITECTURE()

    def test_install_exact_record_and_immutable_paths(self):
        record = node.provision("latest", self.root)
        self.assertEqual(
            record,
            {
                "schema": 1,
                "request": "latest",
                "version": "22.9.1",
                "node_bin": str(self.root / "node/v22.9.1/bin"),
            },
        )
        self.assertEqual(stat.S_IMODE((self.root / "node.json").stat().st_mode), 0o644)
        for path in (self.root / "node/v22.9.1").rglob("*"):
            if not path.is_symlink():
                self.assertFalse(path.stat().st_mode & 0o022)
        self.assertTrue((self.root / "node/v22.9.1/bin/npm").is_file())

    def test_unchanged_rerun_and_old_retention(self):
        node.provision("22.8.0", self.root)
        old = self.root / "node/v22.8.0"
        node.provision("latest", self.root)
        selected = self.root / "node.json"
        before = selected.stat().st_mtime_ns
        self.downloads.clear()
        node.provision("latest", self.root)
        self.assertEqual(selected.stat().st_mtime_ns, before)
        self.assertEqual(self.downloads, [node.BASE_URL + "index.json"])
        self.assertTrue(old.is_dir())

    def test_exact_retained_install_is_offline_and_updates_request(self):
        node.provision("latest", self.root)
        install = self.root / "node/v22.9.1"
        marker = (install / ".bootstrap-node.json").read_bytes()
        inode = install.stat().st_ino
        with patch.object(node, "download", side_effect=AssertionError("network")):
            record = node.provision("v22.9.1", self.root)
            self.assertEqual(record["request"], "v22.9.1")
            selected = self.root / "node.json"
            mtime = selected.stat().st_mtime_ns
            node.provision("v22.9.1", self.root)
            self.assertEqual(selected.stat().st_mtime_ns, mtime)
        self.assertEqual(install.stat().st_ino, inode)
        self.assertEqual((install / ".bootstrap-node.json").read_bytes(), marker)

    def test_exact_tampered_provenance_refuses_without_network(self):
        node.provision("22.9.1", self.root)
        selected = (self.root / "node.json").read_bytes()
        marker = self.root / "node/v22.9.1/.bootstrap-node.json"
        marker.write_text("{}")
        with (
            patch.object(node, "download", side_effect=AssertionError("network")),
            patch.object(node.subprocess, "check_output", return_value="v22.9.1\n"),
            self.assertRaises(ValueError),
        ):
            node.provision("22.9.1", self.root)
        self.assertEqual((self.root / "node.json").read_bytes(), selected)

    def test_failed_attempts_clean_staging_and_retry(self):
        node.provision("20.19.0", self.root)
        selected = (self.root / "node.json").read_bytes()
        original_verify = node.verify_install
        for operation in ("extract", "verify", "rename"):

            def fail_extract(data, destination, prefix):
                (destination / "partial").write_bytes(b"partial extraction")
                raise OSError("extraction interrupted")

            def fail_verify(install, *args):
                if install.name.startswith(".node-stage-"):
                    raise ValueError("verification failed")
                return original_verify(install, *args)

            mock = {
                "extract": patch.object(node, "extract", side_effect=fail_extract),
                "verify": patch.object(node, "verify_install", side_effect=fail_verify),
                "rename": patch.object(Path, "rename", side_effect=OSError("rename")),
            }[operation]
            with self.subTest(operation=operation), mock:
                for _ in range(2):
                    with self.assertRaises((OSError, ValueError)):
                        node.provision("22.9.1", self.root)
                    self.assertEqual(
                        list((self.root / "node").glob(".node-stage-*")), []
                    )
                    self.assertEqual(
                        list((self.root / "node").glob(".node-attempt-*.json")), []
                    )
                    self.assertEqual((self.root / "node.json").read_bytes(), selected)
        record = node.provision("22.9.1", self.root)
        self.assertEqual(record["version"], "22.9.1")

    def test_abandoned_stage_cleanup_does_not_follow_links(self):
        node.provision("20.19.0", self.root)
        stage = node.new_stage(self.root / "node")
        outside = self.scratch / "outside"
        outside.write_bytes(b"retained")
        (stage / "link").symlink_to(outside)
        (stage / "dangling").symlink_to("missing")
        node.provision("20.19.0", self.root)
        self.assertFalse(stage.exists())
        self.assertEqual(outside.read_bytes(), b"retained")

    def test_unsafe_abandoned_stage_refuses_without_cleanup(self):
        node.provision("20.19.0", self.root)
        store = self.root / "node"
        stage = node.new_stage(store)
        unsafe = stage / "partial"
        unsafe.write_bytes(b"preserved")
        unsafe.chmod(0o666)
        with self.assertRaises(ValueError):
            node.provision("20.19.0", self.root)
        self.assertEqual(unsafe.read_bytes(), b"preserved")
        unsafe.chmod(0o644)
        alias = store / ".node-stage-alias"
        alias.symlink_to(stage)
        with self.assertRaises(ValueError):
            node.provision("20.19.0", self.root)
        self.assertTrue(alias.is_symlink())
        self.assertTrue(stage.exists())

    def test_hardlinked_staging_file_refuses(self):
        node.provision("20.19.0", self.root)
        stage = node.new_stage(self.root / "node")
        outside = self.scratch / "retained"
        outside.write_bytes(b"retained")
        os.link(outside, stage / "partial")
        with self.assertRaises(ValueError):
            node.provision("20.19.0", self.root)
        self.assertTrue((stage / "partial").exists())
        self.assertEqual(outside.read_bytes(), b"retained")

    def test_unmarked_root_owned_stage_is_preserved(self):
        node.provision("20.19.0", self.root)
        stage = self.root / "node/.node-stage-foreign"
        stage.mkdir(mode=0o755)
        (stage / "foreign").write_bytes(b"preserved")
        with self.assertRaisesRegex(ValueError, "Unmarked"):
            node.provision("20.19.0", self.root)
        self.assertEqual((stage / "foreign").read_bytes(), b"preserved")

    def test_same_filesystem_bind_mount_refuses_before_tree_deletion(self):
        node.provision("20.19.0", self.root)
        stage = node.new_stage(self.root / "node")
        bound = stage / "bound"
        bound.mkdir(mode=0o755)
        (bound / "source").write_bytes(b"preserved")
        read_text = Path.read_text
        evidence = (
            "1 0 8:1 / / rw - ext4 /dev/test rw\n"
            f"2 1 8:1 /source {bound} rw - ext4 /dev/test rw\n"
        )

        def read_mountinfo(path, *args, **kwargs):
            if path == Path("/proc/self/mountinfo"):
                return evidence
            return read_text(path, *args, **kwargs)

        with (
            patch.object(Path, "read_text", read_mountinfo),
            patch.object(node.shutil, "rmtree") as remove,
            self.assertRaisesRegex(ValueError, "Mounted Node staging tree"),
        ):
            node.provision("20.19.0", self.root)
        remove.assert_not_called()
        self.assertEqual((bound / "source").read_bytes(), b"preserved")

    def test_mount_evidence_unavailable_or_malformed_refuses(self):
        for evidence in ("", "malformed", "1 0 8:1 / /bad\\999 rw - ext4 dev rw"):
            with (
                self.subTest(evidence=evidence),
                patch.object(Path, "read_text", return_value=evidence),
                self.assertRaises(ValueError),
            ):
                node.mountpoints()
        with (
            patch.object(Path, "read_text", side_effect=OSError("unavailable")),
            self.assertRaises(OSError),
        ):
            node.mountpoints()

    def test_mountinfo_decodes_canonical_escaped_mountpoint(self):
        with patch.object(
            Path,
            "read_text",
            return_value="1 0 8:1 / / rw - ext4 dev rw\n"
            "2 1 8:1 /source /escaped\\040mount rw - ext4 dev rw\n"
            "3 1 0:4 net:[123] /namespace rw - nsfs nsfs rw\n",
        ):
            self.assertIn(Path("/escaped mount"), node.mountpoints())

    def test_symlink_attempt_receipt_refuses(self):
        node.provision("20.19.0", self.root)
        stage = node.new_stage(self.root / "node")
        receipt = next((self.root / "node").glob(".node-attempt-*.json"))
        retained = self.scratch / "foreign-receipt"
        receipt.rename(retained)
        receipt.symlink_to(retained)
        with self.assertRaises(ValueError):
            node.provision("20.19.0", self.root)
        self.assertTrue(stage.exists())
        self.assertTrue(receipt.is_symlink())

    def test_attempt_receipt_tampering_and_links_refuse(self):
        node.provision("20.19.0", self.root)
        stage = node.new_stage(self.root / "node")
        receipt = next((self.root / "node").glob(".node-attempt-*.json"))
        original = receipt.read_bytes()
        for data in ("{}", '{"schema":true,"stage":"wrong"}'):
            receipt.write_text(data)
            with self.assertRaises(ValueError):
                node.provision("20.19.0", self.root)
            self.assertTrue(stage.exists())
        receipt.write_bytes(original)
        os.link(receipt, self.scratch / "linked-receipt")
        with self.assertRaises(ValueError):
            node.provision("20.19.0", self.root)
        self.assertTrue(stage.exists())

    def test_stage_creation_failures_cleanup_own_state_and_retry(self):
        node.provision("20.19.0", self.root)
        before = (self.root / "node.json").read_bytes()
        fdopen = os.fdopen
        mkdir = Path.mkdir
        chmod = Path.chmod

        class FailingStream:
            def __init__(self, stream, operation):
                self.stream = stream
                self.operation = operation

            def __enter__(self):
                self.stream.__enter__()
                return self

            def __exit__(self, *args):
                return self.stream.__exit__(*args)

            def fileno(self):
                return self.stream.fileno()

            def write(self, data):
                if self.operation == "write":
                    self.stream.write(data[:1])
                    raise OSError("receipt write failed")
                return self.stream.write(data)

            def flush(self):
                if self.operation == "flush":
                    raise OSError("receipt flush failed")
                return self.stream.flush()

        for operation in ("write", "flush", "fsync", "mkdir", "chmod"):
            with self.subTest(operation=operation):

                def open_stream(fd, mode="r", *, operation=operation, **kwargs):
                    stream = fdopen(fd, mode, **kwargs)
                    if mode == "w" and operation in {"write", "flush"}:
                        return FailingStream(stream, operation)
                    return stream

                def fail_mkdir(path, *args, **kwargs):
                    if path.name.startswith(".node-stage-"):
                        raise OSError("stage mkdir failed")
                    return mkdir(path, *args, **kwargs)

                def fail_chmod(path, *args, **kwargs):
                    if path.name.startswith(".node-stage-"):
                        raise OSError("stage chmod failed")
                    return chmod(path, *args, **kwargs)

                mock = {
                    "write": patch.object(node.os, "fdopen", side_effect=open_stream),
                    "flush": patch.object(node.os, "fdopen", side_effect=open_stream),
                    "fsync": patch.object(
                        node.os, "fsync", side_effect=OSError("fsync")
                    ),
                    "mkdir": patch.object(Path, "mkdir", fail_mkdir),
                    "chmod": patch.object(Path, "chmod", fail_chmod),
                }[operation]
                with mock, self.assertRaises(OSError):
                    node.provision("22.9.1", self.root)
                store = self.root / "node"
                self.assertEqual(list(store.glob(".node-stage-*")), [])
                self.assertEqual(list(store.glob(".node-attempt-*.json")), [])
                self.assertEqual((self.root / "node.json").read_bytes(), before)
                # A fresh attempt succeeds after each injected creation failure.
                stage = node.new_stage(store)
                self.assertTrue(stage.is_dir())
                node.clean_stages(store, self.root)
        self.assertEqual(node.provision("22.9.1", self.root)["version"], "22.9.1")

    def test_independently_malformed_receipt_is_never_creation_cleanup(self):
        node.provision("20.19.0", self.root)
        receipt = self.root / "node/.node-attempt-foreign.json"
        receipt.write_text('{"partial":')
        receipt.chmod(0o644)
        with self.assertRaises(ValueError):
            node.provision("22.9.1", self.root)
        self.assertEqual(receipt.read_text(), '{"partial":')

    def test_checksum_and_archive_failures_preserve_selection(self):
        node.provision("20.19.0", self.root)
        before = (self.root / "node.json").read_bytes()
        for attribute in ("bad_checksum", "bad_archive", "wrong_version"):
            setattr(self, attribute, True)
            with (
                self.subTest(failure=attribute),
                self.assertRaises(
                    (ValueError, tarfile.TarError),
                ),
            ):
                node.provision("latest", self.root)
            setattr(self, attribute, False)
            self.assertEqual((self.root / "node.json").read_bytes(), before)
            self.assertFalse((self.root / "node/v22.9.1").exists())

    def test_index_download_failure_preserves_selection(self):
        node.provision("20.19.0", self.root)
        before = (self.root / "node.json").read_bytes()
        with (
            patch.object(node, "download", side_effect=OSError("offline failure")),
            self.assertRaises(OSError),
        ):
            node.provision("latest", self.root)
        self.assertEqual((self.root / "node.json").read_bytes(), before)

    def test_foreign_install_and_writable_tree_refuse(self):
        self.root.mkdir(mode=0o755)
        (self.root / "node").mkdir(mode=0o755)
        (self.root / "node/v22.9.1").mkdir(mode=0o755)
        with self.assertRaises(FileNotFoundError):
            node.provision("latest", self.root)
        self.assertFalse((self.root / "node.json").exists())
        node.provision("20.19.0", self.root)
        (self.root / "node/v20.19.0/bin/node").chmod(0o777)
        with self.assertRaises(ValueError):
            node.provision("20.19.0", self.root)

    def test_foreign_uid_and_lock_links_refuse(self):
        self.root.mkdir(mode=0o755)
        with (
            patch.object(
                node.os,
                "fstat",
                return_value=SimpleNamespace(
                    st_uid=12345,
                    st_mode=stat.S_IFREG | 0o644,
                ),
            ),
            self.assertRaises(ValueError),
        ):
            node.provision("latest", self.root)
        root2 = self.scratch / "other"
        root2.mkdir(mode=0o755)
        (root2 / ".node-install.lock").symlink_to(self.scratch / "foreign")
        with self.assertRaises(OSError):
            node.provision("latest", root2)

    def test_malformed_record_is_not_replaced(self):
        self.root.mkdir(mode=0o755)
        record = self.root / "node.json"
        record.write_text("{}")
        record.chmod(0o644)
        with self.assertRaises(ValueError):
            node.provision("latest", self.root)
        self.assertEqual(record.read_text(), "{}")

    def test_extraction_rejects_escape_links_and_special_files(self):
        prefix = "node-v22.9.1-linux-x64"
        for name, kind, link in (
            ("../escape", tarfile.REGTYPE, ""),
            (f"{prefix}/bad", tarfile.SYMTYPE, "/etc/passwd"),
            (f"{prefix}/bad", tarfile.SYMTYPE, "../../escape"),
            (f"{prefix}/bad", tarfile.SYMTYPE, "missing"),
            (f"{prefix}/bad", tarfile.LNKTYPE, f"{prefix}/bin/node"),
            (f"{prefix}/bad", tarfile.FIFOTYPE, ""),
        ):
            member = tarfile.TarInfo(name)
            member.type = kind
            member.linkname = link
            destination = Path(tempfile.mkdtemp(prefix="extract-", dir=self.scratch))
            with (
                self.subTest(name=name, kind=kind),
                self.assertRaises(
                    (ValueError, FileNotFoundError),
                ),
            ):
                node.extract(archive(extra=member), destination, prefix)

    def test_https_trust_boundary(self):
        for url in (
            "http://nodejs.org/dist/index.json",
            "https://evil.test/dist/a",
            "https://nodejs.org@evil.test/dist/a",
            "https://nodejs.org/a",
            "https://nodejs.org/dist/a?token=x",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                node.trusted_url(url)
        node.trusted_url(node.BASE_URL + "index.json")

    def test_download_and_redirect_enforce_trust(self):
        response = io.BytesIO(b"synthetic index")
        response.geturl = lambda: node.BASE_URL + "index.json"
        opener = SimpleNamespace(open=lambda url, timeout: response)
        with patch.object(node.urllib.request, "build_opener", return_value=opener):
            self.assertEqual(
                ORIGINAL_DOWNLOAD(node.BASE_URL + "index.json"), b"synthetic index"
            )
        response = io.BytesIO(b"untrusted")
        response.geturl = lambda: "https://foreign.test/dist/index.json"
        with (
            patch.object(node.urllib.request, "build_opener", return_value=opener),
            self.assertRaises(ValueError),
        ):
            ORIGINAL_DOWNLOAD(node.BASE_URL + "index.json")
        with self.assertRaises(ValueError):
            node.OfficialRedirect().redirect_request(
                None, None, 302, "redirect", {}, "http://nodejs.org/dist/index.json"
            )

    def test_download_does_not_inherit_ambient_proxies(self):
        response = io.BytesIO(b"synthetic index")
        response.geturl = lambda: node.BASE_URL + "index.json"
        opener = SimpleNamespace(open=lambda url, timeout: response)
        with (
            patch.dict(
                os.environ, {"HTTPS_PROXY": "http://proxy.example.invalid:8080"}
            ),
            patch.object(
                node.urllib.request, "build_opener", return_value=opener
            ) as build,
        ):
            self.assertEqual(
                ORIGINAL_DOWNLOAD(node.BASE_URL + "index.json"), b"synthetic index"
            )
        proxy, redirect = build.call_args.args
        self.assertEqual(proxy.proxies, {})
        self.assertIsInstance(redirect, node.OfficialRedirect)

    def test_missing_and_duplicate_checksums(self):
        data = archive()
        name = "node-v22.9.1-linux-x64.tar.xz"
        line = f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode()
        for sums in (b"", line + line, b"malformed checksum\n"):
            with self.subTest(sums=sums), self.assertRaises(ValueError):
                node.checksum(sums, name, data)

    def test_failed_install_publication_retains_selection(self):
        node.provision("20.19.0", self.root)
        before = (self.root / "node.json").read_bytes()
        with (
            patch.object(Path, "rename", side_effect=OSError("install failed")),
            self.assertRaises(OSError),
        ):
            node.provision("22.8", self.root)
        self.assertEqual((self.root / "node.json").read_bytes(), before)
        self.assertFalse((self.root / "node/v22.8.0").exists())
        record = node.provision("22.8", self.root)
        self.assertEqual(record["request"], "22.8")
        self.assertEqual(record["version"], "22.8.0")
        self.assertTrue((self.root / "node/v20.19.0").is_dir())

    def test_install_alias_and_link_ancestor_refuse(self):
        node.provision("20.19.0", self.root)
        (self.root / "node/v22.9.1").symlink_to(self.root / "node/v20.19.0")
        with self.assertRaises(ValueError):
            node.provision("latest", self.root)
        member = tarfile.TarInfo("node-v22.9.1-linux-x64/bin")
        member.type = tarfile.SYMTYPE
        member.linkname = "lib"
        destination = Path(tempfile.mkdtemp(prefix="extract-", dir=self.scratch))
        with self.assertRaises(ValueError):
            node.extract(archive(extra=member), destination, "node-v22.9.1-linux-x64")

    def test_nonroot_refuses(self):
        with (
            patch.object(node.os, "geteuid", return_value=1001),
            self.assertRaises(ValueError),
        ):
            node.provision("latest", self.root)
        self.assertFalse(self.root.exists())

    def test_probe_failure_reports_streams_and_retains_selection(self):
        node.provision("20.19.0", self.root)
        before = (self.root / "node.json").read_bytes()
        provision = node.provision
        stderr = io.StringIO()
        failure = subprocess.CalledProcessError(
            127,
            ["node", "--version"],
            output="loader startup failed\n",
            stderr="libstdc++.so: cannot open shared object file\n",
        )
        with (
            patch.object(node.subprocess, "check_output", side_effect=failure) as probe,
            patch.object(
                node, "provision", side_effect=lambda r: provision(r, self.root)
            ),
            patch.object(node.sys, "argv", ["provision_node"]),
            redirect_stderr(stderr),
        ):
            self.assertEqual(node.main(), 1)
        message = stderr.getvalue()
        self.assertIn("node version probe", message)
        self.assertIn("exit status 127", message)
        self.assertIn("stdout: loader startup failed", message)
        self.assertIn("stderr: libstdc++.so", message)
        self.assertEqual(probe.call_args.kwargs["stderr"], subprocess.PIPE)
        self.assertEqual(
            set(probe.call_args.kwargs["env"]),
            {"PATH", "HOME", "PYTHONDONTWRITEBYTECODE"},
        )
        self.assertEqual((self.root / "node.json").read_bytes(), before)

    def test_probe_timeout_screens_and_bounds_diagnostics(self):
        record = node.provision("20.19.0", self.root)
        executable = Path(record["node_bin"]) / "node"
        failure = subprocess.TimeoutExpired(
            ["node", "--version"],
            30,
            output=b"waiting for loader\n",
            stderr=b"TOKEN=synthetic-private\nhttps://user:private@example.invalid\n"
            + b"x" * 10000,
        )
        with (
            patch.object(node.subprocess, "check_output", side_effect=failure),
            self.assertRaises(ValueError) as caught,
        ):
            node.runtime.actual_version(executable, "node")
        message = str(caught.exception)
        self.assertIn("timed out after 30 seconds", message)
        self.assertIn("waiting for loader", message)
        self.assertIn("[sensitive diagnostic omitted]", message)
        self.assertNotIn("synthetic-private", message)
        self.assertNotIn("user:private", message)
        self.assertLess(len(message), 3000)

    def test_probe_start_failure_and_invalid_output_have_context(self):
        record = node.provision("20.19.0", self.root)
        executable = Path(record["node_bin"]) / "node"
        for result in (OSError(8, "Exec format error"), "unexpected version\n"):
            kwargs = (
                {"side_effect": result}
                if isinstance(result, OSError)
                else {"return_value": result}
            )
            with (
                self.subTest(result=result),
                patch.object(node.subprocess, "check_output", **kwargs),
                self.assertRaises(ValueError) as caught,
            ):
                node.runtime.actual_version(executable, "node")
            self.assertIn(str(executable), str(caught.exception))
            self.assertIn(
                "OS error 8" if isinstance(result, OSError) else "unexpected version",
                str(caught.exception),
            )

    def test_cli_restrictive_umask_and_private_lock_refusal(self):
        provision = node.provision
        stdout, stderr = io.StringIO(), io.StringIO()
        previous_umask = os.umask(0o077)
        try:
            with (
                patch.object(
                    node,
                    "provision",
                    side_effect=lambda request: provision(request, self.root),
                ),
                patch.object(
                    node.sys, "argv", ["provision_node", "--request", "20.19.0"]
                ),
                redirect_stdout(stdout),
                redirect_stderr(stderr),
            ):
                self.assertEqual(node.main(), 0)
                record = self.root / "node.json"
                before, mtime = record.read_bytes(), record.stat().st_mtime_ns
                for name in (".node-install.lock", ".node.lock", "node.json"):
                    self.assertEqual(
                        stat.S_IMODE((self.root / name).stat().st_mode), 0o644
                    )
                os.umask(0o077)
                self.assertEqual(node.main(), 0)
                self.assertEqual(record.read_bytes(), before)
                self.assertEqual(record.stat().st_mtime_ns, mtime)
                self.assertFalse(
                    any(
                        path.name.startswith(".node-stage-")
                        for path in (self.root / "node").iterdir()
                    )
                )
                for name in (".node.lock", ".node-install.lock"):
                    lock = self.root / name
                    lock.chmod(0o600)
                    os.umask(0o077)
                    self.assertEqual(node.main(), 1)
                    self.assertEqual(stat.S_IMODE(lock.stat().st_mode), 0o600)
                    self.assertEqual(record.read_bytes(), before)
                    self.assertEqual(record.stat().st_mtime_ns, mtime)
                    # Test setup restores this synthetic lock, never production code.
                    lock.chmod(0o644)
                os.umask(0o077)
                self.assertEqual(node.main(), 0)
                self.assertEqual(record.read_bytes(), before)
        finally:
            os.umask(previous_umask)

    def test_shell_capability_and_precedence(self):
        # The real common root check is mocked at id; exec is a shell stub.
        config = self.scratch / "host.conf.yml"
        config.write_text(
            'capabilities:\n  omnigent: false\nversions:\n  node: "22.8"\n'
        )
        harness = """
id() { printf '0\\n'; }
exec() { printf 'INVOKED:%s\\n' "$*"; }
source "$1"
"""
        env = {**os.environ, "BOOTSTRAP_CONFIG_FILE": str(config)}
        env.pop("EE_NODE_VERSION", None)
        # Use the real shell subprocess, not the executable probe mock.
        result = ORIGINAL_RUN(
            ["bash", "-c", harness, "bash", str(STEP / "run.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("Skipping", result.stdout)
        self.assertNotIn("INVOKED", result.stdout)
        config.write_text(
            'capabilities:\n  docker: true\n  omnigent: true\nversions:\n  node: "22.8"\n'
        )
        for override, expected in ((None, "22.8"), ("20.19.0", "20.19.0")):
            if override is not None:
                env["EE_NODE_VERSION"] = override
            result = ORIGINAL_RUN(
                ["bash", "-c", harness, "bash", str(STEP / "run.sh")],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn(f"--request {expected}", result.stdout)
        config.write_text("capabilities:\n  docker: true\n  omnigent: true\n")
        env.pop("EE_NODE_VERSION", None)
        result = ORIGINAL_RUN(
            ["bash", "-c", harness, "bash", str(STEP / "run.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("--request latest", result.stdout)
        self.assertFalse((STEP / ".requires").exists())
        for capabilities, success, invoked in (
            ("  playwright: true\n", True, True),
            ("  playwright: true\n  omnigent: true\n", False, False),
            ("  omnigent: true\n", False, False),
            ("  playwright: true\n  omnigent: true\n  docker: true\n", True, True),
            ("  playwright: false\n", True, False),
            ("  playwright: yes\n", False, False),
            ("  unknown: true\n", False, False),
            ("  playwright: true\n  playwright: false\n", False, False),
        ):
            config.write_text("capabilities:\n" + capabilities)
            result = ORIGINAL_RUN(
                ["bash", "-c", harness, "bash", str(STEP / "run.sh")],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            with self.subTest(capabilities=capabilities):
                self.assertEqual(result.returncode == 0, success, result.stderr)
                self.assertEqual("INVOKED" in result.stdout, invoked)
        config.unlink()
        result = ORIGINAL_RUN(
            ["bash", "-c", harness, "bash", str(STEP / "run.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)


ORIGINAL_RUN = subprocess.run

if __name__ == "__main__":
    unittest.main()
