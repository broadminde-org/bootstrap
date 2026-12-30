"""Root-only coordinator admission, protected projection and targeted activation.

Offline tests call functions with mocked subprocess/HTTP boundaries. No Docker
command is executed on import. The CLI is an operator provisioning entry point.
"""

from __future__ import annotations

import argparse
import grp
import hashlib
import json
import os
import re
import stat
import subprocess
import time
import urllib.request
from pathlib import Path

import caddy_preflight
import coordinator
import playwright_service
import project_inputs
import release_contract
import yaml


class OperationError(RuntimeError):
    """Fixed operation selector and screened subprocess failure."""

    def __init__(self, operation: str, error: Exception):
        self.operation = operation
        self.reason = safe_reason(error)
        super().__init__("Coordinator operation failed")


def safe_reason(error: Exception) -> str:
    """Only fixed reviewed reasons may cross the private diagnostic boundary."""
    reasons = {
        "versions.omnigent must be an exact X.Y.Z release string",
        "Official latest release metadata is not a stable exact release",
        "Configured release changed after preflight",
        "Configured image changed after preflight",
        "Registry content digest mismatch",
        "Requested digest has no unique matching Linux platform",
        "SPDX image release/source association mismatch",
        "SPDX application package release mismatch",
        "Missing or ambiguous official registry attestation",
        "Unsafe coordinator ownership or mode",
        "Unexpected coordinator permissions",
        "Mode or canonical URL change requires reviewed migration",
        "Existing human admin seed inputs are required",
        "Coordinator did not become ready",
        "Foreign coordinator container",
        "Standalone port is occupied",
        "Invalid Caddy mode",
        "Required Caddy is unavailable",
        "Invalid standalone port",
    }
    if type(error) is ValueError and str(error) in reasons:
        return "INPUT_INVALID: " + str(error)
    if isinstance(error, subprocess.TimeoutExpired):
        return "OPERATION_TIMEOUT: check daemon/helper availability before rerunning"
    if isinstance(error, subprocess.CalledProcessError):
        return f"OPERATION_FAILED: exit={error.returncode}; check daemon/helper availability and admitted state"
    if isinstance(error, OSError):
        return "IO_FAILED: check network availability, file access and installed prerequisites"
    if isinstance(error, (ValueError, TypeError, KeyError)):
        return "DATA_INVALID: check configuration schema and retained ownership/release evidence"
    return (
        "INTERNAL_FAILED: review the reported source location; private details withheld"
    )


