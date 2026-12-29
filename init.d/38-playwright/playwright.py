"""Immutable shared Playwright installer and fail-closed stdio/HTTP launcher.

Only apply provisions. Consumers never install or follow the mutable Node record.
Unsafe MCP server code can access every admitted mount and the host network.
"""

import argparse
import hashlib
import importlib.util
import ipaddress
import json
import os
import platform
import pwd
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path("/opt/bootstrap/playwright")
RUNTIMES = Path("/opt/bootstrap/runtimes")
PINS = {"cli": "1.66.1", "mcp": "0.0.88"}
ENGINES = {"cli": "1.66.1", "mcp": "1.67.0-alpha-2026-12-17"}
REVISIONS = {
    "cli": {
        "chromium": "1260",
        "chromium-headless-shell": "1260",
        "firefox": "1589",
        "webkit": "2413",
        "ffmpeg": "1013",
    },
    "mcp": {
        "chromium": "1259",
        "chromium-headless-shell": "1259",
        "firefox": "1588",
        "webkit": "2412",
        "ffmpeg": "1013",
    },
}
BROWSERS = ("chromium", "firefox", "webkit")
HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True


def runtime_module():
    location = HERE / "runtime.py"
    if not location.exists():
        location = HERE.parent / "lib/runtime.py"
    spec = importlib.util.spec_from_file_location("bootstrap_runtime", location)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = runtime_module()


def check(path: Path, uid: int = 0, tree: bool = False) -> Path:
    """Check no-follow ownership, canonical paths, links and consumer immutability."""
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError(f"noncanonical path: {path}")
    for entry in (path, *path.parents):
        info = entry.lstat()
        if (
            info.st_uid != uid
            or info.st_mode & 0o022
            or info.st_mode & 0o7000
            or stat.S_ISLNK(info.st_mode)
        ):
            raise ValueError(f"foreign, linked or writable path: {entry}")
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise ValueError(f"unsupported path type: {entry}")
        if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
            raise ValueError(f"linked file: {entry}")
        readable = 0o005 if stat.S_ISDIR(info.st_mode) else 0o004
        if info.st_mode & readable != readable:
            raise ValueError(f"consumer-unreadable path: {entry}")
    if tree:
        for directory, dirs, files in os.walk(path, followlinks=False):
            for name in dirs + files:
                entry = Path(directory) / name
                info = entry.lstat()
                if stat.S_ISLNK(info.st_mode):
                    # npm bin links are permitted only inside this release tree.
                    if info.st_uid != uid or not entry.resolve(
                        strict=True
                    ).is_relative_to(path):
                        raise ValueError(f"escaping release link: {entry}")
                    continue
                check(entry, uid)
    return path


def clean_env(node: Path, home: Path, browsers: Path) -> dict:
    return {
        "PATH": f"{node.parent}:/usr/bin:/bin",
        "HOME": str(home),
        "TMPDIR": str(home / "tmp"),
        "LANG": "C.UTF-8",
        "DEBIAN_FRONTEND": "noninteractive",
        "NEEDRESTART_MODE": "a",
        "PLAYWRIGHT_BROWSERS_PATH": str(browsers),
        "PLAYWRIGHT_SKIP_BROWSER_GC": "1",
        "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD": "1",
        "npm_config_registry": "https://registry.npmjs.org/",
        "npm_config_userconfig": "/dev/null",
        "npm_config_globalconfig": "/dev/null",
        "npm_config_cache": str(home / "npm-cache"),
    }


def execute(args: list, env: dict, capture: bool = False) -> str:
    result = subprocess.run(
        [str(a) for a in args],
        check=True,
        env=env,
        close_fds=True,
        stdout=subprocess.PIPE if capture else sys.stderr,
        text=True,
        timeout=1800,
    )
    return result.stdout if capture else ""


def host_platform() -> str:
    values = {}
    for line in Path("/etc/os-release").read_text().splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key] = value.strip('"')
    distro, version = values.get("ID"), values.get("VERSION_ID")
    if not (
        (distro == "debian" and version in {"12", "13"})
        or (distro == "ubuntu" and version in {"22.04", "24.04", "26.04"})
    ):
        raise ValueError("unsupported Playwright distribution; no fallback admitted")
    arch = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not arch:
        raise ValueError("Playwright requires Linux x64/arm64")
    return f"{distro}{version}-{arch}"


