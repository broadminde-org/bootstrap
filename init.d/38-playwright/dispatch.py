"""Root-owned dispatcher; selection is data, never code or shell input."""

import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path


def main() -> None:
    if os.geteuid() == 0:
        raise ValueError("non-root consumer required")
    root = Path("/opt/bootstrap/playwright")
    selection = root / "selection.json"
    for entry in (selection, *selection.parents):
        info = entry.lstat()
        if (
            info.st_uid != 0
            or info.st_mode & 0o022
            or stat.S_ISLNK(info.st_mode)
            or (entry.is_file() and info.st_nlink != 1)
        ):
            raise ValueError("unsafe selection path")
    record = json.loads(selection.read_text())
    identity = record["launcher"]["root"]
    path = Path(identity)
    if path.parent != root / "launchers" or not re.fullmatch("[a-f0-9]{64}", path.name):
        raise ValueError("invalid launcher root")
    for entry in (path / "playwright.py", path / "runtime.py", path, path.parent):
        info = entry.lstat()
        if (
            info.st_uid != 0
            or info.st_mode & 0o022
            or stat.S_ISLNK(info.st_mode)
            or info.st_mode & 0o7000
        ):
            raise ValueError("unsafe launcher path")
    for name in ("playwright.py", "runtime.py", "smoke.cjs"):
        if (
            hashlib.sha256((path / name).read_bytes()).hexdigest()
            != record["launcher"]["sha256"][name]
        ):
            raise ValueError("launcher digest mismatch")
    os.execve(
        "/usr/bin/python3",
        ["/usr/bin/python3", "-I", str(path / "playwright.py"), *sys.argv[1:]],
        {},
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Shared Playwright refused: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
