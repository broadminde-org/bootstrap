"""Offline coordinator Compose contract; this module never executes Docker.

The privileged caller owns input projection, image provenance, file admission,
config parsing, activation and readiness. Commands returned here are argv lists,
not shell strings. Never log Compose config output: it can contain credentials.
Source contract: omnigent-ai/omnigent v0.27.0 deploy/docker/entrypoint.py.
"""

import ipaddress
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

UI_AGENTS = ("claude-native-ui", "codex-native-ui", "pi-native-ui")
UI_AGENT_PATHS = ":".join(f"/config/{name}" for name in UI_AGENTS)


@dataclass(frozen=True)
class Inputs:
    release: str
    image: str
    mode: str
    port: int
    config: Path
    data: Path
    registry: Path | None = None
    edge_ipv4: str | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", self.release):
            raise ValueError("An exact release is required")
        if not re.fullmatch(
            r"ghcr\.io/omnigent-ai/omnigent-server@sha256:[0-9a-f]{64}",
            self.image,
        ):
            raise ValueError("An official digest-pinned image is required")
        if self.mode not in {"integrated", "standalone"}:
            raise ValueError("Invalid coordinator mode")
        if self.edge_ipv4 is not None:
            ipaddress.IPv4Address(self.edge_ipv4)
            if self.mode != "integrated":
                raise ValueError("Standalone coordinator cannot use an edge address")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("Invalid host port")
        for path in (self.config, self.data):
            if not isinstance(path, Path) or not path.is_absolute():
                raise ValueError("Absolute config and data paths are required")
            if ".." in path.parts or str(path) == "/":
                raise ValueError("Unsafe config or data path")
        if self.config == self.data or self.data in self.config.parents:
            raise ValueError("Config must be separate from writable data")
        if self.registry is not None and (
            not self.registry.is_absolute()
            or self.registry != self.config.parent / "mcp-registry.yaml"
        ):
            raise ValueError("Unexpected MCP registry path")

    def environment(self) -> dict[str, str]:
        """Return nonsecret interpolation inputs; caller preserves Caddy inputs."""
        return {
            "OMNIGENT_RELEASE": self.release,
            "OMNIGENT_IMAGE": self.image,
            "OMNIGENT_PORT": str(self.port),
            "OMNIGENT_CONFIG_FILE": str(self.config),
            "OMNIGENT_DATA_DIR": str(self.data),
            "OMNIGENT_AGENT_DIR": str(self.config.parent),
            **({"OMNIGENT_EDGE_IPV4": self.edge_ipv4} if self.edge_ipv4 else {}),
        }


def select_edge_ipv4(network: dict[str, Any], container_id: str | None) -> str:
    """Pin an available address, excluding Caddy's subnet-plus-two identity."""
    configs = network["IPAM"]["Config"]
    ipv4 = [entry for entry in configs if ":" not in entry["Subnet"]]
    if len(ipv4) != 1:
        raise ValueError("Expected one edge IPv4 subnet")
    subnet = ipaddress.IPv4Network(ipv4[0]["Subnet"])
    if subnet.num_addresses < 8:
        raise ValueError("Edge subnet is too small")
    reserved = {subnet.network_address, subnet.broadcast_address, subnet[2]}
    if ipv4[0].get("Gateway"):
        reserved.add(ipaddress.IPv4Address(ipv4[0]["Gateway"]))
    for value in ipv4[0].get("AuxiliaryAddresses", {}).values():
        reserved.add(ipaddress.IPv4Address(value))
    retained = None
    for identity, endpoint in network.get("Containers", {}).items():
        if not endpoint.get("IPv4Address"):
            continue
        address = ipaddress.IPv4Interface(endpoint["IPv4Address"]).ip
        if address not in subnet:
            raise ValueError("Edge endpoint is outside its subnet")
        if identity == container_id:
            retained = address
        else:
            reserved.add(address)
    if retained is not None and retained not in reserved:
        return str(retained)
    for address in subnet.hosts():
        if address > subnet[2] and address not in reserved:
            return str(address)
    raise ValueError("No available non-Caddy edge IPv4 address")