def engine_data(release: Path, kind: str, node: Path, env: dict) -> dict:
    prefix = release / "node_modules"
    package = prefix / ("@playwright/test" if kind == "cli" else "@playwright/mcp")
    metadata = json.loads((package / "package.json").read_text())
    if metadata["version"] != PINS[kind]:
        raise ValueError("package version mismatch")
    # Resolve with Node's own package algorithm; MCP and stable are never deduplicated.
    script = "console.log(require.resolve('playwright-core/package.json',{paths:[process.argv[1]]}))"
    core = Path(execute([node, "-e", script, package], env, True).strip()).parent
    if not core.is_relative_to(release):
        raise ValueError("engine escaped release")
    if json.loads((core / "package.json").read_text())["version"] != ENGINES[kind]:
        raise ValueError("actual engine does not match verified exact engine")
    manifest = json.loads((core / "browsers.json").read_text())["browsers"]
    revisions = {b["name"]: b["revision"] for b in manifest}
    for browser, revision in REVISIONS[kind].items():
        if revisions.get(browser) != revision:
            raise ValueError(f"unexpected {browser} revision")
    # Registry validates actual platform-specific paths, including WebKit overrides.
    script = (
        "const p=require(process.argv[1]); console.log(JSON.stringify(Object.fromEntries("
        "['chromium','firefox','webkit'].map(n=>[n,p[n].executablePath()])))));"
    )
    executables = json.loads(execute([node, "-e", script, core], env, True))
    installed_revisions = {}
    for browser, executable in executables.items():
        path = Path(executable)
        if not path.is_relative_to(release / "browsers"):
            raise ValueError("browser escaped versioned browser root")
        check(path)
        if not os.access(path, os.X_OK):
            raise ValueError("browser executable missing execute permission")
        directory = path.relative_to(release / "browsers").parts[0]
        match = re.fullmatch(browser + r"-([0-9]+)", directory)
        if not match:
            raise ValueError("browser executable lacks actual revision identity")
        installed_revisions[browser] = match[1]
    return {
        "release": str(release),
        "package": str(package),
        "core": str(core),
        "version": metadata["version"],
        "engine": ENGINES[kind],
        "revisions": {b: revisions[b] for b in REVISIONS[kind]},
        "installed_revisions": installed_revisions,
        "executables": executables,
        "entrypoint": str(package / "cli.js"),
    }


def atomic(path: Path, content: bytes, mode: int = 0o644) -> None:
    if path.exists() or path.is_symlink():
        check(path)
        if path.read_bytes() == content and stat.S_IMODE(path.stat().st_mode) == mode:
            return
    fd, temporary = tempfile.mkstemp(prefix=".publish-", dir=path.parent)
    with os.fdopen(fd, "wb") as stream:
        os.fchmod(stream.fileno(), mode)
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def validate_selection(record: dict) -> dict:
    if set(record) != {"schema", "node", "platform", "cli", "mcp", "launcher"}:
        raise ValueError("invalid selection fields")
    if (
        type(record["schema"]) is not int
        or record["schema"] != 1
        or record["platform"] != host_platform()
    ):
        raise ValueError("unsupported selection/platform")
    runtime._validate_data(RUNTIMES, "node", record["node"], "latest", "latest")
    if runtime.version_tuple(record["node"]["version"])[0] < 20:
        raise ValueError("selected Node must be >=20")
    node = Path(record["node"]["node_bin"]) / "node"
    check(node.parent.parent, tree=True)
    for kind in ("cli", "mcp"):
        data = record[kind]
        release = Path(data["release"])
        if release.parent != ROOT / "releases" or not re.fullmatch(
            r"[a-z0-9.+-]+", release.name
        ):
            raise ValueError("invalid release identity")
        check(release, tree=True)
        env = clean_env(node, release / "apply-home", release / "browsers")
        if engine_data(release, kind, node, env) != data:
            raise ValueError("selection does not match actual package/browser identity")
        check(Path(data["entrypoint"]))
    launcher = Path(record["launcher"]["root"])
    if set(record["launcher"]) != {"root", "sha256"} or set(
        record["launcher"]["sha256"]
    ) != {"playwright.py", "runtime.py", "smoke.cjs"}:
        raise ValueError("invalid launcher record")
    if launcher.parent != ROOT / "launchers":
        raise ValueError("invalid launcher identity")
    check(launcher, tree=True)
    for filename, digest in record["launcher"]["sha256"].items():
        if filename not in {"playwright.py", "runtime.py", "smoke.cjs"}:
            raise ValueError("invalid launcher file")
        if hashlib.sha256((launcher / filename).read_bytes()).hexdigest() != digest:
            raise ValueError("launcher identity mismatch")
    return record


