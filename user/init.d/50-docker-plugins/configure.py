"""Safely merge Homebrew plugin discovery without touching runtime state."""

import json
import os
from pathlib import Path
import stat
import sys
import tempfile


def unique_object(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def invalid_constant(value: str) -> None:
    raise ValueError("nonstandard JSON constant")


def main() -> None:
    home = Path(os.environ["HOME"])
    if not home.is_absolute() or ".." in home.parts:
        raise ValueError("unsafe HOME")
    # Docker reads DOCKER_CONFIG instead of ~/.docker when set; follow it
    # (Docker documents it must be an absolute path) or the write would
    # land in a config Docker never reads.
    override = os.environ.get("DOCKER_CONFIG")
    if override:
        directory = Path(override)
        if not directory.is_absolute() or ".." in directory.parts:
            raise ValueError("unsafe DOCKER_CONFIG")
    else:
        directory = home / ".docker"
    # The directory's parent is the trust base: HOME by default, or the
    # DOCKER_CONFIG parent when redirected.
    base = directory.parent
    # Reject redirected ancestors, including the trust base, before any write.
    for path in reversed([directory, *directory.parents]):
        if path.is_symlink():
            raise ValueError("symlink destination ancestor")
        if path.exists() and not path.is_dir():
            raise ValueError("non-directory destination ancestor")
    base_stat = base.stat()
    if base_stat.st_uid != os.getuid() or base_stat.st_mode & 0o022:
        raise ValueError("unsafe config base ownership or mode")
    if directory.exists():
        metadata = directory.stat()
        if metadata.st_uid != os.getuid() or metadata.st_mode & 0o022:
            raise ValueError("unsafe Docker directory ownership or mode")
    else:
        directory.mkdir(mode=0o700)
    target = directory / "config.json"
    original = None
    mode = 0o600
    data = {}
    if target.is_symlink():
        raise ValueError("symlink config destination")
    if target.exists():
        metadata = target.stat()
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
                or metadata.st_mode & 0o022 or metadata.st_nlink != 1):
            raise ValueError("unsafe config destination")
        mode = stat.S_IMODE(metadata.st_mode)
        original = target.read_bytes()
        data = json.loads(original, object_pairs_hook=unique_object,
                          parse_constant=invalid_constant)
    if not isinstance(data, dict):
        raise ValueError("config must be a JSON object")
    plugins = data.get("cliPluginsExtraDirs", [])
    if not isinstance(plugins, list) or not all(isinstance(p, str) for p in plugins):
        raise ValueError("cliPluginsExtraDirs must be an array of strings")
    plugin = sys.argv[1]
    if plugin in plugins:
        print("Docker plugin discovery unchanged.")
        return
    data["cliPluginsExtraDirs"] = [*plugins, plugin]
    candidate = (json.dumps(data, indent=2, allow_nan=False) + "\n").encode()
    json.loads(candidate, object_pairs_hook=unique_object)
    fd, temporary = tempfile.mkstemp(prefix=".config.json.", dir=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(candidate)
            stream.flush()
            os.fsync(stream.fileno())
        json.loads(Path(temporary).read_bytes(), object_pairs_hook=unique_object)
        if target.is_symlink() or (target.read_bytes() if target.exists() else None) != original:
            raise ValueError("config changed during update")
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    print("Docker plugin discovery configured; runtime/context unchanged.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError):
        print("ERROR: Docker plugin configuration refused or failed; config not replaced.",
              file=sys.stderr)
        sys.exit(1)
