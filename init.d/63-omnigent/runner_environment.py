"""Validate an owned uv tool before reusing or replacing its exact release."""

import json
import os
import re
import stat
import subprocess
import sys
import tomllib
import uuid
from pathlib import Path


def validate_runtime(interpreter: Path, selected: Path) -> None:
    if interpreter.resolve() == selected.resolve():
        return  # The root preflight admitted this immutable selection.
    store = Path(os.environ["UV_PYTHON_INSTALL_DIR"]).resolve(strict=True)
    canonical = interpreter.resolve(strict=True)
    if not canonical.is_relative_to(store):
        raise ValueError("Foreign receipt runtime")
    for path in [canonical, *canonical.parents]:
        metadata = path.lstat()
        if metadata.st_uid != 0 or metadata.st_mode & 0o022:
            raise ValueError("Foreign or writable receipt runtime")
        if path == store:
            break


def needs_install(root: Path, python: Path, release: str) -> bool:
    environment = root / "omnigent"
    entrypoint = root / "bin/omni"
    if not environment.exists() and not environment.is_symlink():
        if entrypoint.exists() or entrypoint.is_symlink():
            raise ValueError("Foreign runner entrypoint")
        return True
    # uv creates interpreter and internal venv links; no other external links
    # or foreign/writable files are admitted as an existing private environment.
    for path in [environment, *environment.rglob("*")]:
        metadata = path.lstat()
        if metadata.st_uid != os.getuid():
            raise ValueError("Foreign runner ownership")
        if stat.S_ISLNK(metadata.st_mode):
            if path == environment:
                raise ValueError("Linked runner environment")
            continue
        if not (stat.S_ISDIR(metadata.st_mode) or stat.S_ISREG(metadata.st_mode)):
            raise ValueError("Unsupported runner environment")
        if metadata.st_mode & 0o022 or (
            stat.S_ISREG(metadata.st_mode) and metadata.st_nlink != 1
        ):
            raise ValueError("Unsafe runner environment")
    receipt = environment / "uv-receipt.toml"
    if receipt.is_symlink() or not receipt.is_file():
        raise ValueError("Missing owned runner receipt")
    configuration = environment / "pyvenv.cfg"
    if configuration.is_symlink() or not configuration.is_file():
        raise ValueError("Missing runner venv configuration")
    settings = {
        key.strip(): value.strip()
        for line in configuration.read_text().splitlines()
        if "=" in line
        for key, value in [line.split("=", 1)]
    }
    if settings.get("include-system-site-packages") != "false":
        raise ValueError("Runner environment exposes system packages")
    tool = tomllib.loads(receipt.read_text())["tool"]
    requirements = tool["requirements"]
    if len(requirements) != 1 or requirements[0].get("name") != "omnigent":
        raise ValueError("Foreign runner requirements")
    requirement = requirements[0]
    pin = requirement.get("specifier", "")
    if set(requirement) != {"name", "specifier"} or not re.fullmatch(
        r"==[0-9]+\.[0-9]+\.[0-9]+", pin
    ):
        raise ValueError("Runner receipt is not exact")
    interpreter = Path(tool["python"])
    if not interpreter.is_absolute() or not interpreter.is_file():
        raise ValueError("Missing receipt interpreter")
    validate_runtime(interpreter, python)
    if tool.get("options", {}).get("link-mode") != "copy":
        raise ValueError("Foreign runner link mode")
    entries = tool["entrypoints"]
    if not any(
        item == {"name": "omni", "install-path": str(entrypoint), "from": "omnigent"}
        for item in entries
    ):
        raise ValueError("Foreign runner receipt entrypoint")
    for item in entries:
        name = item.get("name")
        if name not in {"omni", "omnigent"} or item != {
            "name": name,
            "install-path": str(root / "bin" / name),
            "from": "omnigent",
        }:
            raise ValueError("Foreign runner entrypoint")
        link = root / "bin" / name
        if (
            link.lstat().st_uid != os.getuid()
            or not link.is_symlink()
            or link.resolve(strict=True) != (environment / "bin" / name)
        ):
            raise ValueError("Foreign runner entrypoint link")
    for path in environment.rglob("*"):
        if path.is_symlink():
            target = path.resolve(strict=True)
            if not target.is_relative_to(environment) and not (
                path.parent == environment / "bin" and target == interpreter.resolve()
            ):
                raise ValueError("Foreign runner environment link")
    probe = subprocess.run(
        [
            str(environment / "bin/python"),
            "-I",
            "-c",
            (
                "import importlib.metadata,json,sys; "
                "print(json.dumps([importlib.metadata.version('omnigent'), "
                "sys._base_executable, sys.implementation.name, "
                "list(sys.version_info[:3]), sys.prefix]))"
            ),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    version, base, implementation, runtime, prefix = json.loads(probe.stdout)
    if (
        version != pin[2:]
        or Path(base).resolve() != interpreter.resolve()
        or implementation != "cpython"
        or tuple(runtime) < (3, 12)
        or Path(prefix) != environment
    ):
        raise ValueError("Broken runner interpreter or release metadata")
    return version != release or interpreter.resolve() != python.resolve()


def prepare_install(root: Path, python: Path, release: str) -> bool:
    """Retain admitted interrupted attempts; never adopt unmarked partials."""
    marker = root / ".omnigent-attempt.json"
    environment = root / "omnigent"
    root_metadata = root.lstat()
    if (
        not stat.S_ISDIR(root_metadata.st_mode)
        or root_metadata.st_uid != os.getuid()
        or stat.S_IMODE(root_metadata.st_mode) != 0o700
        or root.is_mount()
    ):
        raise ValueError("Unsafe runner attempt root")
    bin_dir = root / "bin"
    metadata = bin_dir.lstat()
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_uid != os.getuid()
        or stat.S_IMODE(metadata.st_mode) != 0o700
        or metadata.st_dev != root_metadata.st_dev
        or bin_dir.is_mount()
    ):
        raise ValueError("Unsafe runner attempt bin directory")
    expected = {
        "schema": 1,
        "root": str(root),
        "device": root_metadata.st_dev,
        "inode": root_metadata.st_ino,
        "python": str(python),
        "release": release,
    }
    if marker.exists() or marker.is_symlink():
        metadata = marker.lstat()
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600
            or metadata.st_nlink != 1
            or json.loads(marker.read_text()) != expected
        ):
            raise ValueError("Unsafe runner attempt receipt")
        # A complete receipt stays on the strict existing-environment path.
        # Only receipt-less attempts may be retained without executing code.
        if environment.exists() and not (environment / "uv-receipt.toml").exists():
            for path in [environment, *environment.rglob("*")]:
                metadata = path.lstat()
                if metadata.st_uid != os.getuid():
                    raise ValueError("Foreign runner attempt ownership")
                if stat.S_ISLNK(metadata.st_mode):
                    target = path.resolve(strict=True)
                    if path == environment or not (
                        target.is_relative_to(environment)
                        or (
                            path.parent == environment / "bin"
                            and target == python.resolve()
                        )
                    ):
                        raise ValueError("Foreign runner attempt link")
                elif (
                    not (
                        stat.S_ISDIR(metadata.st_mode) or stat.S_ISREG(metadata.st_mode)
                    )
                    or metadata.st_mode & 0o022
                    or (stat.S_ISREG(metadata.st_mode) and metadata.st_nlink != 1)
                    or metadata.st_dev != root_metadata.st_dev
                    or (stat.S_ISDIR(metadata.st_mode) and path.is_mount())
                ):
                    raise ValueError("Unsafe runner attempt tree")
            for name in ("omni", "omnigent"):
                link = root / "bin" / name
                if (link.exists() or link.is_symlink()) and (
                    not link.is_symlink()
                    or link.lstat().st_uid != os.getuid()
                    or os.readlink(link) != str(environment / "bin" / name)
                ):
                    raise ValueError("Foreign runner attempt entrypoint")
            quarantine = root / (".omnigent-interrupted-" + uuid.uuid4().hex)
            environment.rename(quarantine)
            for name in ("omni", "omnigent"):
                link = root / "bin" / name
                if link.is_symlink():
                    link.unlink()
        elif not environment.exists() and not environment.is_symlink():
            # A crash after quarantine may leave only the admitted dangling links.
            links = []
            for name in ("omni", "omnigent"):
                link = root / "bin" / name
                if link.exists() or link.is_symlink():
                    if (
                        not link.is_symlink()
                        or link.lstat().st_uid != os.getuid()
                        or os.readlink(link) != str(environment / "bin" / name)
                    ):
                        raise ValueError("Foreign runner attempt entrypoint")
                    links.append(link)
            for link in links:
                link.unlink()
    install = needs_install(root, python, release)
    if install and not marker.exists():
        descriptor = os.open(
            marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(descriptor, "w") as output:
            json.dump(expected, output)
            output.flush()
            os.fsync(output.fileno())
    elif not install and marker.exists():
        marker.unlink()
    return install


if __name__ == "__main__":
    try:
        install = prepare_install(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
    except Exception:  # noqa: BLE001 - screened CLI failure boundary
        # Never replay parser/probe output or private environment contents.
        print(
            "ERROR: Existing runner environment requires ownership/receipt review.",
            file=sys.stderr,
        )
        sys.exit(1)
    print("install" if install else "reuse")
