"""Apply only the audited 0.27.0 private runner native web relay correction."""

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

SOURCE = "runner/tool_dispatch.py"
# Official v0.27.0 raw source, also verified against the released package.
ORIGINAL_SHA256 = "83c1caba953b7c2c2bf523f20a65be316b0e36e598338d84d8933edb602bed63"
OLD = b"    | _FILE_TOOLS\n)\n\n\ndef strip_browser_tool_schemas"
NEW = b"""    | _FILE_TOOLS
    # bootstrap-managed: native web relay v1 (Omnigent 0.27.0 only)
    | _WEB_SEARCH_TOOLS
    | _WEB_READ_TOOLS
    | _WEB_FETCH_TOOLS
)


def strip_browser_tool_schemas"""


def provision(package: Path, version: str, check: bool = False) -> bool:
    """Accept pristine or exactly patched source; atomically preserve its mode."""
    if version != "0.27.0":
        raise ValueError("Unsupported Omnigent version; audit native web API first")
    root = Path(sys.prefix)
    if not owned_tree(root, Path.home()) or not owned_tree(package, root):
        raise ValueError("Vendor package must belong to the private tool interpreter")
    path = package / SOURCE
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        raise ValueError("Refusing symlink vendor path")
    metadata = path.lstat()
    if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1
            or not owned_tree(path, package)):
        raise ValueError("Vendor source must be a single-link user-owned regular file")
    current = path.read_bytes()
    original = current.replace(NEW, OLD) if current.count(NEW) == 1 else current
    if (hashlib.sha256(original).hexdigest() != ORIGINAL_SHA256
            or original.count(OLD) != 1):
        raise ValueError("Unsupported vendor shape: native web API; no files changed")
    desired = original.replace(OLD, NEW)
    compile(desired, str(path), "exec")
    if current == desired:
        return False
    if check:
        return True
    descriptor, name = tempfile.mkstemp(prefix=".bootstrap-native-web-", dir=path.parent)
    candidate = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            if handle.write(desired) != len(desired):
                raise OSError("Incomplete native web candidate write")
            handle.flush()
            os.fchmod(handle.fileno(), stat.S_IMODE(metadata.st_mode))
            os.fsync(handle.fileno())
        os.replace(candidate, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if candidate.exists():
            candidate.unlink()
    return True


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
