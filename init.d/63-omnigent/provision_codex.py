#!/usr/bin/env python3
"""Provision only Omnigent's native Codex CLI, without auth or model calls."""

import argparse
import contextlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

RUNTIME_STORE = Path("/opt/bootstrap/runtimes")


def owned_tree(path: Path, root: Path) -> bool:
    if not path.is_absolute() or not path.is_relative_to(root):
        return False
    while True:
        metadata = path.lstat()
        if (stat.S_ISLNK(metadata.st_mode) or metadata.st_uid != os.getuid()
                or metadata.st_mode & 0o022):
            return False
        if path == root:
            return True
        path = path.parent


def immutable_tree(path: Path) -> bool:
    """Check the executable and every ancestor, including the runtime store."""
    if not path.is_absolute() or path.resolve(strict=True) != path:
        return False
    for entry in (path, *path.parents):
        metadata = entry.lstat()
        if (metadata.st_uid != 0 or metadata.st_mode & 0o022
                or stat.S_ISLNK(metadata.st_mode)):
            return False
    return True


def private_destination(path: Path, home: Path) -> None:
    if not path.is_absolute() or not path.is_relative_to(home):
        raise RuntimeError("foreign package destination")
    for ancestor in (path, *path.parents):
        try:
            metadata = ancestor.lstat()
        except FileNotFoundError:
            pass
        else:
            if (not stat.S_ISDIR(metadata.st_mode)
                    or metadata.st_uid != os.getuid() or metadata.st_mode & 0o022):
                raise RuntimeError("foreign package destination")
        if ancestor == home:
            break


def validate_native_paths(node_bin: Path, cli_prefix: Path) -> Path:
    """Keep immutable executables separate from the service's npm destination."""
    home = Path.home()
    if os.geteuid() == 0:
        raise RuntimeError("service user required")
    if (node_bin.parent.parent != RUNTIME_STORE / "node"
            or node_bin.name != "bin"
            or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", node_bin.parent.name)
            or not immutable_tree(node_bin)):
        raise RuntimeError("immutable Node runtime ownership")
    node = node_bin / "node"
    if not node.is_file() or not os.access(node, os.X_OK) or not immutable_tree(node):
        raise RuntimeError("immutable Node executable")
    npm = node_bin / "npm"
    # Official npm is a link into this distribution, never outside its tree.
    current = npm
    seen = set()
    while current.is_symlink():
        if current in seen or current.lstat().st_uid != 0:
            raise RuntimeError("immutable npm link")
        seen.add(current)
        link = current.readlink()
        current = Path(os.path.abspath(current.parent / link))
        if not current.is_relative_to(node_bin.parent):
            raise RuntimeError("immutable npm escape")
        if not immutable_tree(current.parent):
            raise RuntimeError("immutable npm ancestor")
    if (not current.is_relative_to(node_bin.parent) or not current.is_file()
            or not os.access(current, os.X_OK) or not immutable_tree(current)):
        raise RuntimeError("immutable npm ownership")
    expected = home / "cli" / f"node-{node_bin.parent.name}"
    if cli_prefix != expected:
        raise RuntimeError("private CLI prefix")
    private_destination(cli_prefix / "bin", home)
    cli_bin = cli_prefix / "bin"
    if not cli_bin.is_dir():
        raise RuntimeError("missing private CLI bin")
    directories = os.environ.get("PATH", "").split(os.pathsep)
    if len(directories) < 3:
        raise RuntimeError("selected runtime PATH")
    tool_bin = Path(directories[1])
    if (directories[0] != str(cli_bin) or directories[2] != str(node_bin)
            or tool_bin.parent.parent != home / "tools" or tool_bin.name != "bin"
            or not tool_bin.parent.name.startswith("python-")
            or not owned_tree(tool_bin, home)):
        raise RuntimeError("selected runtime PATH")
    if shutil.which("npm") != str(npm) or shutil.which("node") != str(node):
        raise RuntimeError("shadowed Node/npm executable")
    if os.environ.get("npm_config_prefix") != str(cli_prefix):
        raise RuntimeError("npm prefix environment")
    selected = subprocess.run(
        [str(npm), "prefix", "--global"], capture_output=True, text=True,
        check=True, timeout=20,
    ).stdout.strip()
    if selected != str(cli_prefix):
        raise RuntimeError("npm prefix")
    return cli_bin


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


def provision(node_bin: Path, cli_prefix: Path) -> bool:
    from omnigent.onboarding import harness_install as api

    for name in (
        "harness_cli_installed", "try_install_harness_cli",
        "invalidate_harness_probe_caches", "harness_cli_binary",
        "harness_install_command",
    ):
        if not callable(getattr(api, name, None)):
            raise RuntimeError("api")
    home = Path.home()
    cli_bin = validate_native_paths(node_bin, cli_prefix)
    package = cli_prefix / "lib/node_modules/@openai/codex"
    # npm may create the missing tail, but must never traverse a foreign
    # existing ancestor (including dangling links) to reach that destination.
    private_destination(package, home)
    target = cli_bin / "codex"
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
        selected_path = os.environ["PATH"]
        try:
            result = api.try_install_harness_cli("openai")
        finally:
            # Upstream may prepend the resolved package directory after install.
            os.environ["PATH"] = selected_path
        if getattr(result, "installed", None) is not True:
            raise RuntimeError("installation")
    # A distinct uncached check, not the installer's cached verdict.
    api.invalidate_harness_probe_caches()
    if not api.harness_cli_installed("openai"):
        raise RuntimeError("readiness")
    if api.harness_cli_binary("openai") != str(target):
        raise RuntimeError("installed executable")
    private_destination(package, home)
    if (target.lstat().st_uid != os.getuid()
            or not owned_tree(target.resolve(), package)):
        raise RuntimeError("installed ownership")
    return not installed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node-bin", required=True, type=Path)
    parser.add_argument("--cli-prefix", required=True, type=Path)
    args = parser.parse_args()
    try:
        with screened_output():
            changed = provision(args.node_bin, args.cli_prefix)
    except Exception:
        print("ERROR: Native Codex provisioning failed; check API compatibility, "
              "immutable Node runtime, private npm prefix, ownership and registry access. "
              "Third-party diagnostics suppressed.", file=sys.stderr)
        return 1
    print("RESULT: changed" if changed else "RESULT: unchanged")
    print("Native Codex CLI readiness: compatible (fresh uncached probe); "
          "authentication and model execution not qualified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