def selection() -> dict:
    path = check(ROOT / "selection.json")
    if stat.S_IMODE(path.stat().st_mode) != 0o644:
        raise ValueError("selection must be 0644")
    return validate_selection(json.loads(path.read_text()))


def apply(playwright_pin: str, mcp_pin: str) -> None:
    if os.geteuid() != 0:
        raise ValueError("apply requires operator root invocation")
    os.umask(0o022)
    if (playwright_pin, mcp_pin) != (PINS["cli"], PINS["mcp"]):
        raise ValueError("only reviewed exact pins 1.66.1/0.0.88 are admitted")
    actual_platform = host_platform()
    try:
        node_record = runtime.validate_record(RUNTIMES, "node", "latest")
    except (ValueError, OSError) as exc:
        raise ValueError(
            "validated shared Node missing; run ./init.sh 25-node-runtime"
        ) from exc
    if runtime.version_tuple(node_record["version"])[0] < 20:
        raise ValueError(
            "shared Node must be >=20; select compatible Node and run step 25"
        )
    node = Path(node_record["node_bin"]) / "node"
    npm = node.parent.parent / "lib/node_modules/npm/bin/npm-cli.js"
    runtime.validate_path(npm, RUNTIMES)
    # Validate existing parents before making anything; never repair foreign state.
    parent = ROOT
    while not parent.exists():
        parent = parent.parent
    check(parent)
    ROOT.mkdir(mode=0o755, parents=True, exist_ok=True)
    check(ROOT)
    with runtime.component_lock(ROOT, "apply"):
        previous = selection() if (ROOT / "selection.json").exists() else None
        for name in ("releases", "launchers"):
            (ROOT / name).mkdir(mode=0o755, exist_ok=True)
            check(ROOT / name)
        data = {}
        for kind in ("cli", "mcp"):
            release = (
                ROOT
                / "releases"
                / f"{kind}-{PINS[kind]}-node-{node_record['version']}-{actual_platform}"
            )
            if release.exists():
                check(release, tree=True)
                if not (release / ".complete").is_file():
                    raise ValueError(
                        f"incomplete retained release; operator review required: {release}"
                    )
            else:
                release.mkdir(mode=0o755)
                home = release / "apply-home"
                home.mkdir(mode=0o755)
                (home / "tmp").mkdir(mode=0o755)
                browsers = release / "browsers"
                browsers.mkdir(mode=0o755)
                env = clean_env(node, home, browsers)
                package = "@playwright/test" if kind == "cli" else "@playwright/mcp"
                execute(
                    [
                        node,
                        npm,
                        "install",
                        "--prefix",
                        release,
                        "--ignore-scripts",
                        "--no-audit",
                        "--no-fund",
                        "--save-exact",
                        f"{package}@{PINS[kind]}",
                    ],
                    env,
                )
                core = release / "node_modules/playwright-core"
                # Resolve actual core before executing any package installer.
                script = "console.log(require.resolve('playwright-core/package.json',{paths:[process.argv[1]]}))"
                pkg = release / "node_modules" / package
                core = Path(
                    execute([node, "-e", script, pkg], env, True).strip()
                ).parent
                if not core.is_relative_to(release):
                    raise ValueError("foreign engine")
                if (
                    json.loads((core / "package.json").read_text())["version"]
                    != ENGINES[kind]
                ):
                    raise ValueError("unreviewed engine dependency")
                check(release, tree=True)
                # No fallback platforms; upstream dependency ownership is per engine.
                execute(["/usr/bin/apt-get", "install", "-y", "bubblewrap"], env)
                execute([node, core / "cli.js", "install-deps", *BROWSERS], env)
                env.pop("PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD")
                execute(
                    [node, core / "cli.js", "install", "--no-remove", *BROWSERS], env
                )
                check(release, tree=True)
                atomic(release / ".complete", b"1\n")
            env = clean_env(node, release / "apply-home", release / "browsers")
            data[kind] = engine_data(release, kind, node, env)
        sources = {
            "playwright.py": HERE / "playwright.py",
            "runtime.py": HERE.parent / "lib/runtime.py",
            "smoke.cjs": HERE / "smoke.cjs",
        }
        hashes = {
            name: hashlib.sha256(path.read_bytes()).hexdigest()
            for name, path in sources.items()
        }
        identity = hashlib.sha256(
            json.dumps(hashes, sort_keys=True).encode()
        ).hexdigest()
        launcher = ROOT / "launchers" / identity
        launcher.mkdir(mode=0o755, exist_ok=True)
        check(launcher, tree=True)
        for name, path in sources.items():
            if (launcher / name).exists() and (
                launcher / name
            ).read_bytes() != path.read_bytes():
                raise ValueError("foreign content in immutable launcher tree")
            atomic(launcher / name, path.read_bytes())
        record = {
            "schema": 1,
            "node": node_record,
            "platform": actual_platform,
            **data,
            "launcher": {"root": str(launcher), "sha256": hashes},
        }
        validate_selection(record)
        # Stable dispatcher validates selection before loading its retained launcher.
        dispatcher = ROOT / "dispatch.py"
        if dispatcher.exists() and not dispatcher.read_text().startswith(
            '"""Root-owned dispatcher;'
        ):
            raise ValueError("foreign dispatcher")
        atomic(dispatcher, (HERE / "dispatch.py").read_bytes())
        check(Path("/usr/local/bin"))
        for name, mode in [
            ("bootstrap-playwright", "cli"),
            ("bootstrap-playwright-mcp", "mcp"),
            ("bootstrap-playwright-mcp-http", "mcp-http"),
        ]:
            wrapper = (
                "#!/usr/bin/env bash\n# bootstrap-owned shared Playwright\nset -euo pipefail\n"
                f'exec /usr/bin/python3 -I {dispatcher} {mode} "$@"\n'
            )
            target = Path("/usr/local/bin") / name
            if target.exists() or target.is_symlink():
                check(target)
                if "# bootstrap-owned shared Playwright\n" not in target.read_text():
                    raise ValueError("foreign shared Playwright wrapper")
            atomic(target, wrapper.encode(), 0o755)
        if previous != record:
            atomic(
                ROOT / "selection.json",
                (json.dumps(record, sort_keys=True) + "\n").encode(),
            )
        print(
            "Shared Playwright selection validated; no services activated.",
            file=sys.stderr,
        )


