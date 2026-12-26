"""Offline picker patch tests; vendor sources are copied, never modified."""

import asyncio
import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

import omnigent

STEP = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("picker", STEP / "provision_picker.py")
picker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(picker)


class PickerTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(
            prefix="picker-tests-", dir=Path.home() / ".tmpdir")
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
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
        self.assertTrue(picker.provision(self.root, "0.27.0", check=True))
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
        with self.assertRaises(ValueError):
            picker.provision(self.root, "0.27.0")
        self.assertEqual((self.root / picker.MAIN).read_bytes(), before)
        self.assertEqual((self.root / picker.FALLBACK).read_bytes(), picker.OLD_FALLBACK)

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
