"""Offline coordinator intent/admission and activation ordering regressions."""

import importlib.util
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

STEP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(STEP))
SPEC = importlib.util.spec_from_file_location(
    "coordinator_inputs", STEP / "coordinator_inputs.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class CoordinatorInputsTests(unittest.TestCase):
    def test_missing_pin_resolves_once_and_apply_carries_release(self):
        config = json.loads(json.dumps(self.configuration))
        config.pop("versions")
        with patch.object(
            MODULE.release_contract,
            "http_read",
            return_value=b'{"tag_name":"v0.27.0","draft":false,"prerelease":false}',
        ) as fetch:
            selected = MODULE.selection(config, infra=self.scratch)
            self.assertEqual(selected["version"], "0.27.0")
            fetch.assert_called_once()
        with patch.object(
            MODULE.release_contract,
            "http_read",
            side_effect=AssertionError("rediscovery"),
        ):
            self.assertEqual(
                MODULE.selection(config, infra=self.scratch, admitted_release="0.27.0"),
                selected,
            )
        config["versions"] = {"omnigent": "0.26.0"}
        with self.assertRaisesRegex(ValueError, "changed after preflight"):
            MODULE.selection(config, infra=self.scratch, admitted_release="0.27.0")

    def test_operation_failure_has_safe_selector_and_no_captured_secrets(self):
        error = subprocess.CalledProcessError(
            42, ["SECRET"], output="SECRET", stderr="SECRET"
        )
        with (
            patch.object(MODULE.subprocess, "run", side_effect=error),
            self.assertRaises(MODULE.OperationError) as caught,
        ):
            MODULE.command(["docker", "compose", "SECRET"])
        self.assertEqual(caught.exception.operation, "compose")
        self.assertIn("exit=42", caught.exception.reason)
        self.assertNotIn("SECRET", caught.exception.reason)
        self.assertIn("DATA_INVALID", MODULE.safe_reason(ValueError("SECRET")))
        self.assertIn(
            "INPUT_INVALID", MODULE.safe_reason(ValueError("Invalid Caddy mode"))
        )

    def test_cli_failure_reports_location_without_secret_details(self):
        for error in (
            ValueError("synthetic-secret"),
            subprocess.CalledProcessError(
                1,
                ["docker", "synthetic-secret"],
                output="synthetic-secret",
                stderr="synthetic-secret",
            ),
        ):
            with (
                self.subTest(error=type(error).__name__),
                patch.object(MODULE.os, "geteuid", return_value=0),
                patch.object(MODULE, "provision", side_effect=error),
                patch.object(
                    sys,
                    "argv",
                    [
                        "coordinator_inputs.py",
                        "preflight",
                        "--bootstrap-conf",
                        "/unused/config.yml",
                    ],
                ),
                patch.object(sys, "stderr", new_callable=io.StringIO) as stderr,
                self.assertRaises(SystemExit) as stopped,
            ):
                MODULE.main()
            self.assertEqual(stopped.exception.code, 1)
            self.assertIn(type(error).__name__, stderr.getvalue())
            self.assertIn("coordinator_inputs.py:", stderr.getvalue())
            self.assertNotIn("synthetic-secret", stderr.getvalue())

    def setUp(self):
        self.assertNotEqual(os.geteuid(), 0)
        groups = patch.object(
            MODULE.grp, "getgrnam", return_value=SimpleNamespace(gr_gid=os.getgid())
        )
        groups.start()
        self.addCleanup(groups.stop)
        self.scratch = Path(
            tempfile.mkdtemp(prefix="coordinator-inputs-", dir=Path.home() / ".tmpdir")
        )
        self.configuration = {
            "capabilities": {"docker": True},
            "versions": {"omnigent": "0.27.0"},
            "omnigent": {
                "image": "ghcr.io/omnigent-ai/omnigent-server@sha256:" + "a" * 64,
                "caddy": {"mode": "disabled"},
            },
        }
        self.conf = self.scratch / "bootstrap.conf.yml"
        self.conf.write_text(yaml.safe_dump(self.configuration))

    def test_modes_and_invalid_present_inputs_refuse_without_discovery(self):
        with patch.object(MODULE, "command", side_effect=AssertionError("host call")):
            result = MODULE.selection(self.configuration, infra=self.scratch)
            self.assertEqual(result["server_url"], "http://127.0.0.1:6767")
            quoted = json.loads(json.dumps(self.configuration))
            quoted["omnigent"]["port"] = "6767"
            self.assertEqual(MODULE.selection(quoted, infra=self.scratch), result)
            for key, value in (
                ("port", True),
                ("host", "0.0.0.0"),
                ("caddy", {"mode": "invalid"}),
                ("caddy", {"mode": "required"}),
                ("caddy", {"mode": "disabled", "hostname": "omni.example.invalid"}),
            ):
                with self.subTest(key=key, value=value):
                    config = json.loads(json.dumps(self.configuration))
                    config["omnigent"][key] = value
                    with self.assertRaises((ValueError, TypeError)):
                        MODULE.selection(config, infra=self.scratch)

    def test_present_caddy_requires_hostname_unless_explicitly_disabled(self):
        config = json.loads(json.dumps(self.configuration))
        config["capabilities"]["caddy"] = True
        for mode in ("auto", "required"):
            config["omnigent"]["caddy"] = {"mode": mode}
            with (
                self.subTest(mode=mode),
                patch.object(MODULE, "command", return_value="present\n"),
                self.assertRaisesRegex(ValueError, "explicit hostname"),
            ):
                MODULE.selection(config, infra=self.scratch)
        config["omnigent"]["caddy"] = {"mode": "disabled"}
        with patch.object(MODULE, "command", side_effect=AssertionError("host call")):
            self.assertFalse(MODULE.selection(config, infra=self.scratch)["integrated"])
        config["omnigent"]["caddy"] = {"mode": "auto"}
        with patch.object(MODULE, "command", return_value="absent\n"):
            self.assertFalse(MODULE.selection(config, infra=self.scratch)["integrated"])

    def test_route_admission_preserves_immutable_upstream_and_tombstone_refusal(self):
        selected = {"hostname": "omni.example.invalid", "route_app": "omnigent"}
        row = {"app": "omnigent", "intent": "private", **MODULE.route_policy(selected)}
        report = {
            "status": "effective",
            "pending_recovery": False,
            "pending_provision": False,
            "routes": [row],
        }
        MODULE.route_admission(report, selected, required=True)
        MODULE.route_admission(
            {**report, "routes": [{**row, "reserved_host_ports": [6767]}]},
            selected,
            required=True,
        )
        for change in (
            {"intent": "deny"},
            {"upstream": {"transport": "host_tcp", "host": "172.17.0.1", "port": 6767}},
            {"hostname": "other.example.invalid"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                MODULE.route_admission(
                    {**report, "routes": [{**row, **change}]}, selected
                )
        for change in (
            {"pending_recovery": True},
            {"pending_provision": True},
            {"routes": [row, row]},
            {"routes": []},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                MODULE.route_admission({**report, **change}, selected, required=True)

    def test_baseline_cannot_be_overridden_and_providers_never_project(self):
        config = {
            "omnigent": {
                "coordinator_config": {
                    "policies": {
                        "unrelated": {"function": "retained"},
                        "admin__bootstrap_sandbox": "unsafe",
                    }
                }
            }
        }
        rendered = yaml.safe_load(
            MODULE.rendered_configuration(config, STEP / "server-config.yaml")
        )
        baseline = yaml.safe_load((STEP / "server-config.yaml").read_text())
        self.assertEqual(
            rendered["policies"]["admin__bootstrap_sandbox"],
            baseline["policies"]["admin__bootstrap_sandbox"],
        )
        self.assertIn("unrelated", rendered["policies"])
        for key in (
            "providers",
            "inference",
            "host",
            "port",
            "database_uri",
            "artifact_location",
            "artifact_store_uri",
            "llm",
            "routing",
            "policy_modules",
            "debug_router_modules",
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                MODULE.rendered_configuration(
                    {"omnigent": {"coordinator_config": {key: {}}}},
                    STEP / "server-config.yaml",
                )

    def test_web_builtins_merge_and_unchanged_rerun(self):
        extra = {
            "tools": {
                "custom": ["retained"],
                "builtins": [
                    {"name": "other"},
                    {"name": "web_search", "search_provider": "old"},
                    {"name": "web_search", "search_provider": "duplicate"},
                ],
            }
        }
        config = {"omnigent": {"coordinator_config": extra}}
        content = MODULE.rendered_configuration(config, STEP / "server-config.yaml")
        rendered = yaml.safe_load(content)
        self.assertEqual(
            rendered["tools"],
            {
                "custom": ["retained"],
                "builtins": [
                    {"name": "other"},
                    {"name": "web_search", "search_provider": "duckduckgo"},
                    {"name": "web_read", "read_provider": "jina"},
                    {"name": "web_fetch"},
                ],
            },
        )
        self.assertEqual(
            MODULE.rendered_configuration(
                {"omnigent": {"coordinator_config": rendered}},
                STEP / "server-config.yaml",
            ),
            content,
        )
        for builtins in ({}, ["web_search"], [{"name": None}]):
            with self.subTest(builtins=builtins), self.assertRaises(ValueError):
                MODULE.rendered_configuration(
                    {
                        "omnigent": {
                            "coordinator_config": {
                                "tools": {
                                    "builtins": builtins,
                                }
                            }
                        }
                    },
                    STEP / "server-config.yaml",
                )

    def test_playwright_registry_catalog_and_transport_contract(self):
        catalog = yaml.safe_load(MODULE.playwright_registry("172.30.0.1"))
        service = catalog["services"][0]
        self.assertEqual(service["id"], "playwright")
        self.assertEqual(service["url"], "http://172.30.0.1:8931/mcp")
        self.assertEqual(service["auth"], "none")
        self.assertTrue(service["allow_http"])
        self.assertNotIn("browser_run_code_unsafe", service["tools"])
        self.assertNotIn("browser_file_upload", service["tools"])
        self.assertIn("browser_snapshot", service["tools"])
        for gateway in ("127.0.0.1", "169.254.1.1", "8.8.8.8", "invalid"):
            with self.subTest(gateway=gateway), self.assertRaises(ValueError):
                MODULE.playwright_registry(gateway)

    def test_playwright_catalog_validates_with_installed_registry_schema(self):
        try:
            from omnigent.server.mcp_registry import McpRegistryConfig
        except ImportError:
            self.skipTest("Existing Omnigent interpreter required for native schema")
        catalog = McpRegistryConfig.model_validate(
            yaml.safe_load(MODULE.playwright_registry("172.30.0.1"))
        )
        service = catalog.services[0]
        self.assertTrue(service.permits("synthetic-user"))
        self.assertIn("browser_snapshot", service.allowed_tool_names())
        self.assertNotIn("browser_run_code_unsafe", service.allowed_tool_names())

    def test_standalone_provision_health_receipt_and_interrupted_intent(self):
        self.exercise_standalone_provision(False)

    def test_playwright_provision_publication_rerun_and_interruption(self):
        self.exercise_standalone_provision(True)

    def exercise_standalone_provision(self, mcp_enabled):
        if mcp_enabled:
            self.configuration["capabilities"].update(playwright=True, omnigent=True)
            self.conf.write_text(yaml.safe_dump(self.configuration))
        self.scratch.chmod(0o2700)
        calls = []
        inspected = None
        fail_up = False
        inputs = MODULE.coordinator.Inputs(
            "0.27.0",
            self.configuration["omnigent"]["image"],
            "standalone",
            6767,
            self.scratch / "omnigent/config.yaml",
            self.scratch / "omnigent/data",
        )
        interpolation = inputs.environment() | {
            "OMNIGENT_ACCOUNTS_BASE_URL": "http://127.0.0.1:6767"
        }
        text = (STEP / "coordinator-standalone.compose.yaml").read_text()
        text = re.sub(
            r"\$\{([A-Z_]+):\?[^}]+\}", lambda match: interpolation[match[1]], text
        )
        effective = yaml.safe_load(text)
        effective["services"]["omnigent"]["networks"] = {"default": None}
        effective["services"]["omnigent"]["ports"][0]["published"] = "6767"
        effective["services"]["omnigent"]["ports"][0]["mode"] = "ingress"
        environment = {
            name: "synthetic-private"
            for name in MODULE.project_inputs.renderer.ADMIN_ENV_NAMES
        }
        effective["services"]["omnigent"]["environment"].update(environment)
        effective["services"]["omnigent"]["environment"][
            "OMNIGENT_ACCOUNTS_BASE_URL"
        ] = "http://127.0.0.1:6767"
        if mcp_enabled:
            overlay = yaml.safe_load(
                MODULE.playwright_compose(
                    MODULE.coordinator.Inputs(
                        inputs.release,
                        inputs.image,
                        inputs.mode,
                        inputs.port,
                        inputs.config,
                        inputs.data,
                        self.scratch / "omnigent/mcp-registry.yaml",
                    )
                )
            )
            additions = overlay["services"]["omnigent"]
            effective["services"]["omnigent"]["environment"].update(
                additions["environment"]
            )
            effective["services"]["omnigent"]["volumes"] += additions["volumes"]
            effective["services"]["omnigent"]["networks"]["bootstrap_playwright"] = None
            effective["networks"].update(overlay["networks"])

        def command(argv, environment=None):
            calls.append(argv)
            if argv[:2] == ["docker", "ps"]:
                return "synthetic-container" if inspected else ""
            if argv[:2] == ["docker", "inspect"]:
                return json.dumps([inspected])
            if argv[0] == "ss":
                return ""
            if argv[:2] == ["docker", "compose"]:
                if "config" in argv:
                    return json.dumps(effective)
                self.assertIn("--project-directory", argv)
                self.assertIn(str(self.scratch), argv)
                self.assertEqual(argv[-1], "omnigent")
                self.assertIn("--no-deps", argv)
                self.assertIn("up", argv)
                if fail_up:
                    raise ValueError("interrupted up")
                return ""
            raise AssertionError(f"Unexpected host boundary: {argv}")

        with (
            patch.object(MODULE, "command", command),
            patch.object(
                MODULE.subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 3),
            ),
            patch.object(
                MODULE.release_contract,
                "validate_release",
                side_effect=lambda version, image: {"image": image},
            ) as release,
            patch.object(
                MODULE.project_inputs,
                "project",
                return_value=({"environment": environment}, {}),
            ),
            patch.object(
                MODULE.coordinator,
                "validate_effective",
                wraps=MODULE.coordinator.validate_effective,
            ) as validate,
            patch.dict(os.environ, {}, clear=True),
            patch.object(MODULE, "health") as health,
            patch.object(
                MODULE.playwright_service, "prepare", return_value="172.30.0.1"
            ) as prepare,
        ):
            MODULE.provision(self.conf, infra=self.scratch, fragments=STEP)
            self.assertFalse((self.scratch / "omnigent").exists())
            health.side_effect = ValueError("not ready")
            with self.assertRaisesRegex(ValueError, "not ready"):
                MODULE.provision(
                    self.conf, apply=True, infra=self.scratch, fragments=STEP
                )
            root = self.scratch / "omnigent"
            self.assertEqual(stat.S_IMODE(root.stat().st_mode), 0o2770)
            agents = {
                root / f"{name}.yaml": (root / f"{name}.yaml").stat().st_ino
                for name in MODULE.coordinator.UI_AGENTS
            }
            for path in agents:
                self.assertEqual(path.read_bytes(), (STEP / path.name).read_bytes())
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o660)
            self.assertTrue((root / "selection.json").exists())
            self.assertFalse((root / "coordinator.applied.sha256").exists())
            self.assertTrue(validate.called)
            health.side_effect = None
            MODULE.provision(self.conf, apply=True, infra=self.scratch, fragments=STEP)
            for path, inode in agents.items():
                self.assertEqual(path.stat().st_ino, inode)
            if mcp_enabled:
                self.assertEqual(prepare.call_args.kwargs, {"apply": True})
                self.assertEqual(
                    (root / "mcp-registry.yaml").read_bytes(),
                    MODULE.playwright_registry("172.30.0.1"),
                )
                self.assertTrue(
                    any(str(root / "mcp.compose.yaml") in argv for argv in calls)
                )
            else:
                prepare.assert_not_called()
            self.assertRegex(
                (root / "coordinator.applied.sha256").read_text(), r"^[0-9a-f]{64}\n$"
            )
            self.assertEqual(
                release.call_args.args,
                ("0.27.0", self.configuration["omnigent"]["image"]),
            )
            self.assertFalse(any("down" in argv for argv in calls))
            # Runtime-created descendants are admitted without preflight mutation,
            # then normalized in place on a complete provision rerun.
            artifacts = root / "data/artifacts"
            artifacts.mkdir()
            nested = artifacts / "nested"
            nested.mkdir()
            artifacts.chmod(0o2755)
            nested.chmod(0o755)
            runtime_files = {}
            for name, mode in (
                ("telemetry.json", 0o644),
                ("chat.db", 0o644),
                ("accounts-cookie-secret", 0o600),
            ):
                path = nested / name
                path.write_bytes(b"synthetic-persistent-state")
                path.chmod(mode)
                runtime_files[path] = (path.stat().st_ino, path.read_bytes(), mode)
            directories = {p: p.stat().st_ino for p in (artifacts, nested)}
            MODULE.provision(self.conf, infra=self.scratch, fragments=STEP)
            self.assertEqual(stat.S_IMODE(artifacts.stat().st_mode), 0o2755)
            self.assertEqual(stat.S_IMODE(nested.stat().st_mode), 0o755)
            for path, (inode, content, mode) in runtime_files.items():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode)
            MODULE.provision(self.conf, apply=True, infra=self.scratch, fragments=STEP)
            for path, inode in directories.items():
                self.assertEqual(path.stat().st_ino, inode)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o2770)
            for path, (inode, content, _) in runtime_files.items():
                self.assertEqual(
                    (path.stat().st_ino, path.read_bytes()), (inode, content)
                )
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o660)
            # Both pre-up and post-up interruptions retain the old/current exact
            # image pair; neither interruption permits a foreign image or grant.
            old_image = self.configuration["omnigent"]["image"]
            inspected = {
                "Config": {
                    "Labels": {"org.bootstrap.omnigent.release": "0.27.0"},
                    "Image": old_image,
                    "Cmd": ["python", "/app/entrypoint.py"],
                },
                "HostConfig": {
                    "Privileged": False,
                    "CapDrop": ["ALL"],
                    "SecurityOpt": ["no-new-privileges:true"],
                    "PortBindings": {
                        "8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "6767"}]
                    },
                },
                "NetworkSettings": {"Networks": {"infra_default": {}}},
                "Mounts": [
                    {
                        "Source": str(root / "config.yaml"),
                        "Destination": "/config/config.yaml",
                        "RW": False,
                    },
                    {"Source": str(root / "data"), "Destination": "/data", "RW": True},
                ],
            }
            if mcp_enabled:
                inspected["NetworkSettings"]["Networks"]["bootstrap_playwright"] = {}
                inspected["Mounts"].append(
                    {
                        "Source": str(root / "mcp-registry.yaml"),
                        "Destination": "/config/mcp-registry.yaml",
                        "RW": False,
                    }
                )
            new_image = "ghcr.io/omnigent-ai/omnigent-server@sha256:" + "b" * 64
            self.configuration["omnigent"]["image"] = new_image
            self.conf.write_text(yaml.safe_dump(self.configuration))
            effective["services"]["omnigent"]["image"] = new_image
            fail_up = True
            previous_receipt = (root / "coordinator.applied.sha256").read_bytes()
            with self.assertRaisesRegex(ValueError, "interrupted up"):
                MODULE.provision(
                    self.conf, apply=True, infra=self.scratch, fragments=STEP
                )
            self.assertEqual(
                (root / "coordinator.applied.sha256").read_bytes(), previous_receipt
            )
            self.assertIn("previous", json.loads((root / "selection.json").read_text()))
            fail_up = False
            health.side_effect = ValueError("not ready")
            with self.assertRaisesRegex(ValueError, "not ready"):
                MODULE.provision(
                    self.conf, apply=True, infra=self.scratch, fragments=STEP
                )
            self.assertEqual(
                (root / "coordinator.applied.sha256").read_bytes(), previous_receipt
            )
            inspected["Config"]["Image"] = new_image
            health.side_effect = None
            MODULE.provision(self.conf, apply=True, infra=self.scratch, fragments=STEP)
            self.assertNotEqual(
                (root / "coordinator.applied.sha256").read_bytes(), previous_receipt
            )
            self.assertTrue(any("--force-recreate" in argv for argv in calls))
            if mcp_enabled:
                # Recover both sides of interrupted disable/re-enable recreation.
                for enabled in (False, True):
                    self.configuration["capabilities"]["playwright"] = enabled
                    self.conf.write_text(yaml.safe_dump(self.configuration))
                    service = effective["services"]["omnigent"]
                    if enabled:
                        service["environment"].update(additions["environment"])
                        service["volumes"] += additions["volumes"]
                        service["networks"]["bootstrap_playwright"] = None
                        effective["networks"].update(overlay["networks"])
                    else:
                        del service["environment"]["OMNIGENT_MCP_REGISTRY"]
                        service["volumes"] = [
                            mount
                            for mount in service["volumes"]
                            if mount["target"] != "/config/mcp-registry.yaml"
                        ]
                        del service["networks"]["bootstrap_playwright"]
                        del effective["networks"]["bootstrap_playwright"]
                    prepare.reset_mock()
                    fail_up = True
                    with self.assertRaisesRegex(ValueError, "interrupted up"):
                        MODULE.provision(
                            self.conf, apply=True, infra=self.scratch, fragments=STEP
                        )
                    pending = json.loads((root / "selection.json").read_text())
                    self.assertEqual(pending["playwright_mcp"], enabled)
                    self.assertEqual(pending["previous"]["playwright_mcp"], not enabled)
                    fail_up = False
                    # Retry while the old container still exists.
                    health.side_effect = ValueError("not ready")
                    with self.assertRaisesRegex(ValueError, "not ready"):
                        MODULE.provision(
                            self.conf, apply=True, infra=self.scratch, fragments=STEP
                        )
                    if enabled:
                        inspected["NetworkSettings"]["Networks"][
                            "bootstrap_playwright"
                        ] = {}
                        inspected["Mounts"].append(
                            {
                                "Source": str(root / "mcp-registry.yaml"),
                                "Destination": "/config/mcp-registry.yaml",
                                "RW": False,
                            }
                        )
                    else:
                        del inspected["NetworkSettings"]["Networks"][
                            "bootstrap_playwright"
                        ]
                        inspected["Mounts"] = inspected["Mounts"][:2]
                    health.side_effect = None
                    MODULE.provision(
                        self.conf, apply=True, infra=self.scratch, fragments=STEP
                    )
                    self.assertTrue((root / "mcp-registry.yaml").exists())
                    self.assertTrue((root / "mcp.compose.yaml").exists())
                    if not enabled:
                        prepare.assert_not_called()
            self.configuration["omnigent"]["port"] = 6768
            self.conf.write_text(yaml.safe_dump(self.configuration))
            before = len(calls)
            with self.assertRaisesRegex(ValueError, "canonical URL"):
                MODULE.provision(
                    self.conf, apply=True, infra=self.scratch, fragments=STEP
                )
            self.assertEqual(len(calls), before)

    def test_runtime_data_preflight_refuses_unsafe_descendants_and_managed_modes(self):
        root = self.scratch / "omnigent"
        MODULE.shared_directory(root)
        data = root / "data"
        MODULE.shared_directory(data)
        MODULE.publish(
            root / "selection.json",
            json.dumps(
                MODULE.selection(self.configuration, infra=self.scratch)
            ).encode(),
        )
        lstat = Path.lstat
        for case in (
            "symlink",
            "hardlink",
            "world-write",
            "foreign-owner",
            "foreign-group",
            "special-mode",
            "directory-world-write",
            "managed-file",
            "data-root",
        ):
            with self.subTest(case=case):
                target = data / case
                if case in ("data-root", "directory-world-write"):
                    target = data if case == "data-root" else target
                    target.mkdir(exist_ok=True)
                    target.chmod(0o755 if case == "data-root" else 0o2777)
                elif case == "managed-file":
                    target = root / "config.yaml"
                    target.write_bytes(b"retained")
                    target.chmod(0o644)
                elif case == "symlink":
                    target.symlink_to(root / "selection.json")
                else:
                    target.write_bytes(b"retained")
                    target.chmod(
                        0o666
                        if case == "world-write"
                        else 0o4644
                        if case == "special-mode"
                        else 0o644
                    )
                    if case == "hardlink":
                        os.link(target, data / "second-link")

                def metadata(path, target=target, case=case):
                    result = lstat(path)
                    if path == target and case in ("foreign-owner", "foreign-group"):
                        fields = list(result)
                        fields[4 if case == "foreign-owner" else 5] += 1
                        return os.stat_result(fields)
                    return result

                before = lstat(target)
                with (
                    patch.object(Path, "lstat", metadata),
                    patch.object(MODULE, "command", side_effect=AssertionError("host")),
                    patch.object(
                        MODULE.release_contract,
                        "validate_release",
                        side_effect=AssertionError("release"),
                    ),
                    self.assertRaises(ValueError),
                ):
                    MODULE.provision(self.conf, apply=True, infra=self.scratch)
                self.assertEqual(lstat(target), before)
                # Keep rejected fixtures without affecting subsequent cases.
                if case == "data-root":
                    data.chmod(0o2770)
                elif case == "managed-file":
                    target.chmod(0o660)
                else:
                    target.rename(self.scratch / case)
                    if case == "hardlink":
                        (data / "second-link").rename(self.scratch / "second-link")

    def test_release_failure_precedes_mutation_and_host_operations(self):
        with (
            patch.object(
                MODULE.release_contract,
                "validate_release",
                side_effect=ValueError("release"),
            ),
            patch.object(MODULE, "command", side_effect=AssertionError("host call")),
            patch.object(
                MODULE.subprocess, "run", side_effect=AssertionError("host call")
            ),
            self.assertRaisesRegex(ValueError, "release"),
        ):
            MODULE.provision(self.conf, apply=True, infra=self.scratch, fragments=STEP)
        self.assertFalse((self.scratch / "omnigent").exists())

    def test_automatic_and_retained_selection_and_admitted_image(self):
        image = self.configuration["omnigent"].pop("image")
        self.conf.write_text(yaml.safe_dump(self.configuration))
        self.assertIsNone(
            MODULE.selection(self.configuration, infra=self.scratch)["image"]
        )
        root = self.scratch / "omnigent"
        root.mkdir(mode=0o700)
        old = MODULE.selection(self.configuration, infra=self.scratch)
        old["image"] = image
        with patch.object(
            MODULE.release_contract,
            "validate_release",
            side_effect=ValueError("stop after admission"),
        ) as release:
            with self.assertRaisesRegex(ValueError, "stop after admission"):
                MODULE.provision(self.conf, infra=self.scratch)
            release.assert_called_once_with("0.27.0", None)
            release.reset_mock()
            intent = root / "selection.json"
            intent.write_text(json.dumps(old))
            intent.chmod(0o600)
            with self.assertRaisesRegex(ValueError, "stop after admission"):
                MODULE.provision(self.conf, infra=self.scratch)
            release.assert_called_once_with("0.27.0", image)
            release.reset_mock()
            with self.assertRaisesRegex(ValueError, "stop after admission"):
                MODULE.provision(self.conf, infra=self.scratch, admitted_image=image)
            release.assert_called_once_with("0.27.0", image)
            self.configuration["omnigent"]["image"] = image
            self.conf.write_text(yaml.safe_dump(self.configuration))
            with self.assertRaisesRegex(ValueError, "changed after preflight"):
                MODULE.provision(
                    self.conf,
                    infra=self.scratch,
                    admitted_image=image.replace("a", "b"),
                )

    def test_missing_or_invalid_release_and_present_image_fail_cleanly(self):
        for value in (None, 27, "latest", "0.27"):
            self.configuration["versions"]["omnigent"] = value
            with self.subTest(release=value), self.assertRaises(ValueError):
                MODULE.selection(self.configuration, infra=self.scratch)
        self.configuration["versions"]["omnigent"] = "0.27.0"
        for value in (None, "", 27, "ghcr.io/omnigent-ai/omnigent-server:v0.27.0"):
            self.configuration["omnigent"]["image"] = value
            with self.subTest(image=value), self.assertRaises(ValueError):
                MODULE.selection(self.configuration, infra=self.scratch)

    def test_dollar_credentials_survive_actual_client_only_compose(self):
        seeds = {
            name: "synthetic-$literal-$$-${unset_seed:?must-not-expand}"
            for name in MODULE.project_inputs.renderer.ADMIN_ENV_NAMES
        }
        original = dict(seeds)
        run = subprocess.run
        checked = False

        def command(argv, environment=None):
            nonlocal checked
            if argv[:2] == ["docker", "ps"] or argv[0] == "ss":
                return ""
            if argv[:2] == ["docker", "compose"]:
                if "config" in argv:
                    # Native client interpolation only: no daemon access or .env.
                    argv = argv[:2] + ["--env-file", "/dev/null"] + argv[2:]
                    result = run(
                        argv,
                        env=environment | {"HOME": str(Path.home())},
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 0, "Compose config failed")
                    effective = json.loads(result.stdout)
                    actual = effective["services"]["omnigent"]["environment"]
                    self.assertTrue(
                        all(
                            actual.get(k) == v.replace("$", "$$")
                            for k, v in original.items()
                        )
                    )
                    checked = True
                    return result.stdout
                self.assertTrue(checked)
                self.assertEqual(argv[-4:], ["up", "-d", "--no-deps", "omnigent"])
                return ""
            raise AssertionError("Unexpected host operation")

        with (
            patch.object(MODULE, "command", command),
            patch.object(
                MODULE.subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 3),
            ),
            patch.object(
                MODULE.release_contract,
                "validate_release",
                side_effect=lambda version, image: {"image": image},
            ),
            patch.object(
                MODULE.project_inputs,
                "project",
                return_value=({"environment": seeds}, {}),
            ),
            patch.object(MODULE, "health"),
            patch.dict(os.environ, {}, clear=True),
        ):
            MODULE.provision(self.conf, apply=True, infra=self.scratch, fragments=STEP)
        self.assertTrue(checked)
        self.assertTrue(seeds == original)
        overlay = yaml.safe_load(
            (self.scratch / "omnigent/auth.compose.yaml").read_text()
        )["services"]["omnigent"]["environment"]
        self.assertTrue(
            all(overlay.get(k) == v.replace("$", "$$") for k, v in original.items())
        )

    def test_protected_file_admission_and_compare_before_publish(self):
        directory = self.scratch / "private"
        directory.mkdir(mode=0o700)
        target = directory / "state"
        MODULE.shared_directory(directory)
        MODULE.publish(target, b"retained")
        before = (target.stat().st_ino, target.stat().st_mtime_ns)
        MODULE.publish(target, b"retained")
        self.assertEqual((target.stat().st_ino, target.stat().st_mtime_ns), before)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o660)
        link = directory / "link"
        link.symlink_to(target)
        with self.assertRaises(ValueError):
            MODULE.publish(link, b"unsafe")
        self.assertEqual(target.read_bytes(), b"retained")
        hardlink = directory / "hardlink"
        os.link(target, hardlink)
        with self.assertRaises(ValueError):
            MODULE.publish(target, b"unsafe")
        self.assertEqual(target.read_bytes(), b"retained")
        directory.chmod(0o777)
        with self.assertRaises(ValueError):
            MODULE.admit(directory / "absent")

    def test_legacy_directory_and_file_migrate_without_changing_content(self):
        directory = self.scratch / "private"
        directory.mkdir(mode=0o700)
        directory.chmod(0o2700)
        MODULE.admit(directory, directory=True, mode=0o700)
        MODULE.shared_directory(directory)
        target = directory / "state"
        target.write_bytes(b"retained")
        target.chmod(0o600)
        inode = target.stat().st_ino
        MODULE.publish(target, b"retained")
        self.assertNotEqual(target.stat().st_ino, inode)
        MODULE.publish(target, b"retained")
        self.assertEqual(target.read_bytes(), b"retained")
        self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o2770)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o660)
        for mode in (0o770, 0o2701, 0o3700, 0o4700):
            directory.chmod(mode)
            with self.subTest(mode=oct(mode)), self.assertRaises(ValueError):
                MODULE.admit(directory, directory=True, mode=0o700)

    def test_root_admins_shared_parent_and_coordinator_boundary(self):
        shared = Path("/opt/infra")
        private = shared / "omnigent"
        metadata = {
            Path("/"): (stat.S_IFDIR | 0o755, 0, 0),
            Path("/opt"): (stat.S_IFDIR | 0o755, 0, 0),
            shared: (stat.S_IFDIR | 0o2770, 0, 1234),
            shared / "compose.yaml": (stat.S_IFREG | 0o660, 0, 1234),
            private: (stat.S_IFDIR | 0o700, 0, 1234),
        }

        def lstat(path):
            mode, uid, gid = metadata[path]
            return SimpleNamespace(st_mode=mode, st_uid=uid, st_gid=gid, st_nlink=1)

        with (
            patch.object(MODULE.os, "geteuid", return_value=0),
            patch.object(
                MODULE.grp, "getgrnam", return_value=SimpleNamespace(gr_gid=1234)
            ),
            patch.object(Path, "exists", lambda path: path in metadata),
            patch.object(Path, "is_symlink", return_value=False),
            patch.object(Path, "lstat", lstat),
        ):
            MODULE.admit(shared, directory=True)
            MODULE.admit(shared / "compose.yaml")
            MODULE.admit(private, directory=True, mode=0o700)
            for path, replacement in (
                (shared, (stat.S_IFDIR | 0o2772, 0, 1234)),
                (shared, (stat.S_IFDIR | 0o2770, 0, 999)),
                (shared, (stat.S_IFDIR | 0o2770, 1000, 1234)),
                (shared, (stat.S_IFLNK | 0o777, 0, 1234)),
                (private, (stat.S_IFDIR | 0o770, 0, 1234)),
                (private, (stat.S_IFDIR | 0o700, 0, 999)),
            ):
                previous = metadata[path]
                metadata[path] = replacement
                with (
                    self.subTest(path=path, replacement=replacement),
                    self.assertRaises(ValueError),
                ):
                    MODULE.admit(private, directory=True, mode=0o700)
                metadata[path] = previous

    def test_legacy_state_migration_preserves_inode_and_refuses_links(self):
        for mode in (0o700, 0o2700):
            directory = self.scratch / str(mode)
            directory.mkdir(mode=0o700)
            directory.chmod(mode)
            target = directory / "database"
            target.write_bytes(b"persistent-state")
            target.chmod(0o600)
            inode = target.stat().st_ino
            MODULE.admit(directory, directory=True, mode=0o2770)
            MODULE.admit(target, mode=0o660)
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), mode)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            MODULE.shared_directory(directory)
            MODULE.shared_file(target)
            self.assertEqual(target.stat().st_ino, inode)
            self.assertEqual(target.read_bytes(), b"persistent-state")
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o660)
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o2770)
            link = directory / "link"
            link.symlink_to(target)
            with self.assertRaises(ValueError):
                MODULE.shared_file(link)
            os.link(target, directory / "hardlink")
            with self.assertRaises(ValueError):
                MODULE.shared_file(target)

    def test_missing_or_foreign_admins_group_refuses_without_repair(self):
        directory = self.scratch / "state"
        directory.mkdir(mode=0o700)
        inode = directory.stat().st_ino
        for result in (KeyError("admins"), SimpleNamespace(gr_gid=os.getgid() + 1)):
            kwargs = (
                {"side_effect": result}
                if isinstance(result, KeyError)
                else {"return_value": result}
            )
            with (
                patch.object(MODULE.grp, "getgrnam", **kwargs),
                self.assertRaises((KeyError, ValueError)),
            ):
                MODULE.shared_directory(directory)
            self.assertEqual(directory.stat().st_ino, inode)
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)

    def test_publication_refuses_replaced_admitted_inode(self):
        directory = self.scratch / "state"
        MODULE.shared_directory(directory)
        target = directory / "config"
        MODULE.publish(target, b"retained")
        descriptor = os.open(target, os.O_RDONLY)
        parent = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        replacement = directory / "replacement"
        replacement.write_bytes(b"foreign")
        replacement.chmod(0o660)
        os.replace(replacement, target)
        try:
            with self.assertRaises(MODULE.project_inputs.InputError):
                MODULE.project_inputs.publish_environment(
                    (descriptor, parent, target.name),
                    b"new",
                    mode=0o660,
                    group=os.getgid(),
                )
            self.assertEqual(target.read_bytes(), b"foreign")
        finally:
            os.close(descriptor)
            os.close(parent)

    def test_automatic_image_integrated_activation_and_retention(self):
        self.test_integrated_real_compose_order_recovery_and_unchanged_rerun(
            automatic=True
        )

    def test_integrated_real_compose_order_recovery_and_unchanged_rerun(
        self, automatic=False, mcp_enabled=False
    ):
        resolved_image = self.configuration["omnigent"]["image"]
        if automatic:
            self.configuration["omnigent"].pop("image")
        self.configuration["capabilities"]["caddy"] = True
        if mcp_enabled:
            self.configuration["capabilities"].update(playwright=True, omnigent=True)
        self.configuration["omnigent"]["caddy"] = {
            "mode": "required",
            "hostname": "omni.example.invalid",
        }
        self.conf.write_text(yaml.safe_dump(self.configuration))
        base = self.scratch / "compose.yaml"
        base.write_text(
            yaml.safe_dump(
                {
                    "name": "infra",
                    "services": {
                        "caddy": {"image": "synthetic:fixed", "networks": ["edge"]}
                    },
                    "networks": {"edge": {"external": True, "name": "edge"}},
                }
            )
        )
        central_override = self.scratch / "compose.override.yaml"
        central_override.write_text("services: {}\n")
        base.chmod(0o600)
        central_override.chmod(0o600)
        root = self.scratch / "omnigent"
        root.mkdir(mode=0o700)
        override = root / "compose.override.yaml"
        override.write_text("services: {}\n")
        override.chmod(0o600)
        seeds = dict.fromkeys(
            MODULE.project_inputs.renderer.ADMIN_ENV_NAMES, "synthetic"
        )
        topology = {
            "version": 1,
            "default_bridge_gateway": "172.17.0.1",
            "host_gateway": "172.17.0.1",
            "default_bridge_interface": "docker0",
            "caddy_network": "edge",
            "caddy_address": "172.20.0.2",
            "caddy_interface": "br-synthetic",
        }
        route = None
        inspected = None
        failure = None
        calls = []
        run = subprocess.run

        def command(argv, environment=None):
            nonlocal route, inspected
            calls.append(argv)
            if argv == ["docker", "network", "inspect", "edge"]:
                return json.dumps(
                    [
                        {
                            "IPAM": {
                                "Config": [
                                    {"Subnet": "172.20.0.0/16", "Gateway": "172.20.0.1"}
                                ]
                            },
                            "Containers": {
                                "synthetic": {"IPv4Address": "172.20.0.3/16"}
                            }
                            if inspected
                            else {},
                        }
                    ]
                )
            if "discovery" in argv:
                return "present"
            if argv[:2] == ["docker", "ps"]:
                return "synthetic" if inspected else ""
            if argv[:2] == ["docker", "inspect"]:
                return json.dumps([inspected])
            if argv[0].endswith("caddy-route"):
                if "topology" in argv:
                    return json.dumps(topology)
                if "list" in argv:
                    return json.dumps(
                        {
                            "status": "effective",
                            "pending_recovery": False,
                            "pending_provision": False,
                            "routes": [route] if route else [],
                        }
                    )
                if "register-private" in argv:
                    if failure == "register":
                        raise ValueError("interrupted register")
                    route = {
                        "app": "omnigent",
                        "intent": "private",
                        **json.loads(Path(argv[-1]).read_text()),
                    }
                    return ""
                if "validate-private" in argv:
                    return ""
            if "--acme-config" in argv:
                return ""
            if argv[:2] == ["docker", "compose"]:
                files = [
                    Path(argv[i + 1]) for i, value in enumerate(argv) if value == "-f"
                ]
                if STEP / "coordinator.compose.yaml" in files:
                    self.assertEqual(
                        files,
                        [
                            base,
                            central_override,
                            STEP / "coordinator.compose.yaml",
                            root / "auth.compose.yaml",
                            *([root / "mcp.compose.yaml"] if mcp_enabled else []),
                            override,
                        ],
                    )
                if "config" in argv:
                    result = run(
                        argv[:2] + ["--env-file", "/dev/null"] + argv[2:],
                        env=environment | {"HOME": str(Path.home())},
                        capture_output=True,
                        text=True,
                        stdin=subprocess.DEVNULL,
                        timeout=30,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 0, "Compose config failed")
                    return result.stdout
                self.assertEqual(argv[-1], "omnigent")
                self.assertIn("--no-deps", argv)
                if failure == "up":
                    raise ValueError("interrupted up")
                inspected = {
                    "Id": "synthetic",
                    "Config": {
                        "Labels": {"org.bootstrap.omnigent.release": "0.27.0"},
                        "Image": resolved_image,
                        "Cmd": ["python", "/app/entrypoint.py"],
                    },
                    "HostConfig": {
                        "Privileged": False,
                        "CapDrop": ["ALL"],
                        "SecurityOpt": ["no-new-privileges:true"],
                    },
                    "NetworkSettings": {"Networks": {"edge": {}}},
                    "Mounts": [
                        {
                            "Source": str(root / "config.yaml"),
                            "Destination": "/config/config.yaml",
                            "RW": False,
                        },
                        {
                            "Source": str(root / "data"),
                            "Destination": "/data",
                            "RW": True,
                        },
                    ],
                }
                if mcp_enabled:
                    inspected["NetworkSettings"]["Networks"][
                        "bootstrap_playwright"
                    ] = {}
                    inspected["Mounts"].append(
                        {
                            "Source": str(root / "mcp-registry.yaml"),
                            "Destination": "/config/mcp-registry.yaml",
                            "RW": False,
                        }
                    )
                return ""
            raise AssertionError("Unexpected host operation")

        def health(_):
            if failure == "health":
                raise ValueError("interrupted health")

        with (
            patch.object(MODULE, "command", command),
            patch.object(
                MODULE.subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 3),
            ),
            patch.object(
                MODULE.release_contract,
                "validate_release",
                side_effect=lambda version, image: {"image": image or resolved_image},
            ) as release,
            patch.object(
                MODULE.project_inputs,
                "project",
                return_value=({"environment": seeds}, {}),
            ),
            patch.object(MODULE, "health", health),
            patch.object(
                MODULE.playwright_service, "prepare", return_value="172.30.0.1"
            ),
            patch.dict(os.environ, {}, clear=True),
        ):
            selected = MODULE.provision(self.conf, infra=self.scratch, fragments=STEP)
            self.assertEqual(selected["image"], resolved_image)
            release.assert_called_with("0.27.0", None if automatic else resolved_image)
            for failure in ("register", "up", "health"):
                with self.assertRaisesRegex(ValueError, "interrupted"):
                    MODULE.provision(
                        self.conf,
                        apply=True,
                        infra=self.scratch,
                        fragments=STEP,
                        admitted_image=selected["image"],
                    )
                self.assertFalse((root / "coordinator.applied.sha256").exists())
            failure = None
            MODULE.provision(self.conf, apply=True, infra=self.scratch, fragments=STEP)
            release.assert_called_with("0.27.0", resolved_image)
            retained = {
                p: (p.read_bytes(), p.stat().st_mtime_ns)
                for p in (
                    root / "config.yaml",
                    root / "auth.compose.yaml",
                    root / "coordinator.applied.sha256",
                )
            }
            intent = (root / "selection.json").read_bytes()
            calls.clear()
            MODULE.provision(self.conf, apply=True, infra=self.scratch, fragments=STEP)
            self.assertFalse(any("--force-recreate" in argv for argv in calls))
            self.assertEqual((root / "selection.json").read_bytes(), intent)
            self.assertTrue(
                all(
                    (p.read_bytes(), p.stat().st_mtime_ns) == value
                    for p, value in retained.items()
                )
            )
            for key in (*seeds, "OMNIGENT_ACCOUNTS_BASE_URL"):
                override.write_text(
                    yaml.safe_dump(
                        {
                            "services": {
                                "omnigent": {"environment": {key: "synthetic-drift"}}
                            }
                        }
                    )
                )
                calls.clear()
                with self.assertRaisesRegex(ValueError, "authentication"):
                    MODULE.provision(
                        self.conf, apply=True, infra=self.scratch, fragments=STEP
                    )
                self.assertFalse(
                    any("register-private" in argv or "up" in argv for argv in calls)
                )
                self.assertEqual((root / "selection.json").read_bytes(), intent)
                self.assertTrue(
                    all(
                        (p.read_bytes(), p.stat().st_mtime_ns) == value
                        for p, value in retained.items()
                    )
                )

    def test_playwright_integrated_real_compose_order_and_recovery(self):
        self.test_integrated_real_compose_order_recovery_and_unchanged_rerun(
            mcp_enabled=True
        )

    def test_inspected_container_security_drift_refuses_before_activation(self):
        root = self.scratch / "omnigent"
        root.mkdir(mode=0o700)
        MODULE.shared_directory(root)
        selected = MODULE.selection(self.configuration, infra=self.scratch)
        MODULE.publish(root / "selection.json", json.dumps(selected).encode())
        container = {
            "Config": {
                "Labels": {"org.bootstrap.omnigent.release": "0.27.0"},
                "Image": selected["image"],
                "User": "",
                "Entrypoint": None,
                "Cmd": ["python", "/app/entrypoint.py"],
            },
            "HostConfig": {
                "Privileged": False,
                "CapDrop": ["ALL"],
                "SecurityOpt": ["no-new-privileges:true"],
                "PortBindings": {
                    "8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "6767"}]
                },
            },
            "NetworkSettings": {"Networks": {"infra_default": {}}},
            "Mounts": [
                {
                    "Source": str(root / "config.yaml"),
                    "Destination": "/config/config.yaml",
                    "RW": False,
                },
                {"Source": str(root / "data"), "Destination": "/data", "RW": True},
            ],
        }
        attacks = [
            ("HostConfig", "Privileged", True),
            ("HostConfig", "CapAdd", ["SYS_ADMIN"]),
            ("HostConfig", "SecurityOpt", []),
            ("HostConfig", "NetworkMode", "host"),
            (
                "HostConfig",
                "PortBindings",
                {"8000/tcp": [{"HostIp": "0.0.0.0", "HostPort": "6767"}]},
            ),
            ("Config", "Cmd", ["sh"]),
            ("Config", "Image", "foreign:latest"),
            ("NetworkSettings", "Networks", {"edge": {}}),
        ]
        for section, key, value in attacks:
            attacked = json.loads(json.dumps(container))
            attacked[section][key] = value

            def command(argv, environment=None, attacked=attacked):
                if argv[:2] == ["docker", "ps"]:
                    return "synthetic-container"
                if argv[:2] == ["docker", "inspect"]:
                    return json.dumps([attacked])
                raise AssertionError(f"Unexpected activation: {argv}")

            with (
                self.subTest(section=section, key=key),
                patch.object(
                    MODULE.release_contract,
                    "validate_release",
                    side_effect=lambda version, image: {"image": image},
                ),
                patch.object(
                    MODULE.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess([], 3),
                ),
                patch.object(MODULE, "command", command),
                self.assertRaises(ValueError),
            ):
                MODULE.provision(
                    self.conf, apply=True, infra=self.scratch, fragments=STEP
                )
            self.assertFalse((root / "coordinator.applied.sha256").exists())


if __name__ == "__main__":
    unittest.main()