def check_resolver(source: Path) -> Path:
    """Admit only fixed systemd-resolved DNS data, never its runtime directory."""
    directory = Path("/run/systemd/resolve")
    if source not in {directory / "resolv.conf", directory / "stub-resolv.conf"}:
        return check(source)
    uid = pwd.getpwnam("systemd-resolve").pw_uid
    if not 0 < uid < 1000:
        raise ValueError("systemd-resolve must be a system account")
    check(directory.parent)
    for entry, kind, readable in (
        (directory, stat.S_ISDIR, 0o005),
        (source, stat.S_ISREG, 0o004),
    ):
        info = entry.lstat()
        if (
            info.st_uid not in {0, uid}
            or info.st_mode & 0o7022
            or not kind(info.st_mode)
            or info.st_mode & readable != readable
            or (entry == source and info.st_nlink != 1)
        ):
            raise ValueError("unsafe systemd-resolved DNS data")
    return source


def system_mounts() -> list[tuple[str, str]]:
    """Fixed library/font/DNS closure, never /usr, /etc, /run or caller state."""
    arch = {"x86_64": "x86_64-linux-gnu", "aarch64": "aarch64-linux-gnu"}[
        platform.machine()
    ]
    candidates = [
        f"/usr/lib/{arch}",
        "/usr/lib64",
        "/usr/lib/locale",
        "/usr/share/fonts",
        "/usr/share/fontconfig",
        "/usr/share/mime",
        "/usr/share/glib-2.0/schemas",
        "/usr/share/zoneinfo",
        "/etc/fonts",
        "/etc/ld.so.cache",
        "/etc/resolv.conf",
        "/etc/hosts",
        "/etc/nsswitch.conf",
        "/usr/bin/dash",
        "/usr/bin/bash",
        "/usr/bin/env",
        "/usr/bin/dirname",
        "/usr/bin/uname",
    ]
    mounts = []
    for name in candidates:
        path = Path(name)
        if path.exists():
            source = path.resolve(strict=True)
            if name == "/etc/resolv.conf":
                check_resolver(source)
            else:
                check(source)
            mounts.append((str(source), name))
            if source.is_dir():
                for directory, dirs, files in os.walk(source, followlinks=False):
                    for filename in dirs + files:
                        entry = Path(directory) / filename
                        resolved = entry.resolve(strict=True)
                        check(resolved)
                        if entry.is_symlink():
                            runtime.validate_path(entry, Path("/"))
                            immediate = Path(
                                os.path.normpath(str(entry.parent / os.readlink(entry)))
                            )
                            if not resolved.is_relative_to(source) and not any(
                                resolved.is_relative_to(Path(base))
                                for base in (
                                    "/usr/lib",
                                    "/usr/share/fonts",
                                    "/usr/share/fontconfig",
                                    "/etc/fonts",
                                )
                            ):
                                raise ValueError(
                                    "system dependency link escapes admitted closure"
                                )
                            if not immediate.is_relative_to(source):
                                # Bind just the target of an alternatives/font
                                # link, not its entire configuration directory.
                                mounts.append((str(resolved), str(immediate)))
                            if not resolved.is_relative_to(source):
                                mounts.append((str(resolved), str(resolved)))
    if not Path(f"/usr/lib/{arch}").is_dir():
        raise ValueError("missing system dependency library closure")
    return mounts


