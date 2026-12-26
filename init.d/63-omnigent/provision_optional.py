#!/usr/bin/env python3
"""Provision ready Pi or expose the owned SDK bundle for native Claude."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

from provision_codex import owned_tree, screened_output


def provision(harness: str, node_bin: Path) -> bool:
    from omnigent.onboarding import harness_install as api

    home = Path.home()
    if os.geteuid() == 0:
        raise RuntimeError("deploy user required")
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
        if (node_bin.parent.parent != home / ".nvm/versions/node"
                or not owned_tree(node_bin, home)):
            raise RuntimeError("selected nvm ownership")
        if os.environ.get("PATH", "").split(os.pathsep)[0] != str(node_bin):
            raise RuntimeError("selected node PATH")
        link = node_bin / "claude"
        candidates = {Path(p) for p in (
            api.harness_cli_binary("anthropic"), shutil.which("claude"),
            executor._find_system_claude(),
        ) if p}
        for directory in os.environ["PATH"].split(os.pathsep):
            candidate = Path(directory) / "claude"
            if candidate.exists() or candidate.is_symlink():
                candidates.add(candidate)
        if link.exists() or link.is_symlink():
            candidates.add(link)
        for candidate in candidates:
            if (candidate != link or not candidate.is_symlink()
                    or candidate.lstat().st_uid != os.getuid()
                    or candidate.readlink() != target):
                raise RuntimeError("foreign Claude executable")
        changed = not link.is_symlink()
        if changed:
            link.symlink_to(target)
        api.invalidate_harness_probe_caches()
        if (not api.harness_cli_installed("anthropic")
                or api.harness_cli_binary("anthropic") != str(link)
                or shutil.which("claude") != str(link)):
            raise RuntimeError("native Claude readiness")
        return changed
    if harness != "pi":
        raise RuntimeError("unsupported harness")
    prefix = node_bin.parent
    if prefix.parent != home / ".nvm/versions/node" or not owned_tree(node_bin, home):
        raise RuntimeError("selected nvm ownership")
    if os.environ.get("PATH", "").split(os.pathsep)[0] != str(node_bin):
        raise RuntimeError("selected node PATH")
    npm = node_bin / "npm"
    if not npm.is_file() or not os.access(npm, os.X_OK) or not owned_tree(npm.resolve(), prefix):
        raise RuntimeError("npm ownership")
    if subprocess.run([str(npm), "prefix", "--global"], capture_output=True,
                      text=True, check=True, timeout=20).stdout.strip() != str(prefix):
        raise RuntimeError("npm prefix")
    package = prefix / "lib/node_modules/@earendil-works/pi-coding-agent"
    ancestor = package
    while True:
        if ancestor.exists() or ancestor.is_symlink():
            if ancestor.is_symlink() or not ancestor.is_dir() or ancestor.lstat().st_uid != os.getuid():
                raise RuntimeError("foreign package destination")
        if ancestor == home:
            break
        ancestor = ancestor.parent
    target = node_bin / "pi"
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
        if getattr(api.try_install_harness_cli("pi"), "installed", None) is not True:
            raise RuntimeError("installation")
    api.invalidate_harness_probe_caches()
    if not api.harness_cli_installed("pi") or api.harness_cli_binary("pi") != str(target):
        raise RuntimeError("readiness")
    if not owned_tree(target.resolve(), package):
        raise RuntimeError("installed ownership")
    return not installed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node-bin", required=True, type=Path)
    parser.add_argument("--harness", required=True, choices=("pi", "claude-native"))
    args = parser.parse_args()
    try:
        with screened_output():
            changed = provision(args.harness, args.node_bin)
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
