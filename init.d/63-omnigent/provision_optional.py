#!/usr/bin/env python3
"""Provision ready Pi or expose the owned SDK bundle for native Claude."""

import argparse
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import uuid
from pathlib import Path

from provision_codex import (
    owned_tree,
    private_destination,
    screened_output,
    validate_native_paths,
)


def read_exposure(receipt: Path) -> dict | None:
    try:
        metadata = receipt.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_nlink != 1):
        raise RuntimeError("unsafe Claude exposure receipt")
    with os.fdopen(os.open(receipt, os.O_RDONLY | os.O_NOFOLLOW)) as handle:
        opened = os.fstat(handle.fileno())
        if ((opened.st_dev, opened.st_ino) != (metadata.st_dev, metadata.st_ino)
                or opened.st_uid != os.getuid() or opened.st_nlink != 1
                or stat.S_IMODE(opened.st_mode) != 0o600 or opened.st_size > 16384):
            raise RuntimeError("changed Claude exposure receipt")
        try:
            value = json.loads(handle.read(16385))
        except (ValueError, UnicodeError) as exc:
            raise RuntimeError("invalid Claude exposure receipt") from exc
    if (not isinstance(value, dict) or set(value) != {"schema", "target", "pending"}
            or type(value["schema"]) is not int or value["schema"] != 1
            or not isinstance(value["target"], str)
            or not value["target"] or not (value["pending"] is None or
                isinstance(value["pending"], str) and value["pending"])):
        raise RuntimeError("invalid Claude exposure receipt")
    return value


def sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_exposure(receipt: Path, target: Path, pending: Path | None) -> None:
    descriptor, name = tempfile.mkstemp(prefix=".claude-exposure-", dir=receipt.parent)
    staged = Path(name)
    try:
        with os.fdopen(descriptor, "w") as handle:
            json.dump({"schema": 1, "target": str(target),
                       "pending": str(pending) if pending else None}, handle)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staged, receipt)
        sync_directory(receipt.parent)
    finally:
        if staged.exists():
            staged.unlink()


def previous_sdk(target: Path, home: Path) -> bool:
    """A receipt never authorizes arbitrary executables elsewhere in the home."""
    for root in target.parents:
        if root.name == "omnigent" and root.parent.parent == home / "tools":
            return bool(
                re.fullmatch(r"python-[0-9]+\.[0-9]+\.[0-9]+", root.parent.name)
                and target.parts[-3:] == ("claude_agent_sdk", "_bundled", "claude")
                and owned_tree(root, home) and owned_tree(target, root)
                and target.is_file() and os.access(target, os.X_OK)
            )
    return False


def expose_claude(link: Path, target: Path) -> bool:
    """Journal the exact old/new targets before atomically replacing the slot."""
    receipt = link.parent.parent / ".claude-exposure.json"
    exposure = read_exposure(receipt)
    occupied = link.exists() or link.is_symlink()
    if occupied and (not link.is_symlink() or link.lstat().st_uid != os.getuid()):
        raise RuntimeError("foreign Claude executable")
    current = link.readlink() if occupied else None
    if exposure is None:
        if current not in (None, target):
            raise RuntimeError("missing Claude exposure receipt")
        previous, pending = target, None
    else:
        previous = Path(exposure["target"])
        pending = Path(exposure["pending"]) if exposure["pending"] else None
        if (pending == previous or pending not in (None, target)
                or (current != previous and not (pending == target and current == target)
                    and not (current is None and previous == target and pending is None))):
            raise RuntimeError("stale Claude exposure receipt or foreign link")
        if previous != target and not previous_sdk(previous, Path.home()):
            raise RuntimeError("foreign previous Claude SDK runtime")
    # Candidate lookup must still select this slot; only an absent slot may
    # retain unrelated CLIs later in the validated PATH.
    from omnigent.onboarding import harness_install as api

    candidates = {Path(p) for p in (
        api.harness_cli_binary("anthropic"), shutil.which("claude"),
    ) if p}
    lower = {Path(directory) / "claude" for directory in
             os.environ["PATH"].split(os.pathsep)[1:]}
    if any(candidate != link and (occupied or candidate not in lower)
           for candidate in candidates):
        raise RuntimeError("foreign Claude executable")
    changed = exposure is None or current != target or pending is not None
    if exposure is None:
        # Publishing this first also admits interruption before the initial link.
        write_exposure(receipt, target, None)
    if current != target:
        if previous != target and pending is None:
            write_exposure(receipt, previous, target)
        staged = link.with_name(f".claude-link-{uuid.uuid4().hex}")
        staged.symlink_to(target)
        try:
            os.replace(staged, link)
            sync_directory(link.parent)
        finally:
            if staged.is_symlink():
                staged.unlink()
    if previous != target or pending is not None:
        write_exposure(receipt, target, None)
    return changed