def command(argv: list[str], environment: dict | None = None) -> str:
    try:
        result = subprocess.run(
            argv,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
    except (subprocess.SubprocessError, OSError) as error:
        # Only fixed selectors, never argv or captured Compose/helper output.
        operation = "helper"
        if argv[0] == "docker":
            operation = (
                "compose"
                if len(argv) > 1 and argv[1] == "compose"
                else "container-inspection"
            )
        elif argv[0] == "/usr/local/bin/caddy-route":
            operation = "private-route"
        raise OperationError(operation, error) from error
    return result.stdout


def admit(
    path: Path,
    *,
    directory: bool = False,
    mode: int | None = None,
    runtime_data: bool = False,
) -> None:
    """Refuse links, foreign ownership, writable ancestors and hard-linked files."""
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Unsafe coordinator path")
    admins = grp.getgrnam("admins").gr_gid
    for parent in [*reversed(path.parents), path]:
        if not parent.exists() and not parent.is_symlink():
            continue
        metadata = parent.lstat()
        shared = metadata.st_gid == admins
        if (
            metadata.st_uid
            not in ((os.geteuid(),) if parent == path else (0, os.geteuid()))
            or stat.S_ISLNK(metadata.st_mode)
            or metadata.st_mode & (0o002 if shared else 0o022)
        ):
            raise ValueError("Unsafe coordinator ownership or mode")
        if parent != path and not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("Unsafe coordinator ancestor")
    if path.exists():
        metadata = path.lstat()
        if mode is not None and metadata.st_gid != admins:
            raise ValueError("Coordinator requires admins group")
        if directory:
            if not stat.S_ISDIR(metadata.st_mode):
                raise ValueError("Unexpected coordinator directory")
        elif not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("Unexpected coordinator file")
        actual_mode = stat.S_IMODE(metadata.st_mode)
        allowed_modes = (0o700, 0o2700, 0o2770) if directory else (0o600, 0o660)
        if runtime_data:
            allowed_modes += (0o755, 0o2755) if directory else (0o644,)
        if mode is not None and actual_mode not in allowed_modes:
            raise ValueError("Unexpected coordinator permissions")


def publish(path: Path, content: bytes) -> None:
    """Reuse the root projection's inode-pinned compare-before-write publisher."""
    admins = grp.getgrnam("admins").gr_gid
    admit(path, mode=0o660)
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        os.fchown(fd, -1, admins)
        os.close(fd)
    parent = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.parts[1:-1]:
            child = os.open(
                component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
            )
            os.close(parent)
            parent = child
        target = os.open(
            path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
        )
        metadata = os.fstat(target)
        parent_metadata = os.fstat(parent)
        if (
            metadata.st_uid != os.geteuid()
            or metadata.st_nlink != 1
            or not stat.S_ISREG(metadata.st_mode)
            or metadata.st_gid != admins
            or stat.S_IMODE(metadata.st_mode) not in (0o600, 0o660)
            or parent_metadata.st_uid != os.geteuid()
            or parent_metadata.st_gid != admins
            or stat.S_IMODE(parent_metadata.st_mode) != 0o2770
        ):
            os.close(target)
            raise ValueError("Unsafe coordinator publication inode")
    except BaseException:
        os.close(parent)
        raise
    destination = target, parent, path.name
    try:
        project_inputs.publish_environment(
            destination, content, mode=0o660, group=admins
        )
    finally:
        os.close(destination[0])
        os.close(destination[1])


def open_directory(path: Path) -> int:
    """Pin a directory through a no-follow traversal of every component."""
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.parts[1:]:
            child = os.open(
                component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
            )
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def shared_directory(path: Path, *, runtime_data: bool = False) -> None:
    """Migrate only an admitted coordinator directory, pinned without symlinks."""
    admins = grp.getgrnam("admins").gr_gid
    admit(path, directory=True, mode=0o2770, runtime_data=runtime_data)
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        # Only newly created directories may receive a group assignment.
        fd = open_directory(path)
        try:
            if os.fstat(fd).st_uid != os.geteuid():
                raise ValueError("Unsafe fresh coordinator directory")
            os.fchown(fd, -1, admins)
        finally:
            os.close(fd)
    admit(path, directory=True, mode=0o2770, runtime_data=runtime_data)
    expected = path.lstat()
    fd = open_directory(path)
    try:
        metadata = os.fstat(fd)
        if (
            (metadata.st_dev, metadata.st_ino) != (expected.st_dev, expected.st_ino)
            or metadata.st_uid != os.geteuid()
            or metadata.st_gid != admins
            or stat.S_IMODE(metadata.st_mode)
            not in ((0o700, 0o2700, 0o2770) + ((0o755, 0o2755) if runtime_data else ()))
        ):
            raise ValueError("Coordinator directory changed during admission")
        os.fchmod(fd, 0o2770)
    finally:
        os.close(fd)


def shared_file(path: Path, *, runtime_data: bool = False) -> None:
    """Normalize admitted persistent state without replacing its inode or bytes."""
    admit(path, mode=0o660, runtime_data=runtime_data)
    expected = path.lstat()
    parent = open_directory(path.parent)
    try:
        fd = os.open(
            path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
        )
    finally:
        os.close(parent)
    try:
        metadata = os.fstat(fd)
        if (
            (metadata.st_dev, metadata.st_ino) != (expected.st_dev, expected.st_ino)
            or metadata.st_uid != os.geteuid()
            or metadata.st_gid != grp.getgrnam("admins").gr_gid
            or not stat.S_ISREG(metadata.st_mode)
            or metadata.st_nlink != 1
            or stat.S_IMODE(metadata.st_mode)
            not in ((0o600, 0o660) + ((0o644,) if runtime_data else ()))
        ):
            raise ValueError("Coordinator file changed during admission")
        os.fchmod(fd, 0o660)
    finally:
        os.close(fd)


def selection(
    configuration: dict,
    *,
    infra: Path = Path("/opt/infra"),
    admitted_release: str | None = None,
) -> dict:
    section = configuration.get("omnigent", {})
    versions = configuration.get("versions", {})
    if not isinstance(section, dict) or not isinstance(versions, dict):
        raise TypeError("Invalid coordinator configuration")
    request, image = versions.get("omnigent"), section.get("image")
    if "omnigent" in versions and request is None:
        raise ValueError("versions.omnigent must be an exact X.Y.Z release string")
    if admitted_release is not None:
        release = release_contract.resolve_release(admitted_release)
        if request is not None and release_contract.resolve_release(request) != release:
            raise ValueError("Configured release changed after preflight")
    else:
        release = release_contract.resolve_release(request)
    if "image" in section and (not isinstance(image, str) or not image):
        raise ValueError(
            "Omit omnigent.image for automatic resolution; overrides must be digest references"
        )
    caddy = section.get("caddy", {})
    capabilities = configuration.get("capabilities", {})
    if not isinstance(caddy, dict) or not isinstance(capabilities, dict):
        raise TypeError("Invalid Caddy configuration")
    mode = caddy.get("mode", "auto")
    if mode not in {"auto", "disabled", "required"}:
        raise ValueError("Invalid Caddy mode")
    port = section.get("port", 6767)
    if isinstance(port, str) and re.fullmatch(r"[0-9]{1,5}", port):
        port = int(port)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid standalone port")
    if section.get("host") not in (None, "", "127.0.0.1"):
        raise ValueError("Native host binds require operator retirement")
    hostname = caddy.get("hostname", "")
    if hostname:
        caddy_preflight.validate_hostname(hostname)
    app = caddy.get("route_app", "omnigent")
    if (
        not isinstance(app, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", app)
        or app.endswith("-wildcard")
    ):
        raise ValueError("Invalid route app")
    enabled = capabilities.get("caddy") is True
    if capabilities.get("docker") is not True:
        raise ValueError("Docker capability is required")
    integrated = False
    if mode != "disabled" and enabled:
        discovered = command(
            [
                "/usr/bin/python3",
                str(Path(__file__).with_name("caddy_preflight.py")),
                "discovery",
                str(infra / "caddy/central.json"),
            ]
        ).strip()
        integrated = discovered == "present" and bool(hostname)
        if discovered == "present" and not hostname:
            raise ValueError(
                "Present Caddy needs an explicit hostname or disabled mode"
            )
    if mode == "required" and not integrated:
        raise ValueError("Required Caddy is unavailable")
    if not integrated and (hostname or app != "omnigent"):
        raise ValueError("Standalone contradicts supplied integration inputs")
    endpoint = f"https://{hostname}" if integrated else f"http://127.0.0.1:{port}"
    if image is not None:
        coordinator.Inputs(
            release,
            image,
            "integrated" if integrated else "standalone",
            port,
            infra / "omnigent/config.yaml",
            infra / "omnigent/data",
        )
    return {
        "version": release,
        "image": image,
        "integrated": integrated,
        "hostname": hostname,
        "port": port,
        "server_url": endpoint,
        "route_app": app,
    }


def route_policy(selected: dict) -> dict:
    return {
        "version": 1,
        "hostname": selected["hostname"],
        "allowed_sources": [],
        "upstream": {"transport": "edge_tcp", "host": "omnigent", "port": 8000},
    }


def route_admission(report: dict, selected: dict, *, required: bool = False) -> None:
    if (
        report.get("status") != "effective"
        or report.get("pending_recovery") is not False
        or report.get("pending_provision") is not False
        or not isinstance(report.get("routes"), list)
    ):
        raise ValueError("Private route registry must be settled")
    matches = [
        row for row in report["routes"] if row.get("app") == selected["route_app"]
    ]
    if len(matches) > 1 or (required and not matches):
        raise ValueError("Missing or duplicate route")
    for row in matches:
        if row.get("intent") != "private":
            raise ValueError("Existing route is not private")
        if any(row.get(key) != value for key, value in route_policy(selected).items()):
            raise ValueError(
                "Existing native upstream, deny or route drift requires reviewed retirement"
            )


def rendered_configuration(configuration: dict, fragment: Path) -> bytes:
    baseline = yaml.safe_load(fragment.read_text())
    extra = configuration.get("omnigent", {}).get("coordinator_config", {})
    reserved = {
        "providers",
        "inference",
        "llm",
        "routing",
        "policy_modules",
        "debug_router_modules",
        "host",
        "port",
        "database_uri",
        "artifact_location",
        "artifact_store_uri",
    }
    if not isinstance(extra, dict) or reserved.intersection(extra):
        raise ValueError("Coordinator cannot receive providers or harnesses")
    values = dict(extra)
    policies = dict(values.get("policies", {}))
    policies.update(baseline["policies"])
    values["policies"] = policies
    tools = dict(values.get("tools", {}))
    builtins = tools.get("builtins", [])
    if not isinstance(builtins, list) or any(
        not isinstance(tool, dict) or not isinstance(tool.get("name"), str)
        for tool in builtins
    ):
        raise ValueError("Coordinator tools.builtins must be a list of named mappings")
    by_name = {tool["name"]: tool for tool in builtins}
    by_name.update({tool["name"]: tool for tool in baseline["tools"]["builtins"]})
    tools["builtins"] = list(by_name.values())
    values["tools"] = tools
    return yaml.safe_dump(values, sort_keys=True).encode()


def playwright_registry(gateway: str) -> bytes:
    """Expose only normal browser tools through Omnigent's enforced allowlist."""
    import ipaddress

    address = ipaddress.IPv4Address(gateway)
    if not address.is_private or address.is_loopback or address.is_link_local:
        raise ValueError("MCP requires a private bridge gateway")
    tools = [
        "browser_click",
        "browser_close",
        "browser_console_messages",
        "browser_drag",
        "browser_emulate_media",
        "browser_evaluate",
        "browser_fill_form",
        "browser_find",
        "browser_handle_dialog",
        "browser_hover",
        "browser_navigate",
        "browser_navigate_back",
        "browser_network_requests",
        "browser_press_key",
        "browser_resize",
        "browser_select_option",
        "browser_snapshot",
        "browser_tabs",
        "browser_take_screenshot",
        "browser_type",
        "browser_wait_for",
    ]
    return yaml.safe_dump(
        {
            "services": [
                {
                    "id": "playwright",
                    "title": "Shared Playwright",
                    "description": "Confined Chromium browser; continuity and isolation unqualified.",
                    "url": f"http://{address}:8931/mcp",
                    "auth": "none",
                    "allow_http": True,
                    "timeout": 60,
                    "tools": tools,
                }
            ]
        },
        sort_keys=True,
    ).encode()


def playwright_compose(inputs: coordinator.Inputs) -> bytes:
    network = "edge" if inputs.mode == "integrated" else "default"
    return yaml.safe_dump(
        {
            "services": {
                "omnigent": {
                    "environment": {
                        "OMNIGENT_MCP_REGISTRY": "/config/mcp-registry.yaml"
                    },
                    "volumes": [
                        {
                            "type": "bind",
                            "source": str(inputs.registry),
                            "target": "/config/mcp-registry.yaml",
                            "read_only": True,
                            "bind": {"create_host_path": False},
                        }
                    ],
                    "networks": [network, playwright_service.NETWORK],
                }
            },
            "networks": {
                playwright_service.NETWORK: {
                    "name": playwright_service.NETWORK,
                    "external": True,
                }
            },
        },
        sort_keys=True,
    ).encode()


def health(server_url: str) -> None:
    deadline = time.monotonic() + 90
    while True:
        try:
            with urllib.request.urlopen(server_url + "/health", timeout=5) as response:
                if response.status == 200:
                    return
        except OSError:
            if time.monotonic() >= deadline:
                raise ValueError("Coordinator did not become ready") from None
        if time.monotonic() >= deadline:
            raise ValueError("Coordinator did not become ready")
        time.sleep(2)


def provision(
    bootstrap_conf: Path,
    *,
    apply: bool = False,
    infra: Path = Path("/opt/infra"),
    fragments: Path | None = None,
    admitted_image: str | None = None,
    admitted_release: str | None = None,
) -> dict:
    fragments = fragments or Path(__file__).resolve().parent
    configuration = yaml.safe_load(bootstrap_conf.read_text())
    if (
        apply
        and admitted_image is not None
        and admitted_release is None
        and "omnigent" not in configuration.get("versions", {})
    ):
        raise ValueError("Configured release changed after preflight")
    selected = selection(configuration, infra=infra, admitted_release=admitted_release)
    capabilities = configuration.get("capabilities", {})
    mcp_enabled = (
        capabilities.get("playwright") is True and capabilities.get("omnigent") is True
    )
    selected["playwright_mcp"] = mcp_enabled
    root = infra / "omnigent"
    data = root / "data"
    config = root / "config.yaml"
    intent = root / "selection.json"
    receipt = root / "coordinator.applied.sha256"
    auth = root / "auth.compose.yaml"
    registry = root / "mcp-registry.yaml"
    mcp_fragment = root / "mcp.compose.yaml"
    owned_files = (
        *(root / f"{name}.yaml" for name in coordinator.UI_AGENTS),
        intent,
        receipt,
        config,
        auth,
        registry,
        mcp_fragment,
        root / "private-route.json",
        root / "compose.override.yaml",
        root / "compose.standalone.override.yaml",
    )
    admit(root, directory=True, mode=0o2770)
    for path in owned_files:
        admit(path, mode=0o660)
    admit(data, directory=True, mode=0o2770)
    if data.exists():
        for directory, directories, files_in_data in os.walk(data, followlinks=False):
            for name in directories + files_in_data:
                item = Path(directory) / name
                admit(
                    item,
                    directory=item.is_dir(),
                    mode=0o2770 if item.is_dir() else 0o660,
                    runtime_data=True,
                )
    old = json.loads(intent.read_text()) if intent.exists() else None
    if old and any(
        old.get(key) != selected[key]
        for key in ("integrated", "server_url", "route_app")
    ):
        raise ValueError("Mode or canonical URL change requires reviewed migration")
    if not old and data.exists() and any(data.iterdir()):
        raise ValueError("Nonempty foreign coordinator data requires review")
    if receipt.exists() and not re.fullmatch(r"[0-9a-f]{64}\n", receipt.read_text()):
        raise ValueError("Invalid coordinator receipt")
    image = selected["image"]
    if admitted_image is not None:
        if image is not None and image != admitted_image:
            raise ValueError("Configured image changed after preflight")
        image = admitted_image
    if image is None and old and old.get("version") == selected["version"]:
        image = old.get("image")
        if not isinstance(image, str) or not image:
            raise ValueError("Invalid retained coordinator image")
    evidence = release_contract.validate_release(selected["version"], image)
    selected["image"] = evidence["image"]
    native = subprocess.run(
        ["systemctl", "is-active", "omnigent.service"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if native.returncode not in (0, 3, 4):
        raise ValueError("Cannot inspect native coordinator activation")
    if native.returncode == 0:
        raise ValueError(
            "Stop and retire native coordinator before container activation"
        )
    # A stopped legacy unit and data are retained for rollback, never adopted.
    containers = command(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            "label=com.docker.compose.project=infra",
            "--filter",
            "label=com.docker.compose.service=omnigent",
            "--format",
            "{{.ID}}",
        ]
    )
    ids = containers.split()
    if len(ids) > 1:
        raise ValueError("Duplicate coordinator containers")
    existing = None
    if ids:
        existing = json.loads(command(["docker", "inspect", ids[0]]))[0]
        labels = existing.get("Config", {}).get("Labels", {})
        admitted = {(selected["version"], selected["image"])}
        if old:
            admitted.add((old.get("version"), old.get("image")))
            previous = old.get("previous", {})
            if isinstance(previous, dict):
                admitted.add((previous.get("version"), previous.get("image")))
        retained_pair = (
            labels.get("org.bootstrap.omnigent.release"),
            existing.get("Config", {}).get("Image"),
        )
        if not old or retained_pair not in admitted:
            raise ValueError("Foreign coordinator container")
        host_config = existing.get("HostConfig", {})
        if (
            host_config.get("Privileged") is not False
            or host_config.get("CapAdd")
            or host_config.get("CapDrop") != ["ALL"]
            or host_config.get("SecurityOpt") != ["no-new-privileges:true"]
            or host_config.get("NetworkMode") in {"host", "none"}
            or host_config.get("PidMode", "") != ""
            or host_config.get("IpcMode", "private") != "private"
            or host_config.get("UsernsMode", "") != ""
            or host_config.get("Devices")
            or host_config.get("VolumesFrom")
            or host_config.get("Links")
            or existing.get("Config", {}).get("User", "") not in {"", "0", "root"}
            or existing.get("Config", {}).get("Cmd") != ["python", "/app/entrypoint.py"]
            or existing.get("Config", {}).get("Entrypoint")
        ):
            raise ValueError("Unexpected retained coordinator security")
        networks = existing.get("NetworkSettings", {}).get("Networks", {})
        ports = host_config.get("PortBindings") or {}
        expected_ports = (
            {}
            if selected["integrated"]
            else {
                "8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(selected["port"])}]
            }
        )
        if ports != expected_ports:
            raise ValueError("Unexpected retained coordinator publication")
        mounts = existing.get("Mounts", [])
        actual_mounts = {
            (row.get("Source"), row.get("Destination"), row.get("RW")) for row in mounts
        }
        # An interrupted targeted recreation can retain either recorded layout.
        layouts = {old.get("playwright_mcp") is True}
        if isinstance(old.get("previous"), dict):
            layouts.add(old["previous"].get("playwright_mcp") is True)
        admitted_layout = False
        for enabled in layouts:
            retained_networks = (
                {"edge"} if selected["integrated"] else {"infra_default"}
            )
            retained_mounts = {
                (str(config), "/config/config.yaml", False),
                (str(data), "/data", True),
            }
            retained_env = dict(
                item.split("=", 1) for item in existing.get("Config", {}).get("Env", [])
            )
            extra_agents = retained_env.get("OMNIGENT_BUILTIN_AGENT_DIRS")
            if extra_agents is not None:
                if extra_agents != coordinator.UI_AGENT_PATHS:
                    raise ValueError("Unexpected retained coordinator agents")
                retained_mounts.update(
                    (str(root / f"{name}.yaml"), f"/config/{name}/config.yaml", False)
                    for name in coordinator.UI_AGENTS
                )
            if enabled:
                retained_networks.add(playwright_service.NETWORK)
                retained_mounts.add((str(registry), "/config/mcp-registry.yaml", False))
            admitted_layout |= (
                set(networks) == retained_networks and actual_mounts == retained_mounts
            )
        if not admitted_layout:
            raise ValueError("Unexpected retained coordinator networks or mounts")
    if (
        not selected["integrated"]
        and not ids
        and command(["ss", "-H", "-ltn", f"sport = :{selected['port']}"]).strip()
    ):
        raise ValueError("Standalone port is occupied")
    caddy_route = "/usr/local/bin/caddy-route"
    if not selected["integrated"] and (infra / "caddy/.route-state.json").exists():
        report = json.loads(command([caddy_route, "list", "--json"]))
        if (
            report.get("status") != "effective"
            or report.get("pending_recovery") is not False
            or report.get("pending_provision") is not False
            or any(
                row.get("app") == selected["route_app"]
                for row in report.get("routes", [])
            )
        ):
            raise ValueError("Standalone conflicts with retained route state")
    if selected["integrated"]:
        topology = command([caddy_route, "topology", "--json"])
        caddy_preflight.topology(json.loads(topology))
        route_admission(json.loads(command([caddy_route, "list", "--json"])), selected)
        command(
            [
                "/usr/bin/python3",
                str(fragments / "acme_dns.py"),
                "--hostname",
                selected["hostname"],
                "--acme-config",
                str(infra / "caddy/acmedns.json"),
            ]
        )
    server, _ = project_inputs.project(str(bootstrap_conf))
    seeds = {
        name: server["environment"][name]
        for name in project_inputs.renderer.ADMIN_ENV_NAMES
        if name in server["environment"]
    }
    if len(seeds) != len(project_inputs.renderer.ADMIN_ENV_NAMES) or any(
        not value for value in seeds.values()
    ):
        raise ValueError("Existing human admin seed inputs are required")
    content = rendered_configuration(configuration, fragments / "server-config.yaml")
    agent_contents = {}
    for name in coordinator.UI_AGENTS:
        source = fragments / f"{name}.yaml"
        if source.is_symlink() or not source.is_file():
            raise ValueError("Unsafe source agent template")
        agent_contents[name] = source.read_bytes()
        agent = yaml.safe_load(agent_contents[name])
        executor = {"harness": name.removesuffix("-ui")}
        if name == "claude-native-ui":
            executor["context_window"] = 200000
        os_env = {"type": "caller_process", "cwd": ".", "sandbox": {"type": "none"}}
        if (
            not isinstance(agent, dict)
            or set(agent)
            != {
                "spec_version",
                "name",
                "prompt",
                "executor",
                "spawn",
                "os_env",
                "terminals",
                "tools",
            }
            or agent["name"] != name
            or agent["spec_version"] != 1
            or not isinstance(agent["prompt"], str)
            or not agent["prompt"]
            or agent["executor"] != {"type": "omnigent", "config": executor}
            or agent["spawn"] is not True
            or agent["os_env"] != os_env
            or agent["terminals"]
            != {
                "bash": {
                    "command": "bash",
                    "allow_cwd_override": True,
                    "os_env": os_env,
                }
            }
            or agent["tools"]
            != {
                "builtins": [
                    {"name": "web_search", "search_provider": "duckduckgo"},
                    {"name": "web_read", "read_provider": "jina"},
                    {"name": "web_fetch"},
                ]
            }
        ):
            raise ValueError("Invalid native UI agent template")
    # Compose interpolates dollar signs even in quoted YAML. Preserve credential
    # bytes through its native interpolation without changing enrollment inputs.
    compose_seeds = {name: value.replace("$", "$$") for name, value in seeds.items()}
    auth_content = yaml.safe_dump(
        {"services": {"omnigent": {"environment": compose_seeds}}}, sort_keys=True
    ).encode()
    inputs = coordinator.Inputs(
        selected["version"],
        selected["image"],
        "integrated" if selected["integrated"] else "standalone",
        selected["port"],
        config,
        data,
        registry if mcp_enabled else None,
        coordinator.select_edge_ipv4(
            json.loads(command(["docker", "network", "inspect", "edge"]))[0],
            existing["Id"] if existing else None,
        )
        if selected["integrated"]
        else None,
    )
    files = coordinator.compose_files(inputs, fragments, infra)
    for ignored in (
        infra / "compose.yml",
        infra / "compose.override.yml",
        root / "compose.override.yml",
        root / "compose.standalone.override.yml",
    ):
        if ignored.exists() or ignored.is_symlink():
            raise ValueError("Competing unsupported Compose filename")
    if any(
        os.environ.get(key)
        for key in (
            "COMPOSE_FILE",
            "COMPOSE_PROJECT_NAME",
            "COMPOSE_PROFILES",
            "COMPOSE_ENV_FILES",
        )
    ):
        raise ValueError("Ambient Compose selection overrides are unsupported")
    for path in files:
        if path.parent == fragments:
            if path.is_symlink() or not path.is_file():
                raise ValueError("Unsafe source fragment")
        else:
            admit(path)
    if not apply:
        if mcp_enabled:
            playwright_service.prepare(True, apply=False)
        return selected
    # No runtime installation: explicit step 38 must already have published selection.
    gateway = playwright_service.prepare(True, apply=True) if mcp_enabled else None
    admit(infra, directory=True)
    infra.mkdir(mode=0o755, exist_ok=True)
    shared_directory(root)
    shared_directory(data)
    for path in owned_files:
        if path.exists():
            shared_file(path)
    for directory, directories, files_in_data in os.walk(data, followlinks=False):
        for name in directories:
            shared_directory(Path(directory) / name, runtime_data=True)
        for name in files_in_data:
            item = Path(directory) / name
            shared_file(item, runtime_data=True)
    publish(config, content)
    for name, agent_content in agent_contents.items():
        publish(root / f"{name}.yaml", agent_content)
    publish(auth, auth_content)
    registry_content = b""
    mcp_content = b""
    if mcp_enabled:
        if gateway is None:
            raise ValueError("Playwright service has no admitted gateway")
        registry_content = playwright_registry(gateway)
        mcp_content = playwright_compose(inputs)
        publish(registry, registry_content)
        publish(mcp_fragment, mcp_content)
    # Auth goes before operator overrides, which must not change approved inputs.
    index = next(index for index, path in enumerate(files) if path.parent == fragments)
    files.insert(index + 1, auth)
    if mcp_enabled:
        files.insert(index + 2, mcp_fragment)
    environment = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/root",
        **inputs.environment(),
        "OMNIGENT_ACCOUNTS_BASE_URL": selected["server_url"],
    }

    # Compose itself owns dotenv parsing for central interpolation; no new parser.
    def compose(action: str, selected_files: list[Path] = files) -> list[str]:
        argv = coordinator.compose_command(selected_files, action)
        argv[2:2] = ["--project-directory", str(infra)]
        return argv

    effective = json.loads(command(compose("config"), environment))
    coordinator.validate_effective(effective, inputs)
    if selected["integrated"]:
        central_files = files[:index]
        central = json.loads(command(compose("config", central_files), environment))
        if effective["services"].get("caddy") != central["services"].get("caddy"):
            raise ValueError("Coordinator overrides changed central Caddy")
    approved_env = effective["services"]["omnigent"]["environment"]
    # Compose config re-escapes dollars when serializing its resolved model,
    # including JSON. Compare that representation, not raw enrollment values.
    if approved_env.get("OMNIGENT_ACCOUNTS_BASE_URL") != selected["server_url"] or any(
        approved_env.get(key) != value for key, value in compose_seeds.items()
    ):
        raise ValueError(
            "Operator override changed approved coordinator authentication"
        )
    digest = hashlib.sha256(
        content
        + b"".join(agent_contents.values())
        + auth_content
        + registry_content
        + mcp_content
        + json.dumps(effective["services"]["omnigent"], sort_keys=True).encode()
    ).hexdigest()
    if selected["integrated"]:
        policy = root / "private-route.json"
        publish(
            policy, json.dumps(route_policy(selected), sort_keys=True).encode() + b"\n"
        )
        command([caddy_route, "validate-private", selected["route_app"], str(policy)])
        command([caddy_route, "register-private", selected["route_app"], str(policy)])
        route_admission(
            json.loads(command([caddy_route, "list", "--json"])),
            selected,
            required=True,
        )
    pending_selection = dict(selected)
    if existing:
        pending_selection["previous"] = {
            "version": existing["Config"]["Labels"]["org.bootstrap.omnigent.release"],
            "image": existing["Config"]["Image"],
            "playwright_mcp": playwright_service.NETWORK
            in existing["NetworkSettings"]["Networks"],
        }
    publish(intent, json.dumps(pending_selection, sort_keys=True).encode() + b"\n")
    applied = receipt.read_text().strip() if receipt.exists() else ""
    argv = compose("up")
    if existing and applied != digest:
        argv.insert(argv.index("omnigent"), "--force-recreate")
    command(argv, environment)
    health(selected["server_url"])
    publish(receipt, digest.encode() + b"\n")
    publish(intent, json.dumps(selected, sort_keys=True).encode() + b"\n")
    return selected


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "apply"))
    parser.add_argument("--bootstrap-conf", type=Path, required=True)
    parser.add_argument("--admitted-image")
    parser.add_argument("--admitted-release")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.exit(
            1, "ERROR: Coordinator provisioning requires an operator root phase.\n"
        )
    try:
        selected = provision(
            args.bootstrap_conf,
            apply=args.action == "apply",
            admitted_image=args.admitted_image,
            admitted_release=args.admitted_release,
        )
    except Exception as error:  # noqa: BLE001 -- screen all CLI failures.
        # Report code locations only, never exception text, locals or command output.
        locations = []
        frame = error.__traceback__
        while frame is not None:
            filename = Path(frame.tb_frame.f_code.co_filename)
            if filename.parent == Path(__file__).resolve().parent:
                locations.append(f"{filename.name}:{frame.tb_lineno}")
            frame = frame.tb_next
        reason = safe_reason(error)
        if type(error) is OperationError:
            reason = f"operation={error.operation}; {error.reason}"
        parser.exit(
            1,
            "ERROR: Coordinator admission or activation failed "
            f"({type(error).__name__}; {' -> '.join(locations)}). "
            f"{reason}. Exception details suppressed to protect secrets.\n",
        )
    print(json.dumps(selected, sort_keys=True))


if __name__ == "__main__":
    main()
