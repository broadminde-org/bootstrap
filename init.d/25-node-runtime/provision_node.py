"""Provision immutable official Node distributions without controlling services."""

import argparse
import fcntl
import hashlib
import io
import json
import os
import platform
import re
import shutil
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
            resolved = runtime.validate_path(Path(directory) / name, root)
            if not resolved.is_relative_to(install):
                raise ValueError("Node dependency escapes installation")
    node = install / "bin/node"
    if node.is_symlink() or not node.is_file() or not os.access(node, os.X_OK):
        raise ValueError("Invalid Node executable")
    for name in ("npm", "npx"):
        path = install / "bin" / name
        runtime.validate_path(path, root)
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError("Missing Node package CLI")
    actual = runtime.actual_version(node, "node")
    if actual != version:
        raise ValueError(
            f"Installed Node executable version mismatch at {node}: "
            f"expected {version}, found {actual}"
        )


def mountpoints() -> set[Path]:
    """Read kernel mount boundaries, including same-filesystem bind mounts."""
    result = set()
    identities = set()
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields = line.split()
        if (
            len(fields) < 10
            or not fields[0].isdigit()
            or not fields[1].isdigit()
            or not re.fullmatch(r"[0-9]+:[0-9]+", fields[2])
            or fields.count("-") != 1
            or fields.index("-") < 6
            or len(fields) != fields.index("-") + 4
            or fields[0] in identities
        ):
            raise ValueError("Invalid Node cleanup mount evidence")
        identities.add(fields[0])
        # Field 4 is a filesystem root identity (e.g. nsfs net:[ID]), not
        # necessarily a path. Field 5 is the canonical namespace mountpoint.
        encoded = fields[4]
        if re.search(r"\\(?!040|011|012|134)", encoded):
            raise ValueError("Invalid Node cleanup mountpoint escape")
        decoded = re.sub(r"\\(040|011|012|134)", lambda m: chr(int(m[1], 8)), encoded)
        path = Path(decoded)
        if not path.is_absolute() or str(path) != decoded or ".." in path.parts:
            raise ValueError("Invalid Node cleanup mountpoint")
        result.add(path)
    if Path("/") not in result:
        raise ValueError("Missing Node cleanup mount evidence")
    return result


def new_stage(store: Path) -> Path:
    """Publish protected attempt identity before creating its staging directory."""
    fd, name = tempfile.mkstemp(prefix=".node-attempt-", suffix=".json", dir=store)
    receipt = Path(name)
    stage = store / receipt.name.replace(".node-attempt-", ".node-stage-").removesuffix(
        ".json"
    )
    identity = os.fstat(fd)
    stage_identity = None
    try:
        with os.fdopen(fd, "w") as stream:
            os.fchmod(stream.fileno(), 0o644)
            json.dump({"schema": 1, "stage": stage.name}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        stage.mkdir(mode=0o755)
        stage_identity = stage.lstat()
        stage.chmod(0o755)
    except Exception:
        # Only this still-owned attempt may remove an incomplete receipt;
        # discovered malformed receipts remain inadmissible to clean_stages.
        runtime.validate_path(store, store)
        boundaries = mountpoints()
        if receipt in boundaries or any(p.is_relative_to(stage) for p in boundaries):
            raise ValueError("Mounted Node attempt creation state")
        runtime._safe_entry(receipt, 0)
        current = receipt.lstat()
        if (
            not stat.S_ISREG(current.st_mode)
            or current.st_nlink != 1
            or (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino)
        ):
            raise ValueError("Changed Node attempt creation receipt")
        if stage_identity is not None:
            runtime.validate_path(stage, store)
            current_stage = stage.lstat()
            if stage.is_symlink() or (
                current_stage.st_dev,
                current_stage.st_ino,
            ) != (stage_identity.st_dev, stage_identity.st_ino):
                raise ValueError("Changed Node attempt creation directory")
            stage.rmdir()
        receipt.unlink()
        raise
    return stage


def clean_stages(store: Path, root: Path) -> None:
    """Remove only validated abandoned staging trees under the install lock."""
    runtime.validate_path(store, root)
    stages = list(store.glob(".node-stage-*"))
    receipts = list(store.glob(".node-attempt-*.json"))
    admitted = set()
    for receipt in receipts:
        if runtime.validate_path(receipt, root) != receipt or receipt.is_symlink():
            raise ValueError("Foreign Node attempt receipt")
        info = receipt.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o644
        ):
            raise ValueError("Unsafe Node attempt receipt")
        stage_name = receipt.name.replace(
            ".node-attempt-", ".node-stage-"
        ).removesuffix(".json")
        fd = os.open(receipt, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd) as stream:
            opened = os.fstat(stream.fileno())
            if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                raise ValueError("Changed Node attempt receipt identity")
            data = json.load(stream)
        if (
            data != {"schema": 1, "stage": stage_name}
            or type(data.get("schema")) is not int
        ):
            raise ValueError("Invalid Node attempt receipt")
        admitted.add(store / stage_name)
    boundaries = mountpoints()
    if any(boundary == receipt for boundary in boundaries for receipt in receipts):
        raise ValueError("Mounted Node attempt receipt")
    device = store.stat().st_dev
    # Validate every entry before deleting anything; never follow staging links.
    for stage in stages:
        if stage not in admitted:
            raise ValueError("Unmarked Node staging path; operator review required")
        if any(boundary.is_relative_to(stage) for boundary in boundaries):
            raise ValueError("Mounted Node staging tree")
        if stage.is_symlink() or not stage.is_dir():
            raise ValueError("Foreign Node staging path")
        runtime.validate_path(stage, root)
        if stage.stat().st_dev != device or stage.is_mount():
            raise ValueError("Mounted Node staging path")
        for directory, dirs, files in os.walk(stage, followlinks=False):
            for name in dirs + files:
                path = Path(directory) / name
                runtime._safe_entry(path, 0, True)
                info = path.lstat()
                if info.st_dev != device or path.is_mount():
                    raise ValueError("Mounted Node staging entry")
                if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
                    raise ValueError("Linked Node staging file")
    if not shutil.rmtree.avoids_symlink_attacks:
        raise ValueError("Safe Node staging cleanup is unavailable")
    for stage in stages:
        shutil.rmtree(stage)
    for receipt in receipts:
        receipt.unlink()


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
        ensure_directory(root / "node")
        exact = request != "latest" and len(runtime.version_tuple(request)) == 3
        retained = root / "node" / f"v{request.removeprefix('v')}"
        if exact and (retained.exists() or retained.is_symlink()):
            version = request.removeprefix("v")
            verify_install(retained, root, version, arch)
        else:
            index = json.loads(download(BASE_URL + "index.json"))
            version = select_version(index, request, arch)
        install = root / "node" / f"v{version}"
        clean_stages(root / "node", root)
        if not install.exists() and not install.is_symlink():
            filename = f"node-v{version}-linux-{arch}.tar.xz"
            url = BASE_URL + f"v{version}/"
            shasums = download(url + "SHASUMS256.txt")
            archive = download(url + filename)
            digest = checksum(shasums, filename, archive)
            stage = new_stage(root / "node")
            try:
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
            finally:
                clean_stages(root / "node", root)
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