def sandbox_command(
    record: dict, kind: str, browser: str, config_fd: int | None = None
) -> list[str]:
    if browser not in BROWSERS:
        raise ValueError("invalid browser selector")
    if kind not in {"cli", "mcp", "mcp-http"}:
        raise ValueError("invalid launcher kind")
    if kind == "mcp-http" and browser != "chromium":
        raise ValueError("HTTP requires Chromium")
    bwrap = check(Path("/usr/bin/bwrap"))
    if bwrap.stat().st_mode & 0o6000:
        raise ValueError("setuid bubblewrap is not admitted")
    node = Path(record["node"]["node_bin"]) / "node"
    data = record["mcp" if kind == "mcp-http" else kind]
    release = Path(data["release"])
    launcher = Path(record["launcher"]["root"])
    args = [
        str(bwrap),
        "--die-with-parent",
        "--new-session",
        "--unshare-user",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--tmpfs",
        "/",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/home",
        "--dir",
        "/home/browser",
        "--dir",
        "/home/browser/tmp",
        "--dir",
        "/home/browser/output",
        "--dir",
        "/work",
        "--chdir",
        "/work",
    ]
    # Nested namespaces remain enabled for Chromium; network deliberately shared.
    mounts = system_mounts() + [
        (str(node.parent.parent), str(node.parent.parent)),
        (str(release / "node_modules"), str(release / "node_modules")),
        (str(release / "browsers"), str(release / "browsers")),
        (str(launcher / "smoke.cjs"), str(launcher / "smoke.cjs")),
    ]
    for source, target in mounts:
        args += ["--ro-bind", source, target]
    args += [
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--dir",
        "/bin",
        "--symlink",
        "/usr/bin/dash",
        "/bin/sh",
        "--symlink",
        "/usr/bin/bash",
        "/bin/bash",
    ]
    env = {
        "PATH": f"{node.parent}:/usr/bin:/bin",
        "HOME": "/home/browser",
        "TMPDIR": "/home/browser/tmp",
        "XDG_CACHE_HOME": "/home/browser/cache",
        "XDG_CONFIG_HOME": "/home/browser/config",
        "LANG": "C.UTF-8",
        "PLAYWRIGHT_BROWSERS_PATH": str(release / "browsers"),
        "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD": "1",
        "PLAYWRIGHT_SKIP_BROWSER_GC": "1",
    }
    for key, value in env.items():
        args += ["--setenv", key, value]
    if kind in {"mcp", "mcp-http"}:
        if config_fd is None:
            raise ValueError("missing owned MCP configuration")
        args += [
            "--ro-bind-data",
            str(config_fd),
            "/mcp.json",
            "--",
            str(node),
            data["entrypoint"],
            "--config",
            "/mcp.json",
        ]
    else:
        args += [
            "--",
            str(node),
            str(launcher / "smoke.cjs"),
            data["core"],
            browser,
            data["executables"][browser],
        ]
    return args


