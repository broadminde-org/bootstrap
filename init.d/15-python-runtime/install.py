"""Root-only uv/managed CPython provisioning; never changes profiles or services."""

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "bootstrap_runtime", Path(__file__).resolve().parents[1] / "lib/runtime.py"
)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        if not new_url.startswith("https://"):
            raise ValueError("insecure runtime download redirect")
        return super().redirect_request(
            request, response, code, message, headers, new_url
        )


def download(url: str) -> bytes:
    if not url.startswith("https://"):
        raise ValueError("runtime downloads require HTTPS")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), HTTPSRedirect()
    )
    with opener.open(url, timeout=60) as response:
        if not response.url.startswith("https://"):
            raise ValueError("insecure runtime download redirect")
        return response.read()


def ensure_directory(path: Path, root: Path) -> None:
    if path.exists() or path.is_symlink():
        if path == root or path.is_relative_to(root):
            if runtime.validate_path(path, root) != path or not path.is_dir():
                raise ValueError("foreign runtime directory")
        else:
            for entry in (path, *path.parents):
                runtime._safe_entry(entry, 0)
                if entry.is_symlink():
                    raise ValueError("noncanonical runtime ancestor")
        return
    ensure_directory(path.parent, root)
    path.mkdir(mode=0o755)


def install_uv(root: Path, request: str) -> tuple[Path, str]:
    if request == "latest":
        release = json.loads(
            download("https://api.github.com/repos/astral-sh/uv/releases/latest")
        )
        if not isinstance(release, dict) or not isinstance(
            release.get("tag_name"), str
        ):
            raise ValueError("invalid latest uv release metadata")
        version = release["tag_name"].removeprefix("v")
    else:
        version = request.removeprefix("v")
    if len(runtime.version_tuple(version)) != 3:
        raise ValueError("uv requires latest or an exact version")
    ensure_directory(root / "uv", root)
    destination = root / "uv" / version
    uv = destination / "bin/uv"
    if destination.exists() or destination.is_symlink():
        runtime._tree(destination, root)
        if (
            runtime.validate_path(uv, root) != uv
            or runtime.actual_version(uv, "uv") != version
        ):
            raise ValueError("foreign or incomplete uv installation")
        return uv, version
    architecture = {"x86_64": "x86_64", "aarch64": "aarch64"}.get(platform.machine())
    if platform.system() != "Linux" or not architecture:
        raise ValueError("unsupported uv platform")
    artifact = f"uv-{architecture}-unknown-linux-gnu.tar.gz"
    base = f"https://github.com/astral-sh/uv/releases/download/{version}/{artifact}"
    archive = download(base)
    checksum = download(base + ".sha256").decode("ascii").strip().split()
    if not checksum or not re.fullmatch(r"[a-fA-F0-9]{64}", checksum[0]):
        raise ValueError("invalid official uv checksum")
    if hashlib.sha256(archive).hexdigest() != checksum[0].lower():
        raise ValueError("uv artifact checksum mismatch")
    stage = Path(tempfile.mkdtemp(prefix=".uv-stage-", dir=root))
    stage.chmod(0o755)
    (stage / "bin").mkdir(mode=0o755)
    archive_path = stage / "artifact.tar.gz"
    archive_path.write_bytes(archive)
    with tarfile.open(archive_path) as tar:
        seen = set()
        for member in tar.getmembers():
            name = Path(member.name)
            if (
                name.is_absolute()
                or ".." in name.parts
                or member.issym()
                or member.islnk()
            ):
                raise ValueError("unsafe uv archive member")
            if member.isdir():
                continue
            if (
                not member.isfile()
                or len(name.parts) != 2
                or name.name not in {"uv", "uvx"}
                or name.name in seen
            ):
                raise ValueError("unexpected uv archive member")
            seen.add(name.name)
            with tar.extractfile(member) as source:
                (stage / "bin" / name.name).write_bytes(source.read())
            (stage / "bin" / name.name).chmod(0o755)
        if "uv" not in seen:
            raise ValueError("uv artifact missing executable")
    archive_path.unlink()
    runtime._tree(stage, root)
    if runtime.actual_version(stage / "bin/uv", "uv") != version:
        raise ValueError("downloaded uv version mismatch")
    stage.rename(destination)
    return uv, version


def uv_command(uv: Path, root: Path, *args: str) -> str:
    scratch = root / ".python-work"
    ensure_directory(scratch, root)
    # No caller UV_*, mirrors, credentials, project configuration or human HOME.
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(scratch),
        "TMPDIR": str(scratch),
        "UV_CACHE_DIR": str(scratch / "cache"),
        "UV_PYTHON_INSTALL_DIR": str(root / "python"),
        "UV_PYTHON_INSTALL_BIN": "false",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    return subprocess.check_output([str(uv), *args], env=env, text=True, timeout=900)