def provision(harness: str, node_bin: Path, cli_prefix: Path) -> bool:
    from omnigent.onboarding import harness_install as api

    home = Path.home()
    cli_bin = validate_native_paths(node_bin, cli_prefix)
    if harness == "claude-native":
        from omnigent.inner import claude_sdk_executor as executor

        bundled = executor._find_bundled_claude()
        if not bundled:
            raise RuntimeError("missing SDK bundled runtime; rerun Omnigent tool provisioning")
        target = Path(bundled)
        root = Path(sys.prefix)
        if not owned_tree(root, home) or not owned_tree(target, root):
            raise RuntimeError("foreign SDK runtime")
        if not os.access(target, os.X_OK):
            raise RuntimeError("missing executable SDK runtime")
        api.invalidate_harness_probe_caches()
        # Omnigent's explicit-path probe shares the installed CLI contract.
        if not api._harness_cli_version_satisfies(
            api.harness_install_spec("anthropic"), str(target)
        ):
            raise RuntimeError("incompatible SDK runtime")
        link = cli_bin / "claude"
        changed = expose_claude(link, target)
        api.invalidate_harness_probe_caches()
        if (not api.harness_cli_installed("anthropic")
                or api.harness_cli_binary("anthropic") != str(link)
                or shutil.which("claude") != str(link)):
            raise RuntimeError("native Claude readiness")
        return changed
    if harness != "pi":
        raise RuntimeError("unsupported harness")
    package = cli_prefix / "lib/node_modules/@earendil-works/pi-coding-agent"
    private_destination(package, home)
    target = cli_bin / "pi"
    candidates = {Path(p) for p in (api.harness_cli_binary("pi"), shutil.which("pi")) if p}
    for directory in os.environ["PATH"].split(os.pathsep):
        candidate = Path(directory) / "pi"
        if candidate.exists() or candidate.is_symlink():
            candidates.add(candidate)
    for candidate in candidates:
        if candidate != target or candidate.lstat().st_uid != os.getuid() or not owned_tree(candidate.resolve(), package):
            raise RuntimeError("foreign Pi executable")
    api.invalidate_harness_probe_caches()
    installed = api.harness_cli_installed("pi")
    if not installed:
        command = api.harness_install_command("pi")
        if len(command) != 4 or command[:3] != ["npm", "install", "-g"] or not (
            command[3] == "@earendil-works/pi-coding-agent" or
            command[3].startswith("@earendil-works/pi-coding-agent@")
        ):
            raise RuntimeError("installer contract")
        selected_path = os.environ["PATH"]
        try:
            result = api.try_install_harness_cli("pi")
        finally:
            os.environ["PATH"] = selected_path
        if getattr(result, "installed", None) is not True:
            raise RuntimeError("installation")
    api.invalidate_harness_probe_caches()
    if not api.harness_cli_installed("pi") or api.harness_cli_binary("pi") != str(target):
        raise RuntimeError("readiness")
    private_destination(package, home)
    if (target.lstat().st_uid != os.getuid()
            or not owned_tree(target.resolve(), package)):
        raise RuntimeError("installed ownership")
    return not installed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node-bin", required=True, type=Path)
    parser.add_argument("--cli-prefix", required=True, type=Path)
    parser.add_argument("--harness", required=True, choices=("pi", "claude-native"))
    args = parser.parse_args()
    try:
        with screened_output():
            changed = provision(args.harness, args.node_bin, args.cli_prefix)
    except Exception:
        print(f"ERROR: {args.harness} runtime provisioning failed; check owned "
              "runtime, supported API, compatibility and registry access. "
              "Missing SDK runtime requires Omnigent tool provisioning; "
              "third-party diagnostics suppressed.", file=sys.stderr)
        return 1
    print(f"{args.harness}: compatible runtime; model execution not qualified.")
    print("RESULT: changed" if changed else "RESULT: unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
