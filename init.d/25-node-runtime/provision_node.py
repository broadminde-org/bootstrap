"""Provision immutable official Node distributions without controlling services."""

import argparse
import fcntl
import hashlib
import io
import json
import os
import platform
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import runtime

ROOT = Path("/opt/bootstrap/runtimes")
BASE_URL = "https://nodejs.org/dist/"


def trusted_url(url: str) -> None:
    parsed = urllib.parse.urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "nodejs.org"
        or not parsed.path.startswith("/dist/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Node downloads require official HTTPS distribution URLs")


class OfficialRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        trusted_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url: str) -> bytes:
    trusted_url(url)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), OfficialRedirect()
    )
    with opener.open(url, timeout=60) as response:
        trusted_url(response.geturl())
        return response.read()


def architecture() -> str:
    if platform.system() != "Linux":
        raise ValueError("Shared Node supports Linux only")
    arch = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine())
    if arch is None:
        raise ValueError("Shared Node supports Linux x64/arm64 only")
    return arch


def select_version(index: object, request: str, arch: str) -> str:
    if request != "latest":
        runtime.version_tuple(request)
    if not isinstance(index, list) or not index:
        raise ValueError("Invalid or empty official Node index")
    candidates = []
    for entry in index:
        if not isinstance(entry, dict):
            raise TypeError("Invalid official Node index entry")
        version = entry.get("version")
        match = (
            re.fullmatch(
                r"v([0-9]+\.[0-9]+\.[0-9]+)(-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?",
                version,
            )
            if isinstance(version, str)
            else None
        )
        if match is None:
            raise ValueError("Invalid Node version in official index")
        files = entry.get("files")
        lts = entry.get("lts")
        if not isinstance(files, list) or not (
            lts is False or isinstance(lts, str) and bool(lts)
        ):
            raise ValueError("Invalid Node platform/LTS metadata")
        if match[2] is not None:
            continue
        version = match[1]
        if f"linux-{arch}" not in files:
            continue
        if request == "latest" and lts is False:
            continue
        if runtime.matches(version, request):
            candidates.append(version)
    if not candidates:
        raise ValueError("No official Node release matches requested version/platform")
    return max(candidates, key=runtime.version_tuple)


def checksum(shasums: bytes, filename: str, archive: bytes) -> str:
    found = []
    for line in shasums.decode("ascii").splitlines():
        match = re.fullmatch(r"([a-fA-F0-9]{64})\s+\*?(\S+)", line)
        if match and match[2] == filename:
            found.append(match[1].lower())
    actual = hashlib.sha256(archive).hexdigest()
    if len(found) != 1 or actual != found[0]:
        raise ValueError("Official Node archive checksum verification failed")
    return actual


def extract(archive: bytes, destination: Path, prefix: str) -> None:
    """Extract only ordinary files/directories and internal, non-dangling links."""
    if (
        destination.resolve(strict=True) != destination
        or destination.is_symlink()
        or any(destination.iterdir())
    ):
        raise ValueError("Node extraction requires a fresh canonical staging directory")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:xz") as source:
        entries = []
        names = set()
        links = set()
        for member in source.getmembers():
            path = PurePosixPath(member.name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or not path.parts
                or path.parts[0] != prefix
                or not (member.isdir() or member.isfile() or member.issym())
            ):
                raise ValueError("Unsafe Node archive member")
            relative = Path(*path.parts[1:])
            if relative in names:
                raise ValueError("Duplicate Node archive member")
            names.add(relative)
            if member.issym():
                links.add(relative)
                target = PurePosixPath(member.linkname)
                if target.is_absolute() or not member.linkname:
                    raise ValueError("Unsafe Node archive link")
                resolved = (destination / relative.parent / member.linkname).resolve()
                if not resolved.is_relative_to(destination):
                    raise ValueError("Escaping Node archive link")
            entries.append((member, relative))
        for _, relative in entries:
            if any(parent in links for parent in relative.parents):
                raise ValueError("Node archive member traverses a link")
        for member, relative in entries:
            if member.issym():
                continue
            target = destination / relative
            target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            if member.isdir():
                target.mkdir(mode=0o755, exist_ok=True)
                target.chmod(0o755)
            else:
                stream = source.extractfile(member)
                if stream is None:
                    raise ValueError("Missing Node archive member data")
                with stream, target.open("xb") as output:
                    output.write(stream.read())
                target.chmod(0o755 if member.mode & 0o111 else 0o644)
        for directory, _, _ in os.walk(destination):
            Path(directory).chmod(0o755)
        for member, relative in entries:
            if member.issym():
                target = destination / relative
                target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                target.symlink_to(member.linkname)
        for link in links:
            resolved = (destination / link).resolve(strict=True)
            if not resolved.is_relative_to(destination):
                raise ValueError("Escaping Node archive link chain")


