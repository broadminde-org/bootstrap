"""Offline contracts: no Docker, registry or privileged operations."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

STEP = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("coordinator", STEP / "coordinator.py")
c = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = c
SPEC.loader.exec_module(c)


def inputs(mode="integrated", **changes):
    values = {
        "release": "0.27.0",
        "image": "ghcr.io/omnigent-ai/omnigent-server@sha256:" + "a" * 64,
        "mode": mode,
        "port": 6767,
        "config": Path("/opt/infra/omnigent/config.yaml"),
        "data": Path("/opt/infra/omnigent/data"),
        "edge_ipv4": "172.29.0.3" if mode == "integrated" else None,
    }
    return c.Inputs(**(values | changes))


def effective(value):
    filename = (
        "coordinator.compose.yaml"
        if value.mode == "integrated"
        else "coordinator-standalone.compose.yaml"
    )
    text = (STEP / filename).read_text()
    env = value.environment() | {
        "OMNIGENT_ACCOUNTS_BASE_URL": "https://coordinator.example.test"
    }
    import re

    text = re.sub(r"\$\{([A-Z0-9_]+):\?[^}]+\}", lambda match: env[match[1]], text)
    result = yaml.safe_load(text)
    service = result["services"]["omnigent"]
    # Compose v5 emits null image command/entrypoint when neither is overridden.
    service["command"] = None
    service["entrypoint"] = None
    if isinstance(service["networks"], list):
        service["networks"] = {name: None for name in service["networks"]}
    if value.mode == "integrated":
        result["networks"]["edge"]["ipam"] = {}
        result["services"]["caddy"] = {"networks": {"edge": {}}}
    else:
        result["networks"]["default"]["ipam"] = {}
        service["ports"][0]["published"] = str(value.port)
        service["ports"][0]["mode"] = "ingress"
    return result


class CoordinatorTests(unittest.TestCase):
    def test_native_templates_parse_with_upstream_agent_schema(self):
        from omnigent.spec import load

        for name in c.UI_AGENTS:
            path = STEP / f"{name}.yaml"
            import tempfile

            with tempfile.TemporaryDirectory() as scratch:
                bundle = Path(scratch)
                (bundle / "config.yaml").write_bytes(path.read_bytes())
                spec = load(bundle, expand_env=False)
            self.assertIsNotNone(spec)
            raw = yaml.safe_load(path.read_text())
            self.assertEqual(raw["name"], name)
            self.assertEqual(
                raw["executor"]["config"]["harness"], name.removesuffix("-ui")
            )
            self.assertEqual(
                raw["tools"]["builtins"],
                [
                    {"name": "web_search", "search_provider": "duckduckgo"},
                    {"name": "web_read", "read_provider": "jina"},
                    {"name": "web_fetch"},
                ],
            )

    def test_agent_mounts_and_environment_are_mandatory_in_both_modes(self):
        for mode in ("integrated", "standalone"):
            value = inputs(mode)
            c.validate_effective(effective(value), value)
            document = effective(value)
            document["services"]["omnigent"]["environment"][
                "OMNIGENT_BUILTIN_AGENT_DIRS"
            ] = "/config/foreign.yaml"
            with self.assertRaises(ValueError):
                c.validate_effective(document, value)
            for name in c.UI_AGENTS:
                document = effective(value)
                mount = next(
                    row
                    for row in document["services"]["omnigent"]["volumes"]
                    if row["target"] == f"/config/{name}/config.yaml"
                )
                mount["read_only"] = False
                with self.assertRaises(ValueError):
                    c.validate_effective(document, value)

    def test_edge_selection_excludes_caddy_and_retains_safe_identity(self):
        network = {
            "IPAM": {"Config": [{"Subnet": "172.29.0.0/16", "Gateway": "172.29.0.1"}]},
            "Containers": {"own": {"IPv4Address": "172.29.0.2/16"}},
        }
        self.assertEqual(c.select_edge_ipv4(network, "own"), "172.29.0.3")
        network["Containers"]["own"]["IPv4Address"] = "172.29.0.7/16"
        self.assertEqual(c.select_edge_ipv4(network, "own"), "172.29.0.7")
        network["Containers"]["peer"] = {"IPv4Address": "172.29.0.3/16"}
        self.assertEqual(c.select_edge_ipv4(network, None), "172.29.0.4")

    def test_edge_override_cannot_reintroduce_dynamic_or_caddy_address(self):
        value = inputs()
        for assignment in (None, {}, {"ipv4_address": "172.29.0.2"}):
            document = effective(value)
            document["services"]["omnigent"]["networks"]["edge"] = assignment
            with self.assertRaises(ValueError):
                c.validate_effective(document, value)

    def test_edge_selection_respects_auxiliary_reservations_and_exhaustion(self):
        network = {
            "IPAM": {
                "Config": [
                    {
                        "Subnet": "172.29.0.0/29",
                        "Gateway": "172.29.0.1",
                        "AuxiliaryAddresses": {"reserved": "172.29.0.3"},
                    }
                ]
            },
            "Containers": {},
        }
        self.assertEqual(c.select_edge_ipv4(network, None), "172.29.0.4")
        network["Containers"] = {
            str(index): {"IPv4Address": f"172.29.0.{index}/29"} for index in (4, 5, 6)
        }
        with self.assertRaises(ValueError):
            c.select_edge_ipv4(network, None)

    def test_registry_network_mount_and_environment_contract(self):
        from copy import deepcopy

        for mode in ("integrated", "standalone"):
            value = inputs(mode, registry=Path("/opt/infra/omnigent/mcp-registry.yaml"))
            document = effective(value)
            service = document["services"]["omnigent"]
            service["environment"]["OMNIGENT_MCP_REGISTRY"] = (
                "/config/mcp-registry.yaml"
            )
            service["networks"]["bootstrap_playwright"] = None
            service["volumes"].append(
                {
                    "type": "bind",
                    "source": str(value.registry),
                    "target": "/config/mcp-registry.yaml",
                    "read_only": True,
                    "bind": {"create_host_path": False},
                }
            )
            document["networks"]["bootstrap_playwright"] = {
                "name": "bootstrap_playwright",
                "external": True,
            }
            c.validate_effective(document, value)
            with self.assertRaises(ValueError):
                c.validate_effective(document, inputs(mode))
            for attack in (
                "writable",
                "foreign-network",
                "registry-path",
                "missing-network",
            ):
                changed = deepcopy(document)
                target = changed["services"]["omnigent"]
                if attack == "writable":
                    target["volumes"][-1]["read_only"] = False
                elif attack == "foreign-network":
                    changed["networks"]["bootstrap_playwright"]["name"] = "edge"
                elif attack == "registry-path":
                    target["environment"]["OMNIGENT_MCP_REGISTRY"] = (
                        "/data/foreign.yaml"
                    )
                else:
                    del target["networks"]["bootstrap_playwright"]
                with (
                    self.subTest(mode=mode, attack=attack),
                    self.assertRaises(ValueError),
                ):
                    c.validate_effective(changed, value)

    def test_fragments_and_targeted_commands(self):
        for mode in ("integrated", "standalone"):
            with self.subTest(mode=mode):
                value = inputs(mode)
                c.validate_effective(effective(value), value)
                command = c.compose_command([STEP / "coordinator.compose.yaml"], "up")
                self.assertEqual(command[-4:], ["up", "-d", "--no-deps", "omnigent"])
                self.assertNotIn("--remove-orphans", command)
                self.assertIn("infra", command)

    def test_invalid_inputs(self):
        for change in (
            {"release": "latest"},
            {"release": "0.27"},
            {"image": "ghcr.io/omnigent-ai/omnigent-server:0.27.0"},
            {"mode": "auto"},
            {"port": True},
            {"port": 0},
            {"config": Path("relative")},
            {"config": Path("/opt/infra/omnigent/data/config.yaml")},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                inputs(**change)

    def test_file_order_and_standalone_independence(self):
        scratch = Path.home() / ".tmpdir"
        self.assertTrue(scratch.is_dir())
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            infra = Path(directory)
            (infra / "omnigent").mkdir()
            base = infra / "compose.yaml"
            operator = infra / "compose.override.yaml"
            integrated = infra / "omnigent/compose.override.yaml"
            standalone = infra / "omnigent/compose.standalone.override.yaml"
            for path in (operator, integrated, standalone):
                path.touch()
            self.assertEqual(
                c.compose_files(inputs("standalone"), STEP, infra),
                [STEP / "coordinator-standalone.compose.yaml", standalone],
            )
            with self.assertRaises(ValueError):
                c.compose_files(inputs(), STEP, infra)
            base.touch()
            self.assertEqual(
                c.compose_files(inputs(), STEP, infra),
                [base, operator, STEP / "coordinator.compose.yaml", integrated],
            )

    def test_override_attacks_are_screened(self):
        attacks = {
            "image": "foreign:latest",
            "privileged": True,
            "network_mode": "host",
            "depends_on": {"postgres": {}},
            "build": ".",
            "devices": ["/dev/kvm"],
            "pid": "host",
            "entrypoint": ["sh"],
            "command": [],
            "volumes_from": ["caddy"],
            "networks": {"edge": {}, "default": {}},
            "ports": [{"target": 8000, "published": "8000"}],
            "cap_add": ["SYS_ADMIN"],
            "security_opt": ["seccomp:unconfined"],
        }
        for key, attack in attacks.items():
            document = effective(inputs())
            document["services"]["omnigent"][key] = attack
            with self.subTest(key=key), self.assertRaises(ValueError):
                c.validate_effective(document, inputs())
        for index, key, attack in (
            (0, "read_only", False),
            (1, "source", "/var/run/docker.sock"),
            (1, "bind", {"create_host_path": True}),
        ):
            document = effective(inputs())
            document["services"]["omnigent"]["volumes"][index][key] = attack
            with self.subTest(key=key), self.assertRaises(ValueError):
                c.validate_effective(document, inputs())

    def test_environment_and_standalone_ports(self):
        value = inputs("standalone")
        for host in ("0.0.0.0", "::", "127.0.0.2"):
            document = effective(value)
            document["services"]["omnigent"]["ports"][0]["host_ip"] = host
            with self.assertRaises(ValueError):
                c.validate_effective(document, value)
        for key in ("PORT", "DATABASE_URL", "OMNIGENT_CONFIG", "AZURE_API_KEY"):
            document = effective(value)
            document["services"]["omnigent"]["environment"][key] = "secret-marker"
            with self.assertRaises(ValueError) as failure:
                c.validate_effective(document, value)
            self.assertNotIn("secret-marker", str(failure.exception))

    def test_provenance_pair_and_unsupported_operations(self):
        value = inputs()
        c.validate_image_evidence(value, image=value.image, release=value.release)
        with self.assertRaises(ValueError):
            c.validate_image_evidence(value, image=value.image, release="0.28.0")
        with self.assertRaises(ValueError):
            c.compose_command([STEP / "coordinator.compose.yaml"], "down")


if __name__ == "__main__":
    unittest.main()
