"""Offline picker patch tests; vendor sources are copied, never modified."""

import asyncio
import contextlib
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import omnigent

STEP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STEP))
spec = importlib.util.spec_from_file_location("picker", STEP / "provision_picker.py")
picker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(picker)


class PickerTests(unittest.TestCase):
    def setUp(self):
        previous_umask = os.umask(0o077)
        self.addCleanup(os.umask, previous_umask)
        self.root = Path(tempfile.mkdtemp(
            prefix="picker-tests-", dir=Path.home() / ".tmpdir"))
        home = patch.object(Path, "home", return_value=self.root)
        interpreter = patch.object(picker.sys, "prefix", str(self.root))
        home.start()
        interpreter.start()
        self.addCleanup(home.stop)
        self.addCleanup(interpreter.stop)
        for relative in picker.HASHES:
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(omnigent.__file__).parent / relative, target)
            content = target.read_bytes()
            if relative == picker.MAIN:
                for applied in (picker.PATCH, picker.PATCH_V2, picker.LEGACY_PATCH):
                    if content.endswith(applied):
                        target.write_bytes(content[:-len(applied)])
                        break
            elif relative == picker.FALLBACK and content == picker.NEW_FALLBACK:
                target.write_bytes(picker.OLD_FALLBACK)

    def test_checked_install_converges(self):
        before = (self.root / picker.MAIN).read_bytes()
        with patch.object(picker.tempfile, "mkstemp") as stage, \
                patch.object(picker.os, "replace") as publish:
            self.assertTrue(picker.provision(self.root, "0.27.0", check=True))
        stage.assert_not_called()
        publish.assert_not_called()
        self.assertEqual((self.root / picker.MAIN).read_bytes(), before)
        self.assertTrue(picker.provision(self.root, "0.27.0"))
        self.assertFalse(picker.provision(self.root, "0.27.0"))
        self.assertEqual((self.root / picker.FALLBACK).read_bytes(), picker.NEW_FALLBACK)

    def test_unknown_shape_or_version_writes_nothing(self):
        before = (self.root / picker.MAIN).read_bytes()
        with self.assertRaises(ValueError):
            picker.provision(self.root, "0.28.0")
        with (self.root / picker.DIALOG).open("ab") as stream:
            stream.write(b"/* drift */")
        with patch.object(picker.tempfile, "mkstemp") as stage, \
                self.assertRaises(ValueError):
            picker.provision(self.root, "0.27.0")
        stage.assert_not_called()
        self.assertEqual((self.root / picker.MAIN).read_bytes(), before)
        self.assertEqual((self.root / picker.FALLBACK).read_bytes(), picker.OLD_FALLBACK)

    def test_foreign_interpreter_or_writable_parent_writes_nothing(self):
        before = {p: (self.root / p).read_bytes() for p in picker.HASHES}
        (self.root / "other").mkdir()
        with patch.object(picker.sys, "prefix", str(self.root / "other")), \
                self.assertRaises(ValueError):
            picker.provision(self.root, "0.27.0")
        (self.root / "harnesses").chmod(0o777)
        with self.assertRaises(ValueError):
            picker.provision(self.root, "0.27.0")
        self.assertEqual(before, {p: (self.root / p).read_bytes()
                                  for p in picker.HASHES})

    def test_atomic_candidates_preserve_vendor_modes(self):
        modes = {picker.MAIN: 0o750, picker.FALLBACK: 0o640, picker.DIALOG: 0o600}
        for relative, mode in modes.items():
            (self.root / relative).chmod(mode)
        self.assertTrue(picker.provision(self.root, "0.27.0"))
        self.assertEqual(modes, {relative: (self.root / relative).stat().st_mode & 0o777
                                 for relative in modes})
        self.assertFalse(picker.provision(self.root, "0.27.0"))

    def test_failed_candidate_writes_preserve_all_files_and_retry(self):
        pristine = {relative: (self.root / relative).read_bytes()
                    for relative in picker.HASHES}
        fdopen = os.fdopen
        for failure, fail_at in (("short", 1), ("error", 2)):
            with self.subTest(failure=failure, candidate=fail_at):
                for relative, content in pristine.items():
                    (self.root / relative).write_bytes(content)
                before = {relative: ((self.root / relative).read_bytes(),
                                     (self.root / relative).stat().st_ino,
                                     (self.root / relative).stat().st_mode)
                          for relative in picker.HASHES}
                writes = 0

                @contextlib.contextmanager
                def writer(descriptor, mode, fail_at=fail_at, failure=failure):
                    nonlocal writes
                    writes += 1
                    with fdopen(descriptor, mode) as handle:
                        if writes != fail_at:
                            yield handle
                            return

                        def incomplete(data):
                            partial = data[:len(data) // 2]
                            handle.write(partial)
                            if failure == "error":
                                raise OSError("synthetic candidate write failure")
                            return len(partial)

                        yield SimpleNamespace(write=incomplete, flush=handle.flush,
                                              fileno=handle.fileno)

                with patch.object(picker.os, "fdopen", side_effect=writer), \
                        patch.object(picker.os, "replace") as publish, \
                        self.assertRaises(OSError):
                    picker.provision(self.root, "0.27.0")
                publish.assert_not_called()
                self.assertEqual(before, {
                    relative: ((self.root / relative).read_bytes(),
                               (self.root / relative).stat().st_ino,
                               (self.root / relative).stat().st_mode)
                    for relative in picker.HASHES})
                self.assertTrue(picker.provision(self.root, "0.27.0"))
                self.assertFalse(picker.provision(self.root, "0.27.0"))

    def test_interrupted_publication_between_vendor_files_converges(self):
        source = self.root / picker.MAIN
        fallback = self.root / picker.FALLBACK
        original = source.read_bytes()
        replace = os.replace

        def interrupted(candidate, destination):
            self.assertEqual(candidate.parent, destination.parent)
            if destination == fallback:
                raise OSError("synthetic interruption before fallback")
            replace(candidate, destination)

        with patch.object(picker.os, "replace", side_effect=interrupted), \
                self.assertRaisesRegex(OSError, "synthetic interruption"):
            picker.provision(self.root, "0.27.0")
        self.assertEqual(source.read_bytes(), original + picker.PATCH)
        self.assertEqual(fallback.read_bytes(), picker.OLD_FALLBACK)
        # MAIN is an exact recognized revision, not a relaxed source fingerprint.
        self.assertTrue(picker.provision(self.root, "0.27.0", check=True))
        self.assertTrue(picker.provision(self.root, "0.27.0"))
        self.assertEqual(fallback.read_bytes(), picker.NEW_FALLBACK)
        self.assertFalse(picker.provision(self.root, "0.27.0"))

    def test_previous_patch_migrates_without_losing_resolved_models(self):
        source = self.root / picker.MAIN
        source.write_bytes(source.read_bytes() + picker.PATCH_V2)
        (self.root / picker.FALLBACK).write_bytes(picker.NEW_FALLBACK)
        self.assertTrue(picker.provision(self.root, "0.27.0"))
        self.assertFalse(picker.provision(self.root, "0.27.0"))
        namespace = {name: lambda rows: rows for name in (
            "claude_native_model_options", "claude_model_catalog",
            "stored_claude_catalog_rows", "claude_launch_catalog",
            "claude_reprobed_launch_catalog")}
        exec(picker.PATCH, namespace)  # noqa: S102 - source-owned offline patch fixture
        rows = [
            {"id": "sonnet", "model": "claude-sonnet-5-6", "displayName": "Sonnet"},
            {"id": "haiku", "model": "claude-haiku-5-5", "isDefault": True},
        ]
        expected = [{**row, "id": row["model"], "displayName": row["model"]}
                    for row in rows]
        for name in ("claude_native_model_options", "claude_model_catalog",
                     "stored_claude_catalog_rows", "claude_launch_catalog",
                     "claude_reprobed_launch_catalog"):
            self.assertEqual(namespace[name](rows), expected)
        self.assertEqual(rows[0]["id"], "sonnet")

    def test_alias_filter_preserves_exact_rows_default_and_unknown(self):
        rows = [{"id": model, "model": model, "isDefault": index == 6}
                for index, model in enumerate([
                    "sonnet", "sonnet[1m]", "sonnet_5", "haiku", "haiku[1m]",
                    "claude-sonnet-5-6", "claude-haiku-5-5", "FW-GLM-5.3",
                    "opus", "fable"])]
        names = ["claude_native_model_options", "claude_model_catalog",
                 "stored_claude_catalog_rows", "claude_launch_catalog",
                 "claude_reprobed_launch_catalog"]
        namespace = {}
        for name in names:
            if name in {"claude_native_model_options", "stored_claude_catalog_rows"}:
                namespace[name] = lambda value: value
            else:
                async def identity(value):
                    return value
                namespace[name] = identity
        exec(picker.PATCH, namespace)  # noqa: S102 - source-owned offline patch fixture
        for name in names:
            function = namespace[name]
            for value in (None, [], rows):
                result = function(value)
                if asyncio.iscoroutine(result):
                    result = asyncio.run(result)
                if value is None:
                    self.assertIsNone(result)
                else:
                    expected = [{**row, "displayName": row["id"]}
                                if row["id"].startswith("claude-") else row
                                for row in value[5:]] if value else []
                    self.assertEqual(result, expected)
        self.assertTrue(rows[6]["isDefault"])


if __name__ == "__main__":
    unittest.main()