def ensure_directory(path: Path) -> None:
    if not path.exists() and not path.is_symlink():
        runtime.validate_path(path.parent, path.parent)
        path.mkdir(mode=0o755)
        path.chmod(0o755)
    runtime.validate_path(path, path)
    if not path.is_dir():
        raise ValueError("Runtime store path is not a directory")


def verify_install(install: Path, root: Path, version: str, arch: str) -> None:
    if runtime.validate_path(install, root) != install or install.is_symlink():
        raise ValueError("Node installation must be canonical")
    marker = install / ".bootstrap-node.json"
    if runtime.validate_path(marker, root) != marker or marker.is_symlink():
        raise ValueError("Node provenance must be canonical")
    metadata = json.loads(marker.read_text())
    if (
        not isinstance(metadata, dict)
        or set(metadata) != {"schema", "version", "architecture", "sha256"}
        or type(metadata.get("schema")) is not int
        or metadata.get("schema") != 1
        or metadata.get("version") != version
        or metadata.get("architecture") != arch
        or not re.fullmatch(r"[a-f0-9]{64}", metadata.get("sha256", ""))
    ):
        raise ValueError("Foreign or invalid Node installation provenance")
    for directory, dirs, files in os.walk(install, followlinks=False):
        for name in dirs + files:
            runtime.validate_path(Path(directory) / name, root)
    node = install / "bin/node"
    if node.is_symlink() or not node.is_file() or not os.access(node, os.X_OK):
        raise ValueError("Invalid Node executable")
    for name in ("npm", "npx"):
        path = install / "bin" / name
        runtime.validate_path(path, root)
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError("Missing Node package CLI")
    result = subprocess.run(
        [str(node), "--version"],
        check=True,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(root)},
        timeout=30,
    )
    if result.stdout.strip() != f"v{version}":
        raise ValueError("Installed Node executable version mismatch")


def provision(request: str, root: Path = ROOT) -> dict:
    if os.geteuid() != 0:
        raise ValueError("Shared Node provisioning requires root")
    arch = architecture()
    if request != "latest":
        runtime.version_tuple(request)
    # Validate each ancestor before creating the next managed directory.
    missing = []
    parent = root
    while not parent.exists() and not parent.is_symlink():
        missing.append(parent)
        parent = parent.parent
    runtime.validate_path(parent, parent)
    for path in reversed(missing):
        ensure_directory(path)
    ensure_directory(root)
    lock_path = root / ".node-install.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "r+") as lock:
        info = os.fstat(lock.fileno())
        if (
            info.st_uid != 0
            or info.st_mode & 0o7022
            or not info.st_mode & 0o004
            or not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
        ):
            raise ValueError("Foreign or unsafe Node component lock")
        current = lock_path.lstat()
        if (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino):
            raise ValueError("Foreign Node component lock identity")
        fcntl.flock(lock, fcntl.LOCK_EX)
        # A malformed/foreign selection must never be silently replaced.
        if (root / "node.json").exists() or (root / "node.json").is_symlink():
            runtime.validate_record(root, "node", "latest")
        index = json.loads(download(BASE_URL + "index.json"))
        version = select_version(index, request, arch)
        ensure_directory(root / "node")
        install = root / "node" / f"v{version}"
        if not install.exists() and not install.is_symlink():
            filename = f"node-v{version}-linux-{arch}.tar.xz"
            url = BASE_URL + f"v{version}/"
            shasums = download(url + "SHASUMS256.txt")
            archive = download(url + filename)
            digest = checksum(shasums, filename, archive)
            stage = Path(tempfile.mkdtemp(prefix=".node-stage-", dir=root / "node"))
            stage.chmod(0o755)
            extract(archive, stage, filename.removesuffix(".tar.xz"))
            marker = stage / ".bootstrap-node.json"
            marker.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "version": version,
                        "architecture": arch,
                        "sha256": digest,
                    }
                )
                + "\n"
            )
            marker.chmod(0o644)
            verify_install(stage, root, version, arch)
            stage.rename(install)
        verify_install(install, root, version, arch)
        record = {
            "schema": 1,
            "request": request,
            "version": version,
            "node_bin": str(install / "bin"),
        }
        runtime.publish_record(root, "node", record)
        return runtime.validate_record(root, "node", request)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", default="latest")
    args = parser.parse_args()
    os.umask(0o022)
    try:
        record = provision(args.request)
    except (
        OSError,
        ValueError,
        TypeError,
        subprocess.SubprocessError,
        tarfile.TarError,
    ) as exc:
        print(f"Shared Node runtime failed: {exc}", file=sys.stderr)
        return 1
    print(f"Shared Node runtime selected: {record['version']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
