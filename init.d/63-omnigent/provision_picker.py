"""Apply the audited 0.27.0 native picker correction, never probe or restart."""

import argparse
import hashlib
import importlib.metadata
import importlib.util
import os
import stat
import sys
import tempfile
from pathlib import Path

from provision_codex import owned_tree

MAIN = "harnesses/claude_native/main.py"
ASSETS = "server/static/web-ui/assets/"
FALLBACK = ASSETS + "claudeNativeModels-CHaygpCn.js"
DIALOG = ASSETS + "NewChatDialog-Cnd7UFHg.js"
HASHES = {
    MAIN: "10c2d72b56e539adbdf8f2a38f522d740f7f16b40de64a209934008b111125b0",
    FALLBACK: "e73732b896ebdbe3b0ba4b160c5344521ef76c0e051f98dc99a66077c1a73880",
    DIALOG: "c3870de2981cf3a222a93eb9d522434950d86be753da808dbe0370460ecc9717",
}
OLD_FALLBACK = b"var e=[{id:`fable`,label:`Fable`},{id:`opus`,label:`Opus`},{id:`sonnet`,label:`Sonnet`},{id:`sonnet_5`,label:`Sonnet 5`},{id:`haiku`,label:`Haiku`}];export{e as t};"
NEW_FALLBACK = b"var e=[{id:`fable`,label:`Fable`},{id:`opus`,label:`Opus`}];export{e as t};\n"
LEGACY_PATCH = b'''
# bootstrap-managed: init.d/63-omnigent native picker aliases v1
def _bootstrap_picker_rows(rows):
    if rows is None:
        return None
    return [row for row in rows
            if str(row.get("id", "")).split("[", 1)[0]
            not in {"sonnet", "sonnet_5", "haiku"}]


def _bootstrap_picker_filter(function):
    from functools import wraps
    from inspect import iscoroutinefunction

    if iscoroutinefunction(function):
        @wraps(function)
        async def filtered(*args, **kwargs):
            return _bootstrap_picker_rows(await function(*args, **kwargs))
    else:
        @wraps(function)
        def filtered(*args, **kwargs):
            return _bootstrap_picker_rows(function(*args, **kwargs))
    return filtered


claude_native_model_options = _bootstrap_picker_filter(claude_native_model_options)
claude_model_catalog = _bootstrap_picker_filter(claude_model_catalog)
stored_claude_catalog_rows = _bootstrap_picker_filter(stored_claude_catalog_rows)
claude_launch_catalog = _bootstrap_picker_filter(claude_launch_catalog)
claude_reprobed_launch_catalog = _bootstrap_picker_filter(claude_reprobed_launch_catalog)
'''
PATCH_V2 = LEGACY_PATCH.replace(
    b"native picker aliases v1", b"native picker aliases v2"
).replace(
    b'''    return [row for row in rows
            if str(row.get("id", "")).split("[", 1)[0]
            not in {"sonnet", "sonnet_5", "haiku"}]''',
    b'''    aliases = {"sonnet", "sonnet_5", "haiku"}
    result = []
    for row in rows:
        if str(row.get("id", "")).split("[", 1)[0] in aliases:
            model = row.get("model")
            if (not isinstance(model, str) or not model
                    or model.split("[", 1)[0] in aliases):
                continue
            row = {**row, "id": model}
        result.append(row)
    return result''',
)
PATCH = PATCH_V2.replace(b"native picker aliases v2", b"native picker aliases v3").replace(
    b"        result.append(row)",
    b'''        if str(row.get("id", "")).startswith("claude-"):
            row = {**row, "displayName": row["id"]}
        result.append(row)''',
)


def provision(package: Path, version: str, check: bool = False) -> bool:
    """Validate all inputs before writing; accept only pristine or exact patched bytes."""
    if version != "0.27.0":
        raise ValueError("Unsupported Omnigent version; audit picker sources before activation")
    root = Path(sys.prefix)
    if not owned_tree(root, Path.home()) or not owned_tree(package, root):
        raise ValueError("Vendor package must belong to the private tool interpreter")
    changes = []
    for relative, digest in HASHES.items():
        path = package / relative
        if any(parent.is_symlink() for parent in (path, *path.parents)):
            raise ValueError("Refusing symlink vendor path")
        if not path.is_file() or not owned_tree(path, package):
            raise ValueError("Vendor source must be a user-owned regular file")
        current = path.read_bytes()
        original = current
        if relative == MAIN:
            for applied in (PATCH, PATCH_V2, LEGACY_PATCH):
                if current.endswith(applied):
                    original = current[:-len(applied)]
                    break
        elif relative == FALLBACK and current == NEW_FALLBACK:
            original = OLD_FALLBACK
        if hashlib.sha256(original).hexdigest() != digest:
            raise ValueError(f"Unsupported vendor shape: {relative}; no files changed")
        desired = original
        if relative == MAIN:
            desired += PATCH
            compile(desired, str(path), "exec")
        elif relative == FALLBACK:
            desired = NEW_FALLBACK
        if current != desired:
            changes.append((path, desired, stat.S_IMODE(path.stat().st_mode)))
    if not check:
        staged = []
        try:
            # Finish every candidate before publishing any audited vendor file.
            for path, desired, mode in changes:
                descriptor, name = tempfile.mkstemp(
                    prefix=".bootstrap-picker-", dir=path.parent)
                candidate = Path(name)
                staged.append((path, candidate))
                with os.fdopen(descriptor, "wb") as handle:
                    if handle.write(desired) != len(desired):
                        raise OSError("Incomplete picker candidate write")
                    handle.flush()
                    os.fchmod(handle.fileno(), mode)
                    os.fsync(handle.fileno())
            for path, candidate in staged:
                os.replace(candidate, path)
                directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        finally:
            for _, candidate in staged:
                if candidate.exists():
                    candidate.unlink()
    return bool(changes)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Validate without writing")
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("Run as the non-root Omnigent tool owner")
    spec = importlib.util.find_spec("omnigent")
    if spec is None or spec.origin is None:
        parser.error("Run with the installed Omnigent tool interpreter")
    try:
        changed = provision(Path(spec.origin).parent,
                            importlib.metadata.version("omnigent"), args.check)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")
    print(f"RESULT: {'needed' if args.check else 'changed'}" if changed
          else "RESULT: unchanged")


if __name__ == "__main__":
    main()
