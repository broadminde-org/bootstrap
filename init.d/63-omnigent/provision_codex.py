#!/usr/bin/env python3
"""Provision only Omnigent's native Codex CLI, without auth or model calls."""

import argparse
import contextlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def owned_tree(path: Path, root: Path) -> bool:
    if not path.is_relative_to(root):
        return False
    while True:
        if path.is_symlink() or path.stat().st_uid != os.getuid():
            return False
        if path == root:
            return True
        path = path.parent


@contextlib.contextmanager
def screened_output():
    """Suppress third-party diagnostics, including inherited installer FDs."""
    with tempfile.TemporaryFile(dir=Path.home() / ".tmpdir") as output:
        sys.stdout.flush()
        sys.stderr.flush()
        saved = [os.dup(fd) for fd in (1, 2)]
        try:
            for fd in (1, 2):
                os.dup2(output.fileno(), fd)
            yield
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            for fd, backup in zip((1, 2), saved):
                os.dup2(backup, fd)
                os.close(backup)


def provision(node_bin: Path) -> bool:
    from omnigent.onboarding import harness_install as api

    for name in (
        "harness_cli_installed", "try_install_harness_cli",
        "invalidate_harness_probe_caches", "harness_cli_binary",
        "harness_install_command",
    ):
        if not callable(getattr(api, name, None)):
            raise RuntimeError("api")
    prefix = node_bin.parent
    home = Path.home()
    if os.geteuid() == 0:
        raise RuntimeError("deploy user required")
    if prefix.parent != home / ".nvm/versions/node":
        raise RuntimeError("prefix")
    if not owned_tree(node_bin, home):
        raise RuntimeError("ownership")
    if os.environ.get("PATH", "").split(os.pathsep)[0] != str(node_bin):
        raise RuntimeError("selected node PATH")
    npm = node_bin / "npm"
    if not npm.is_file() or not os.access(npm, os.X_OK):
        raise RuntimeError("npm")
    if not owned_tree(npm.resolve(), prefix):
        raise RuntimeError("npm ownership")
    selected = subprocess.run(
        [str(npm), "prefix", "--global"], capture_output=True, text=True,
        check=True, timeout=20,
    ).stdout.strip()
    if selected != str(prefix):
        raise RuntimeError("npm prefix")
    package = prefix / "lib/node_modules/@openai/codex"
    # npm may create the missing tail, but must never traverse a foreign
    # existing ancestor (including dangling links) to reach that destination.
    ancestor = package
    while True:
        try:
            metadata = ancestor.lstat()
        except FileNotFoundError:
            pass
        else:
            if (ancestor.is_symlink() or not ancestor.is_dir()
                    or metadata.st_uid != os.getuid()):
                raise RuntimeError("foreign package destination")
        if ancestor == home:
            break
        ancestor = ancestor.parent
    target = node_bin / "codex"
    candidates = {Path(p) for p in (api.harness_cli_binary("openai"),
                                   shutil.which("codex")) if p}
    for directory in os.environ["PATH"].split(os.pathsep):
        candidate = Path(directory) / "codex"
        if candidate.exists() or candidate.is_symlink():
            candidates.add(candidate)
    if target.exists() or target.is_symlink():
        candidates.add(target)
    for candidate in candidates:
        if candidate != target or candidate.lstat().st_uid != os.getuid():
            raise RuntimeError("foreign codex")
        if not owned_tree(candidate.resolve(), package):
            raise RuntimeError("foreign codex target")
    api.invalidate_harness_probe_caches()
    installed = api.harness_cli_installed("openai")
    if not installed:
        command = api.harness_install_command("openai")
        if (len(command) != 4 or command[:3] != ["npm", "install", "-g"]
                or not (command[3] == "@openai/codex"
                        or command[3].startswith("@openai/codex@"))):
            raise RuntimeError("installer contract")
        result = api.try_install_harness_cli("openai")
        if getattr(result, "installed", None) is not True:
            raise RuntimeError("installation")
    # A distinct uncached check, not the installer's cached verdict.
    api.invalidate_harness_probe_caches()
    if not api.harness_cli_installed("openai"):
        raise RuntimeError("readiness")
    if api.harness_cli_binary("openai") != str(target):
        raise RuntimeError("installed executable")
    if not owned_tree(target.resolve(), package):
        raise RuntimeError("installed ownership")
    return not installed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node-bin", required=True, type=Path)
    args = parser.parse_args()
    try:
        with screened_output():
            changed = provision(args.node_bin)
    except Exception:
        print("ERROR: Native Codex provisioning failed; check API compatibility, "
              "selected nvm npm prefix, executable ownership and registry access. "
              "Third-party diagnostics suppressed.", file=sys.stderr)
        return 1
    print("RESULT: changed" if changed else "RESULT: unchanged")
    print("Native Codex CLI readiness: compatible (fresh uncached probe); "
          "authentication and model execution not qualified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