def launch(kind: str, arguments: list[str]) -> int:
    if os.geteuid() == 0:
        raise ValueError("consumer entrypoints require a non-root identity")
    if kind not in {"cli", "mcp", "mcp-http"}:
        raise ValueError("invalid launcher kind")
    server = None
    if kind == "mcp-http":
        if len(arguments) != 2 or arguments[1] != "8931":
            raise ValueError("usage: bootstrap-playwright-mcp-http PRIVATE_IPV4 8931")
        gateway = ipaddress.IPv4Address(arguments[0])
        if not any(
            gateway in ipaddress.IPv4Network(network)
            for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        ):
            raise ValueError("HTTP requires an RFC1918 private IPv4 address")
        server = {
            "host": str(gateway),
            "port": 8931,
            "allowedHosts": [f"{gateway}:8931"],
        }
    record = selection()
    if kind == "cli" and arguments == ["inventory"]:
        print(json.dumps(record, indent=2, sort_keys=True))
        return 0
    if kind != "mcp-http" and arguments == ["--version"]:
        print(PINS[kind])
        return 0
    if kind == "cli" and arguments and arguments[0] in {"test", "--help"}:
        # Native project tests intentionally run as the caller, not inside MCP's
        # mount closure. Project inputs never become MCP mounts or startup options.
        parent = Path.home() / ".tmpdir"
        if (
            not parent.is_dir()
            or parent.is_symlink()
            or parent.stat().st_uid != os.geteuid()
        ):
            raise ValueError("native CLI requires user-owned HOME/.tmpdir")
        home = Path(tempfile.mkdtemp(prefix="playwright-cli-", dir=parent))
        (home / "tmp").mkdir(mode=0o700)
        node = Path(record["node"]["node_bin"]) / "node"
        env = clean_env(node, home, Path(record["cli"]["release"]) / "browsers")
        return subprocess.run(
            [str(node), record["cli"]["entrypoint"], *arguments],
            check=False,
            env=env,
            close_fds=True,
        ).returncode
    if kind == "cli":
        if not arguments or arguments[0] != "smoke" or len(arguments) > 2:
            raise ValueError(
                "usage: bootstrap-playwright test [args]|--help|inventory|--version|smoke [chromium|firefox|webkit]"
            )
        browser = arguments[1] if len(arguments) == 2 else "chromium"
    elif kind == "mcp-http":
        browser = "chromium"
    else:
        if len(arguments) > 1:
            raise ValueError("only one fixed browser selector is admitted")
        browser = arguments[0] if arguments else "chromium"
    if browser not in BROWSERS:
        raise ValueError("browser must be chromium, firefox or webkit")
    if kind in {"mcp", "mcp-http"}:
        if not hasattr(os, "memfd_create"):
            raise ValueError(
                "Linux system Python memfd support is required; no fallback"
            )
        config = {
            "browser": {
                "browserName": browser,
                "isolated": True,
                "launchOptions": {
                    "headless": True,
                    "chromiumSandbox": True,
                    "executablePath": record["mcp"]["executables"][browser],
                },
            },
            "webmcp": False,
            "ignoreRoots": True,
            "capabilities": [],
            "outputDir": "/home/browser/output",
            "imageResponses": "allow",
        }
        if server is not None:
            config["server"] = server
        fd = os.memfd_create(
            "bootstrap-mcp-config", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING
        )
        try:
            os.write(fd, json.dumps(config).encode())
            os.lseek(fd, 0, os.SEEK_SET)
            import fcntl

            fcntl.fcntl(
                fd,
                fcntl.F_ADD_SEALS,
                fcntl.F_SEAL_WRITE
                | fcntl.F_SEAL_GROW
                | fcntl.F_SEAL_SHRINK
                | fcntl.F_SEAL_SEAL,
            )
            command = sandbox_command(record, kind, browser, fd)
            return subprocess.run(
                command, check=False, env={}, close_fds=True, pass_fds=(fd,)
            ).returncode
        finally:
            os.close(fd)
    return subprocess.run(
        sandbox_command(record, kind, browser), check=False, env={}, close_fds=True
    ).returncode


def main() -> int:
    try:
        if len(sys.argv) > 1 and sys.argv[1] in {"cli", "mcp", "mcp-http"}:
            return launch(sys.argv[1], sys.argv[2:])
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("command", choices=["apply"])
        parser.add_argument("--playwright", required=True)
        parser.add_argument("--mcp", required=True)
        args = parser.parse_args()
        apply(args.playwright, args.mcp)
        return 0
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"Shared Playwright refused: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