def prepare_python_lock(root: Path) -> None:
    """Keep uv's empty coordination lock immutable without replacing its inode."""
    directory = root / "python"
    if runtime.validate_path(directory, root) != directory or not directory.is_dir():
        raise ValueError("foreign managed Python directory")
    lock = directory / ".lock"
    descriptor = os.open(
        lock, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644
    )
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != 0
            or metadata.st_nlink != 1
            or metadata.st_size != 0
            or stat.S_IMODE(metadata.st_mode) not in (0o644, 0o666, 0o777)
        ):
            raise ValueError("foreign or unsafe uv Python lock")
        # uv creates 0666 (older versions: 0777), deliberately ignoring umask.
        if stat.S_IMODE(metadata.st_mode) != 0o644:
            os.fchmod(descriptor, 0o644)
    finally:
        os.close(descriptor)
    runtime.validate_path(lock, root)


def find_python(root: Path, request: str) -> tuple[Path, str] | None:
    candidates = []
    for directory in (root / "python").iterdir():
        if directory.name.startswith("."):
            runtime.validate_path(directory, root)
            continue
        if not directory.name.startswith("cpython-"):
            raise ValueError("foreign managed Python installation")
        directory = runtime.validate_path(directory, root)
        if (
            not directory.is_relative_to(root / "python")
            or not directory.name.startswith("cpython-")
            or not directory.is_dir()
        ):
            raise ValueError("foreign managed Python installation")
        runtime._tree(directory, root)
        binaries = sorted((directory / "bin").glob("python3*"))
        canonical = set()
        for binary in binaries:
            if not re.fullmatch(r"python3(?:\.[0-9]+)?", binary.name):
                continue
            canonical.add(runtime.validate_path(binary, root))
        if not canonical:
            raise ValueError("incomplete managed Python installation")
        for binary in canonical:
            version = runtime.actual_version(binary, "python")
            if not directory.name.startswith(f"cpython-{version}-"):
                raise ValueError("managed Python directory version mismatch")
            if runtime.matches(version, request):
                candidates.append((binary, version))
    return max(
        candidates, key=lambda item: runtime.version_tuple(item[1]), default=None
    )


def provision(root: Path, python_request: str, uv_request: str) -> dict:
    runtime.matches("3.12.0", python_request)
    if uv_request != "latest" and len(runtime.version_tuple(uv_request)) != 3:
        raise ValueError("uv requires latest or an exact version")
    if os.geteuid() != 0:
        raise ValueError("Python runtime provisioning requires root")
    if not root.is_absolute() or ".." in root.parts:
        raise ValueError("runtime root must be absolute and canonical")
    ensure_directory(root, root)
    with runtime.component_lock(root, "python-install"):
        if (root / "python.json").exists() or (root / "python.json").is_symlink():
            runtime.validate_record(root, "python", "latest")
        ensure_directory(root / "python", root)
        prepare_python_lock(root)
        find_python(root, "latest")
        uv, uv_version = install_uv(root, uv_request)
        help_text = uv_command(uv, root, "python", "install", "--help")
        if (
            "--no-bin" not in help_text
            or "--install-dir" not in help_text
            or "--no-config" not in help_text
        ):
            raise ValueError(
                "selected uv does not support isolated managed installation"
            )
        selected_request = python_request
        download_request = python_request
        if python_request == "latest":
            catalog = uv_command(
                uv,
                root,
                "python",
                "list",
                "--only-downloads",
                "--all-versions",
                "--no-config",
            )
            versions = re.findall(r"(?m)^cpython-([0-9]+\.[0-9]+\.[0-9]+)-", catalog)
            if not versions:
                raise ValueError("selected uv catalog has no stable CPython candidate")
            newest = max(versions, key=runtime.version_tuple)
            selected_request = ".".join(newest.split(".")[:2])
            download_request = newest
        selected = find_python(root, selected_request)
        if selected is None:
            uv_command(
                uv,
                root,
                "python",
                "install",
                "--no-config",
                "--no-bin",
                "--install-dir",
                str(root / "python"),
                f"cpython@{download_request}",
            )
            for directory in (root / "python").iterdir():
                runtime._tree(runtime.validate_path(directory, root), root)
            selected = find_python(root, download_request)
            if selected is None:
                raise ValueError("uv installed no matching managed CPython")
        python, version = selected
        record = {
            "schema": 1,
            "request": python_request,
            "version": version,
            "uv_version": uv_version,
            "uv": str(uv),
            "python": str(python),
            "install_dir": str(root / "python"),
        }
        runtime.publish_record(root, "python", record)
        return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--python-request", required=True)
    parser.add_argument("--uv-request", required=True)
    args = parser.parse_args()
    try:
        os.umask(0o022)
        record = provision(args.root, args.python_request, args.uv_request)
        print(
            f"15-python-runtime: uv {record['uv_version']}, CPython {record['version']} selected."
        )
    except (
        ValueError,
        OSError,
        KeyError,
        subprocess.SubprocessError,
        tarfile.TarError,
    ) as exc:
        print(f"15-python-runtime failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