def compose_files(
    inputs: Inputs, fragment_dir: Path, infra: Path = Path("/opt/infra")
) -> list[Path]:
    """Select one ordered list for every caller, preserving optional overrides.

    Integrated: base, existing operator override, fragment, coordinator override.
    Standalone: standalone fragment, standalone coordinator override. No Caddy
    interpolation is required in standalone. Caller must admit file ownership
    and symlink state before executing the resulting command.
    """
    if inputs.mode == "integrated":
        base = infra / "compose.yaml"
        if not base.is_file():
            raise ValueError("Integrated Compose base is missing")
        files = [base]
        override = infra / "compose.override.yaml"
        if override.exists():
            files.append(override)
        fragment = fragment_dir / "coordinator.compose.yaml"
        override = infra / "omnigent/compose.override.yaml"
    else:
        files = []
        fragment = fragment_dir / "coordinator-standalone.compose.yaml"
        override = infra / "omnigent/compose.standalone.override.yaml"
    if not fragment.is_file():
        raise ValueError("Coordinator fragment is missing")
    files.append(fragment)
    if override.exists():
        files.append(override)
    if any(not path.is_file() for path in files):
        raise ValueError("Compose selection contains a non-file")
    return files


def compose_command(files: list[Path], action: str) -> list[str]:
    """Return only approved inspection/targeted launch operations."""
    if not files or any(not path.is_absolute() for path in files):
        raise ValueError("Absolute Compose files are required")
    operations = {
        "config": ["config", "--format", "json"],
        "up": ["up", "-d", "--no-deps", "omnigent"],
        "ps": ["ps", "--format", "json", "omnigent"],
    }
    if action not in operations:
        raise ValueError("Unsupported Compose operation")
    command = ["docker", "compose", "--project-name", "infra"]
    for path in files:
        command.extend(["-f", str(path)])
    return command + operations[action]


def validate_image_evidence(inputs: Inputs, *, image: str, release: str) -> None:
    """Check a caller-verified provenance pair, not untrusted image labels.

    Caller must verify manifest digest, architecture and matching release source
    independently before invoking this check. No registry lookup is performed.
    """
    if image != inputs.image or release != inputs.release:
        raise ValueError("Verified image/release does not match launch inputs")


