"""Validate immutable shared runtime selections without provisioning on import."""

import argparse
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def version_tuple(version: str) -> tuple[int, ...]:
    if not isinstance(version, str) or not re.fullmatch(
        r"v?(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){0,2}", version
    ):
        raise ValueError("invalid numeric version")
    return tuple(int(part) for part in version.removeprefix("v").split("."))


def matches(version: str, request: str) -> bool:
    actual = version_tuple(version)
    if len(actual) != 3:
        raise ValueError("installed version must have three components")
    if request == "latest":
        return True
    wanted = version_tuple(request)
    return actual[: len(wanted)] == wanted


def _safe_entry(path: Path, uid: int, readable: bool = False) -> None:
    info = path.lstat()
    if info.st_uid != uid or (not stat.S_ISLNK(info.st_mode) and info.st_mode & 0o022):
        raise ValueError(f"foreign or writable runtime path: {path}")
    if stat.S_ISLNK(info.st_mode):
        return
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        raise ValueError(f"unsupported runtime file type: {path}")
    if readable:
        required = 0o005 if stat.S_ISDIR(info.st_mode) else 0o004
        if info.st_mode & required != required:
            raise ValueError(f"runtime path is not service-readable: {path}")
    if info.st_mode & 0o7000:
        raise ValueError(f"unsafe special runtime permissions: {path}")


def validate_path(path: str | Path, root: str | Path, uid: int = 0) -> Path:
    """Return a resolved path after checking containment and immutable ownership."""
    path, root = Path(path), Path(root)
    if not path.is_absolute() or not root.is_absolute():
        raise ValueError("runtime paths must be absolute")
    if root.resolve(strict=True) != root:
        raise ValueError("runtime root must be canonical")
    resolved = path.resolve(strict=True)
    if not path.is_relative_to(root) or not resolved.is_relative_to(root):
        raise ValueError("runtime path escapes store")
    for candidate in (path, *path.parents, resolved, *resolved.parents):
        _safe_entry(candidate, uid, True)
        if candidate.is_relative_to(root) and not candidate.resolve(
            strict=True
        ).is_relative_to(root):
            raise ValueError("runtime symlink ancestor escapes store")
    return resolved


def _tree(path: Path, root: Path) -> None:
    validate_path(path, root)
    for directory, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            resolved = validate_path(Path(directory) / name, root)
            if not resolved.is_relative_to(path):
                raise ValueError("runtime dependency escapes component tree")


def _probe_output(output: str | bytes | None) -> str:
    """Bound probe diagnostics and omit credential-like lines and terminal controls."""
    if isinstance(output, bytes):
        output = output.decode("utf-8", errors="replace")
    lines = []
    for line in (output or "")[:4096].splitlines():
        if re.search(
            r"password|passwd|token|secret|authorization|cookie|bearer|://",
            line,
            re.IGNORECASE,
        ):
            lines.append("[sensitive diagnostic omitted]")
        else:
            lines.append("".join(c for c in line if c.isprintable()))
    return " | ".join(lines)[:2048] or "(empty)"


def actual_version(executable: Path, component: str) -> str:
    """Probe only a previously validated executable with a scrubbed environment."""
    if not executable.is_file() or executable.stat().st_mode & 0o111 != 0o111:
        raise ValueError("runtime executable is not service-executable")
    try:
        output = subprocess.check_output(
            [str(executable), "--version"],
            text=True,
            errors="replace",
            stderr=subprocess.PIPE,
            timeout=30,
            env={"PATH": "/usr/bin:/bin", "HOME": "/", "PYTHONDONTWRITEBYTECODE": "1"},
        ).strip()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        reason = (
            f"exit status {exc.returncode}"
            if isinstance(exc, subprocess.CalledProcessError)
            else "timed out after 30 seconds"
        )
        raise ValueError(
            f"{component} version probe at {executable} failed ({reason}); "
            f"stdout: {_probe_output(exc.output)}; stderr: {_probe_output(exc.stderr)}"
        ) from exc
    except OSError as exc:
        raise ValueError(
            f"{component} version probe at {executable} could not start "
            f"(OS error {exc.errno})"
        ) from exc
    pattern = {
        "python": r"Python ([0-9]+\.[0-9]+\.[0-9]+)",
        "uv": r"uv ([0-9]+\.[0-9]+\.[0-9]+)(?: .*)?",
        "node": r"v([0-9]+\.[0-9]+\.[0-9]+)",
    }[component]
    found = re.fullmatch(pattern, output)
    if not found:
        raise ValueError(
            f"invalid {component} executable version at {executable}; "
            f"stdout: {_probe_output(output)}"
        )
    return found[1]


def _validate_data(
    root: Path, component: str, record: dict, request: str, uv_request: str
) -> dict:
    common = {"schema", "request", "version"}
    extra = (
        {"uv_version", "uv", "python", "install_dir"}
        if component == "python"
        else {"node_bin"}
    )
    if component not in {"python", "node"}:
        raise ValueError("unknown runtime component")
    if not isinstance(record, dict) or set(record) != common | extra:
        raise ValueError("invalid runtime record fields")
    if type(record["schema"]) is not int or record["schema"] != 1:
        raise ValueError("unsupported runtime schema")
    if not matches(record["version"], record["request"]) or not matches(
        record["version"], request
    ):
        raise ValueError("runtime selection does not match request")
    paths = {}
    for key in extra - {"uv_version"}:
        value = record[key]
        if not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./+-]+", value):
            raise ValueError("unsafe runtime record path")
        paths[key] = validate_path(value, root)
        if str(paths[key]) != value:
            raise ValueError("runtime record paths must be canonical")
    if component == "python":
        if paths["install_dir"] != root / "python":
            raise ValueError("invalid managed Python install directory")
        python = paths["python"]
        if not python.is_relative_to(paths["install_dir"]):
            raise ValueError("Python is not from the managed install directory")
        relative = python.relative_to(paths["install_dir"])
        if (
            len(relative.parts) != 3
            or not relative.parts[0].startswith(f"cpython-{record['version']}-")
            or relative.parts[1] != "bin"
        ):
            raise ValueError("Python is not a managed CPython executable")
        uv = paths["uv"]
        if len(version_tuple(record["uv_version"])) != 3:
            raise ValueError("uv record version must have three components")
        if uv != root / "uv" / record["uv_version"] / "bin" / "uv":
            raise ValueError("invalid versioned uv path")
        if not matches(record["uv_version"], uv_request):
            raise ValueError("uv selection does not match request")
        _tree(uv.parent.parent, root)
        _tree(python.parent.parent, root)
        if actual_version(uv, "uv") != record["uv_version"]:
            raise ValueError("uv executable version mismatch")
        executable = python
    else:
        node_bin = paths["node_bin"]
        if (
            not node_bin.is_dir()
            or node_bin != root / "node" / f"v{record['version']}" / "bin"
        ):
            raise ValueError("invalid versioned Node bin directory")
        _tree(node_bin.parent, root)
        executable = validate_path(node_bin / "node", root)
        if executable != node_bin / "node":
            raise ValueError("Node executable must be canonical")
    if actual_version(executable, component) != record["version"]:
        raise ValueError(f"{component} executable version mismatch")
    return record


def validate_record(
    root: str | Path, component: str, request: str, uv_request: str = "latest"
) -> dict:
    root = Path(root)
    path = root / f"{component}.json"
    if component not in {"python", "node"}:
        raise ValueError("unknown runtime component")
    if validate_path(path, root) != path or stat.S_IMODE(path.stat().st_mode) != 0o644:
        raise ValueError("runtime record must be canonical and mode 0644")
    return _validate_data(
        root, component, json.loads(path.read_text()), request, uv_request
    )


@contextmanager
def component_lock(root: Path, name: str) -> Iterator[None]:
    """Lock a validated store without following a foreign lock-file symlink."""
    validate_path(root, root)
    path = root / f".{name}.lock"
    if (path.exists() or path.is_symlink()) and (
        validate_path(path, root) != path or not path.is_file()
    ):
        raise ValueError("foreign runtime lock")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "r+") as lock:
        validate_path(path, root)
        opened, current = os.fstat(lock.fileno()), path.lstat()
        if (
            (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino)
            or not stat.S_ISREG(opened.st_mode)
            or opened.st_nlink != 1
        ):
            raise ValueError("foreign runtime lock identity")
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def publish_record(root: str | Path, component: str, record: dict) -> None:
    """Validate and atomically publish one component, retaining unchanged records."""
    root = Path(root)
    _validate_data(root, component, record, record["request"], "latest")
    with component_lock(root, component):
        path = root / f"{component}.json"
        if path.exists() or path.is_symlink():
            previous = validate_record(root, component, "latest")
            if previous == record:
                return
        _validate_data(root, component, record, record["request"], "latest")
        fd, temporary = tempfile.mkstemp(prefix=f".{component}-", dir=root)
        try:
            with os.fdopen(fd, "w") as stream:
                os.fchmod(stream.fileno(), 0o644)
                json.dump(record, stream, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate")
    validate.add_argument("--root", required=True)
    validate.add_argument("--python-request", required=True)
    validate.add_argument("--node-request", required=True)
    validate.add_argument("--uv-request", default="latest")
    args = parser.parse_args()
    try:
        python = validate_record(
            args.root, "python", args.python_request, args.uv_request
        )
        node = validate_record(args.root, "node", args.node_request)
        values = {
            "OMNIGENT_UV": python["uv"],
            "OMNIGENT_PYTHON": python["python"],
            "OMNIGENT_PYTHON_VERSION": python["version"],
            "OMNIGENT_NODE_BIN": node["node_bin"],
            "OMNIGENT_NODE_VERSION": node["version"],
            "OMNIGENT_PYTHON_INSTALL_DIR": python["install_dir"],
        }
        for key, value in values.items():
            print(f"{key}={value}")
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Runtime validation failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