def validate_effective(document: dict[str, Any], inputs: Inputs) -> None:
    """Refuse unsafe effective Compose JSON without echoing values or secrets."""

    def require(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError(message)

    require(document.get("name") == "infra", "Unexpected project")
    services = document.get("services", {})
    require(isinstance(services, dict), "Invalid services")
    service = services.get("omnigent")
    require(isinstance(service, dict), "Missing coordinator service")
    allowed = {
        "image",
        "restart",
        "environment",
        "volumes",
        "networks",
        "ports",
        "labels",
        "security_opt",
        "cap_drop",
        "read_only",
        "command",
        "entrypoint",
    }
    require(not set(service) - allowed, "Unsupported coordinator service options")
    require(
        service.get("command") is None and service.get("entrypoint") is None,
        "Coordinator image command must not be overridden",
    )
    require(service.get("image") == inputs.image, "Unexpected coordinator image")
    require(service.get("restart") == "unless-stopped", "Unexpected restart policy")
    require(service.get("cap_drop") == ["ALL"], "Capabilities must be dropped")
    require(
        service.get("security_opt") == ["no-new-privileges:true"],
        "No-new-privileges is required",
    )
    require(
        service.get("labels", {}).get("org.bootstrap.omnigent.release")
        == inputs.release,
        "Unexpected release label",
    )
    env = service.get("environment", {})
    expected = {
        "OMNIGENT_CONFIG": "/config/config.yaml",
        "OMNIGENT_BUILTIN_AGENT_DIRS": UI_AGENT_PATHS,
        "OMNIGENT_DATA_DIR": "/data",
        "OMNIGENT_ADMIN_CREDENTIALS_PATH": "/data/admin-credentials",
        "DATABASE_URL": "sqlite:////data/artifacts/chat.db",
        "ARTIFACT_DIR": "/data/artifacts",
        "HOST": "0.0.0.0",
        "PORT": "8000",
        "OMNIGENT_AUTH_ENABLED": "1",
        "OMNIGENT_AUTH_PROVIDER": "accounts",
        "OMNIGENT_ACCOUNTS_AUTO_OPEN": "0",
    }
    if inputs.registry is not None:
        expected["OMNIGENT_MCP_REGISTRY"] = "/config/mcp-registry.yaml"
    auth = {
        "OMNIGENT_ACCOUNTS_BASE_URL",
        "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME",
        "OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD",
    }
    require(
        isinstance(env, dict) and not set(env) - set(expected) - auth,
        "Unexpected coordinator environment",
    )
    require(
        all(env.get(key) == value for key, value in expected.items()),
        "Unexpected coordinator runtime settings",
    )
    require(bool(env.get("OMNIGENT_ACCOUNTS_BASE_URL")), "Missing accounts URL")
    volumes = service.get("volumes", [])
    require(
        isinstance(volumes, list) and len(volumes) == (6 if inputs.registry else 5),
        "Unexpected coordinator mounts",
    )
    mounts = {
        mount.get("target"): mount for mount in volumes if isinstance(mount, dict)
    }
    expected_mounts = [
        ("/config/config.yaml", inputs.config, True),
        ("/data", inputs.data, False),
    ]
    expected_mounts.extend(
        (f"/config/{name}/config.yaml", inputs.config.parent / f"{name}.yaml", True)
        for name in UI_AGENTS
    )
    if inputs.registry is not None:
        expected_mounts.append(("/config/mcp-registry.yaml", inputs.registry, True))
    for target, source, readonly in expected_mounts:
        mount = mounts.get(target, {})
        require(
            mount.get("type") == "bind"
            and mount.get("source") == str(source)
            and mount.get("read_only", False) is readonly
            and not set(mount) - {"type", "source", "target", "read_only", "bind"}
            and mount.get("bind", {}) == {"create_host_path": False},
            "Unexpected coordinator mount",
        )
    networks = service.get("networks", {})
    network = "edge" if inputs.mode == "integrated" else "default"
    expected_networks = {network}
    if inputs.registry is not None:
        expected_networks.add("bootstrap_playwright")
        require(
            document.get("networks", {}).get("bootstrap_playwright")
            in (
                {"name": "bootstrap_playwright", "external": True},
                {"name": "bootstrap_playwright", "external": True, "ipam": {}},
            ),
            "Expected dedicated external Playwright network",
        )
    require(
        isinstance(networks, dict)
        and set(networks) == expected_networks
        and all(
            value == {"ipv4_address": inputs.edge_ipv4}
            if name == "edge" and inputs.edge_ipv4
            else value in (None, {})
            for name, value in networks.items()
        ),
        "Unexpected coordinator networks",
    )
    definition = document.get("networks", {}).get(network, {})
    if inputs.mode == "integrated":
        require(
            definition
            in (
                {"name": "edge", "external": True},
                {"name": "edge", "external": True, "ipam": {}},
            ),
            "Expected external edge network",
        )
        require(
            services.get("caddy", {}).get("networks", {}).keys() == {"edge"},
            "Caddy must remain edge-only",
        )
        require(not service.get("ports"), "Integrated ports must not be published")
    else:
        require(set(services) == {"omnigent"}, "Standalone has unrelated services")
        require(
            definition
            in ({"name": "infra_default"}, {"name": "infra_default", "ipam": {}}),
            "Expected private project network",
        )
        ports = service.get("ports", [])
        require(
            len(ports) == 1
            and ports[0]
            == {
                "mode": "ingress",
                "host_ip": "127.0.0.1",
                "target": 8000,
                "published": str(inputs.port),
                "protocol": "tcp",
            },
            "Standalone publication must be exact loopback TCP",
        )
