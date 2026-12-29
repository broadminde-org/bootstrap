"""Offline production-flow tests; every host subprocess is replaced by a stub."""

import copy
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import playwright_service as service


class PlaywrightServiceTests(unittest.TestCase):
    def setUp(self):
        previous_umask = os.umask(0o077)
        self.addCleanup(os.umask, previous_umask)
        self.base = Path(
            tempfile.mkdtemp(prefix="playwright-service-", dir=Path.home() / ".tmpdir")
        )
        self.shared = self.base / "shared"
        self.units = self.base / "units"
        self.state = self.base / "state"
        self.units.mkdir(mode=0o755)
        launcher = self.shared / "launchers" / ("a" * 64)
        launcher.mkdir(parents=True)
        hashes = {}
        for name in ("playwright.py", "runtime.py", "smoke.cjs"):
            path = launcher / name
            path.write_text("synthetic immutable launcher\n")
            path.chmod(0o644)
            hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        release = self.shared / "releases/mcp-0.0.88"
        entry = release / "node_modules/@playwright/mcp/cli.js"
        entry.parent.mkdir(parents=True)
        entry.write_text("synthetic official entrypoint\n")
        entry.chmod(0o644)
        self.selection = self.shared / "selection.json"
        self.record = {
            "schema": 1,
            "node": {},
            "platform": "debian12-x64",
            "cli": {},
            "mcp": {"release": str(release), "entrypoint": str(entry)},
            "launcher": {"root": str(launcher), "sha256": hashes},
        }
        self.selection.write_text(json.dumps(self.record))
        self.selection.chmod(0o644)
        self.data = {
            "Name": service.NETWORK,
            "Id": "b" * 64,
            "Driver": "bridge",
            "Scope": "local",
            "Internal": True,
            "EnableIPv6": False,
            "Ingress": False,
            "Labels": {service.LABEL: service.OWNER},
            "Options": {},
            "IPAM": {
                "Driver": "default",
                "Options": {},
                "Config": [{"Subnet": "172.29.0.0/16", "Gateway": "172.29.0.1"}],
            },
        }
        self.exists = False
        self.table = None
        self.active = False
        self.fail_restart = False
        self.fail_command = None
        self.loaded = ""
        self.bad_owner = None
        self.calls = []
        self.ready = Mock()
        real_lstat = Path.lstat

        def metadata(path):
            info = list(real_lstat(path))
            info[4] = 0 if path != self.bad_owner else 1234
            if path in self.base.parents:
                info[0] &= ~0o022
            return os.stat_result(info)

        for mock in (
            patch.object(Path, "lstat", metadata),
            patch.object(service.os, "geteuid", return_value=0),
            patch.object(service.subprocess, "run", side_effect=self.run_command),
            patch.object(service, "readiness", self.ready),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def run_command(self, args, **kwargs):
        self.calls.append((args, kwargs))
        self.assertTrue(kwargs["check"])
        self.assertEqual(
            kwargs["env"], {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}
        )
        if args == self.fail_command:
            raise subprocess.CalledProcessError(1, args, stderr="synthetic failure")
        if args[:3] == ["docker", "network", "ls"]:
            output = service.NETWORK + "\n" if self.exists else ""
        elif args[:3] == ["docker", "network", "inspect"]:
            output = json.dumps([self.data])
        elif args[:3] == ["docker", "network", "create"]:
            self.exists = True
            output = self.data["Id"]
        elif args == ["nft", "-j", "list", "tables"]:
            output = json.dumps(
                {
                    "nftables": []
                    if self.table is None
                    else [{"table": {"family": "inet", "name": service.TABLE}}]
                }
            )
        elif args == ["nft", "-j", "list", "table", "inet", service.TABLE]:
            output = json.dumps({"nftables": self.table})
        elif args == ["nft", "-j", "-f", "-"]:
            self.table = [obj["add"] for obj in json.loads(kwargs["input"])["nftables"]]
            output = ""
        elif args[:2] == ["systemctl", "show"]:
            if "--property=ActiveState" in args:
                output = "active\n" if self.active else "inactive\n"
            else:
                output = self.loaded or "FragmentPath=\nDropInPaths=\n"
        elif args == ["systemctl", "restart", service.UNIT]:
            if self.fail_restart:
                raise subprocess.CalledProcessError(1, args)
            self.active = True
            output = ""
        elif args in (
            ["systemctl", "daemon-reload"],
            ["systemctl", "enable", service.UNIT],
        ):
            output = ""
        elif args[0] == "ufw":
            output = "Rule added\n"
        else:
            self.fail(f"unexpected host command: {args}")
        return SimpleNamespace(stdout=output)

    def prepare(self, apply=False):
        return service.prepare(True, apply, self.shared, self.state, self.units)

    def mutations(self):
        return [
            args
            for args, _ in self.calls
            if args[:3] == ["docker", "network", "create"]
            or args == ["nft", "-j", "-f", "-"]
            or (args[0] == "systemctl" and args[1] != "show")
            or args[0] == "ufw"
        ]

    def test_disabled_has_no_reads_or_commands(self):
        with patch.object(service, "selection_digest") as selected:
            self.assertIsNone(service.prepare(False, True))
            selected.assert_not_called()
        self.assertEqual(self.calls, [])

    def test_nonroot_apply_refused_before_any_command(self):
        with (
            patch.object(service.os, "geteuid", return_value=1000),
            self.assertRaisesRegex(ValueError, "explicit root"),
        ):
            self.prepare(True)
        self.assertEqual(self.calls, [])

    def test_pending_preflight_does_not_guess_or_mutate(self):
        self.assertIsNone(self.prepare())
        self.assertEqual(self.mutations(), [])
        self.assertFalse(self.state.exists())

    def test_existing_preflight_returns_gateway_without_mutation(self):
        self.exists = True
        self.assertEqual(self.prepare(), "172.29.0.1")
        self.assertEqual(self.mutations(), [])
        self.assertFalse(self.state.exists())

    def test_apply_real_flow_and_unchanged_rerun(self):
        self.assertEqual(self.prepare(True), "172.29.0.1")
        creation = self.mutations()[0]
        self.assertEqual(
            creation,
            [
                "docker",
                "network",
                "create",
                "--driver",
                "bridge",
                "--internal",
                "--label",
                f"{service.LABEL}={service.OWNER}",
                service.NETWORK,
            ],
        )
        # Docker alone chooses the nonoverlapping subnet: no guessed IPAM flags.
        self.assertNotIn("--subnet", creation)
        self.assertEqual(self.table, service.guard_objects(service.network()))
        native = (self.units / service.UNIT).read_text()
        self.assertIn("DynamicUser=yes", native)
        self.assertIn(
            "ExecStart=/usr/local/bin/bootstrap-playwright-mcp-http 172.29.0.1 8931",
            native,
        )
        self.assertIn("StandardInput=file:/dev/zero", native)
        for forbidden in (
            "User=root",
            "RestrictNamespaces",
            "StateDirectory=",
            "EnvironmentFile=",
            "ReadWritePaths=",
        ):
            self.assertNotIn(forbidden, native)
        guard_unit = (self.units / service.GUARD).read_text()
        self.assertIn("Requires=docker.service", guard_unit)
        self.assertIn(f"Before={service.UNIT}", guard_unit)
        paths = [
            *self.state.iterdir(),
            self.units / service.UNIT,
            self.units / service.GUARD,
        ]
        before = {p: (p.stat().st_ino, p.stat().st_mtime_ns) for p in paths}
        self.calls.clear()
        self.prepare(True)
        self.assertEqual(
            self.mutations(),
            [
                self.ufw_command(),
                ["systemctl", "daemon-reload"],
                ["systemctl", "enable", service.UNIT],
            ],
        )
        self.assertEqual(
            before, {p: (p.stat().st_ino, p.stat().st_mtime_ns) for p in paths}
        )

    def ufw_command(self):
        return [
            "ufw",
            "allow",
            "in",
            "on",
            "br-" + "b" * 12,
            "from",
            "172.29.0.0/16",
            "to",
            "172.29.0.1",
            "port",
            "8931",
            "proto",
            "tcp",
            "comment",
            "bootstrap Playwright MCP",
        ]

    def test_ufw_allowance_is_narrow_idempotent_and_precedes_startup(self):
        self.prepare()
        self.assertNotIn(self.ufw_command(), self.mutations())
        self.prepare(True)
        commands = self.mutations()
        self.assertEqual(commands.count(self.ufw_command()), 1)
        self.assertLess(
            commands.index(self.ufw_command()),
            commands.index(["systemctl", "restart", service.UNIT]),
        )
        self.ready.assert_called_once_with("172.29.0.1")
        self.calls.clear()
        self.prepare(True)
        self.assertEqual(self.mutations().count(self.ufw_command()), 1)
        self.assertEqual(self.ready.call_count, 2)

    def test_ufw_failure_prevents_startup_and_receipt(self):
        self.fail_command = self.ufw_command()
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare(True)
        self.assertFalse((self.state / "receipt.json").exists())
        self.assertNotIn(["systemctl", "restart", service.UNIT], self.mutations())
        self.ready.assert_not_called()

    def test_readiness_failure_preserves_receipt_and_retry_intent(self):
        self.ready.side_effect = ValueError("synthetic readiness failure")
        with self.assertRaisesRegex(ValueError, "readiness"):
            self.prepare(True)
        self.assertFalse((self.state / "receipt.json").exists())
        self.assertTrue((self.state / "pending.json").is_file())
        self.ready.side_effect = None
        self.prepare(True)
        receipt = (self.state / "receipt.json").read_bytes()
        self.ready.side_effect = ValueError("synthetic readiness failure")
        with self.assertRaisesRegex(ValueError, "readiness"):
            self.prepare(True)
        self.assertEqual((self.state / "receipt.json").read_bytes(), receipt)

    def test_interrupted_upgrade_can_be_superseded_or_rolled_back(self):
        original_read = Path.read_text
        template = service.HERE / service.UNIT
        original = template.read_text()
        self.prepare(True)
        for target in (original + "# C\n", original):
            with self.subTest(target=target):

                def read_b(path, *args, **kwargs):
                    return (
                        original + "# B\n"
                        if path == template
                        else original_read(path, *args, **kwargs)
                    )

                self.fail_command = ["systemctl", "daemon-reload"]
                with (
                    patch.object(Path, "read_text", read_b),
                    self.assertRaises(subprocess.CalledProcessError),
                ):
                    self.prepare(True)
                self.assertEqual(
                    (self.units / service.UNIT).read_text(),
                    original.replace("@GATEWAY@", "172.29.0.1") + "# B\n",
                )
                pending_before = (self.state / "pending.json").read_bytes()
                self.fail_command = None

                def read_target(path, *args, target=target, **kwargs):
                    return (
                        target
                        if path == template
                        else original_read(path, *args, **kwargs)
                    )

                with patch.object(Path, "read_text", read_target):
                    self.prepare()
                    self.assertEqual(
                        (self.state / "pending.json").read_bytes(), pending_before
                    )
                    self.prepare(True)
                self.assertEqual(
                    (self.units / service.UNIT).read_text(),
                    target.replace("@GATEWAY@", "172.29.0.1"),
                )
                pending = json.loads((self.state / "pending.json").read_text())
                receipt = json.loads((self.state / "receipt.json").read_text())
                self.assertEqual(
                    pending["files"],
                    {name: [digest] for name, digest in receipt["files"].items()},
                )

    def test_pending_hashes_do_not_admit_unrecorded_content(self):
        self.fail_command = ["systemctl", "daemon-reload"]
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare(True)
        (self.units / service.UNIT).write_text("foreign content\n")
        self.fail_command = None
        self.calls.clear()
        with self.assertRaisesRegex(ValueError, "foreign managed"):
            self.prepare(True)
        self.assertEqual(self.mutations(), [])

    def test_inactive_and_selection_changes_restart(self):
        self.prepare(True)
        self.active = False
        self.calls.clear()
        self.prepare(True)
        self.assertIn(["systemctl", "restart", service.UNIT], self.mutations())
        self.record["platform"] = "synthetic-changed-selection"
        self.selection.write_text(json.dumps(self.record))
        self.calls.clear()
        self.prepare(True)
        self.assertIn(["systemctl", "restart", service.UNIT], self.mutations())

    def test_failed_restart_preserves_retry_intent(self):
        self.fail_restart = True
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare(True)
        self.assertFalse((self.state / "receipt.json").exists())
        self.fail_restart = False
        self.calls.clear()
        self.prepare(True)
        self.assertIn(["systemctl", "daemon-reload"], self.mutations())
        self.assertIn(["systemctl", "restart", service.UNIT], self.mutations())

    def test_crash_before_reload_retries_without_permission_repair(self):
        self.fail_command = ["systemctl", "daemon-reload"]
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare(True)
        self.assertFalse((self.state / "receipt.json").exists())
        self.fail_command = None
        self.prepare(True)
        self.assertTrue((self.state / "receipt.json").is_file())

    def test_guard_has_only_endpoint_matches_and_no_other_table_operations(self):
        self.prepare(True)
        for obj in self.table[2:]:
            rule = obj["rule"]
            self.assertEqual(rule["expr"][0]["match"]["right"], "ipv4")
            self.assertEqual(rule["expr"][1]["match"]["right"], "tcp")
            self.assertEqual(rule["expr"][2]["match"]["right"], "172.29.0.1")
            self.assertEqual(rule["expr"][3]["match"]["right"], 8931)
        self.assertEqual(self.table[-1]["rule"]["expr"][-1], {"drop": None})
        interfaces = [
            obj["rule"]["expr"][4]["match"]["right"] for obj in self.table[2:4]
        ]
        self.assertEqual(interfaces, ["br-" + "b" * 12, "lo"])
        for args, kwargs in self.calls:
            if args == ["nft", "-j", "-f", "-"]:
                payload = kwargs["input"]
                self.assertNotIn("flush", payload)
                self.assertNotIn("delete", payload)
                self.assertNotIn("ufw", payload)

    def test_custom_bridge_validated(self):
        self.exists = True
        self.data["Options"] = {"com.docker.network.bridge.name": "pw-mcp0"}
        self.assertEqual(self.prepare(), "172.29.0.1")
        self.assertEqual(service.network()["bridge"], "pw-mcp0")

    def test_network_drift_refused_without_replacement(self):
        original = copy.deepcopy(self.data)
        changes = [
            {"Internal": False},
            {"EnableIPv6": True},
            {"Ingress": True},
            {"Labels": {}},
            {"Driver": "overlay"},
            {"Id": "bad"},
            {"Options": {"unknown": "option"}},
            {"Options": {"com.docker.network.bridge.name": "bad/interface"}},
            {"IPAM": {"Driver": "default", "Config": []}},
            {
                "IPAM": {
                    "Driver": "default",
                    "Config": [{"Subnet": "172.29.0.0/16", "Gateway": "172.30.0.1"}],
                }
            },
            {
                "IPAM": {
                    "Driver": "default",
                    "Config": [{"Subnet": "8.8.8.0/24", "Gateway": "8.8.8.1"}],
                }
            },
            {
                "IPAM": {
                    "Driver": "default",
                    "Config": [{"Subnet": "172.29.0.0/16", "Gateway": "172.29.0.0"}],
                }
            },
        ]
        self.exists = True
        for changeset in changes:
            with self.subTest(changes=changeset):
                self.data = {**copy.deepcopy(original), **changeset}
                self.calls.clear()
                with self.assertRaises(ValueError):
                    self.prepare(True)
                self.assertEqual(self.mutations(), [])

    def test_foreign_unit_dropin_loaded_fragment_and_orphan_table_refused(self):
        self.exists = True
        dropins = self.units / (service.UNIT + ".d")
        dropins.mkdir()
        with self.assertRaisesRegex(ValueError, "dropins"):
            self.prepare(True)
        # Use a separate path, not deletion, to preserve all agent scratch.
        self.units = self.base / "clean-units"
        self.units.mkdir()
        self.loaded = "FragmentPath=/foreign/unit\nDropInPaths=\n"
        with self.assertRaisesRegex(ValueError, "foreign loaded"):
            self.prepare(True)
        self.loaded = ""
        foreign = self.units / service.UNIT
        foreign.write_text("[Service]\nUser=root\n")
        foreign.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "foreign managed"):
            self.prepare(True)
        self.exists = False
        with self.assertRaisesRegex(ValueError, "foreign pending"):
            self.prepare(True)
        self.units = self.base / "orphan-units"
        self.units.mkdir()
        self.table = [{"table": {"family": "inet", "name": service.TABLE}}]
        with self.assertRaisesRegex(ValueError, "orphan"):
            self.prepare(True)
        self.assertEqual(self.mutations(), [])

    def test_foreign_nft_table_and_rule_drift_refused(self):
        self.prepare(True)
        self.table[-1]["rule"]["expr"][-1] = {"accept": None}
        self.calls.clear()
        with self.assertRaisesRegex(ValueError, "foreign or changed"):
            self.prepare(True)
        self.assertEqual(self.mutations(), [])

    def test_nft_handles_are_ignored_but_foreign_objects_are_not(self):
        self.prepare(True)
        for obj in self.table:
            next(iter(obj.values()))["handle"] = 99
        self.prepare()
        self.table.append({"set": {"name": "foreign"}})
        with self.assertRaisesRegex(ValueError, "foreign dedicated"):
            self.prepare()

    def test_selection_metadata_digest_and_paths_refused(self):
        self.bad_owner = self.selection
        with self.assertRaisesRegex(ValueError, "foreign"):
            self.prepare()
        self.bad_owner = None
        self.selection.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "permissions"):
            self.prepare()
        self.selection.chmod(0o644)
        self.record["launcher"]["sha256"]["smoke.cjs"] = "0" * 64
        self.selection.write_text(json.dumps(self.record))
        with self.assertRaisesRegex(ValueError, "digest"):
            self.prepare()
        self.assertEqual(self.calls, [])

    def test_hardlinked_and_symlinked_records_refused(self):
        os.link(self.selection, self.base / "linked-selection")
        with self.assertRaisesRegex(ValueError, "linked"):
            self.prepare()
        link = self.base / "symlink-selection"
        link.symlink_to(self.selection)
        with self.assertRaisesRegex(ValueError, "noncanonical"):
            service.selection_digest(self.shared, link)

    def test_boot_guard_entrypoint_restores_absent_table_and_rejects_drift(self):
        self.prepare(True)
        self.table = None
        endpoint_path = self.state / "endpoint.json"
        with patch.object(sys, "argv", ["helper", "--guard", str(endpoint_path)]):
            service.main()
        self.assertEqual(self.table, service.guard_objects(service.network()))
        self.data["Id"] = "c" * 64
        self.calls.clear()
        with (
            patch.object(sys, "argv", ["helper", "--guard", str(endpoint_path)]),
            self.assertRaisesRegex(ValueError, "identity changed"),
        ):
            service.main()
        self.assertEqual(self.mutations(), [])

    def test_daemon_failure_is_not_network_absence(self):
        self.fail_command = ["docker", "network", "ls", "--format", "{{.Name}}"]
        with self.assertRaises(subprocess.CalledProcessError):
            self.prepare()
        self.assertEqual(self.mutations(), [])


class ReadinessTests(unittest.TestCase):
    def response(self, result=None, *, status=200, session=None, sse=False):
        payload = json.dumps(result).encode() if result is not None else b""
        if sse:
            payload = b": heartbeat\n\ndata: " + payload + b"\n\n"
        body = io.BytesIO(payload)
        return SimpleNamespace(
            status=status,
            read=body.read,
            readline=body.readline,
            read1=body.read1,
            getheader=lambda key, default=None: {
                "Content-Type": "text/event-stream" if sse else "application/json",
                "Mcp-Session-Id": session,
            }.get(key, default),
        )

    def test_initialize_notification_catalog_and_session_termination(self):
        for sse in (False, True):
            with self.subTest(sse=sse):
                responses = [
                    self.response(
                        {
                            "jsonrpc": "2.0",
                            "id": 1,
                            "result": {"protocolVersion": "2024-11-05"},
                        },
                        session="synthetic-session",
                        sse=sse,
                    ),
                    self.response(status=202),
                    self.response(
                        {
                            "jsonrpc": "2.0",
                            "id": 2,
                            "result": {
                                "tools": [
                                    {"name": "browser_navigate"},
                                    {"name": "browser_snapshot"},
                                ]
                            },
                        },
                        sse=sse,
                    ),
                    self.response(),
                ]
                connection = Mock()
                connection.getresponse.side_effect = responses
                with (
                    patch.object(
                        service.http.client, "HTTPConnection", return_value=connection
                    ) as factory,
                    patch.dict(
                        os.environ,
                        {
                            "HTTP_PROXY": "http://invalid.example",
                            "HTTPS_PROXY": "http://invalid.example",
                        },
                    ),
                ):
                    service.readiness("172.29.0.1")
                self.assertEqual(factory.call_count, 4)
                for call in factory.call_args_list:
                    self.assertEqual(call.args, ("172.29.0.1", 8931))
                    self.assertLessEqual(call.kwargs["timeout"], 3)
                requests = connection.request.call_args_list
                messages = [json.loads(call.args[2]) for call in requests[:3]]
                self.assertEqual(
                    [message["method"] for message in messages],
                    ["initialize", "notifications/initialized", "tools/list"],
                )
                self.assertEqual(requests[-1].args[:2], ("DELETE", "/mcp"))
                self.assertEqual(
                    requests[1].args[3]["Mcp-Session-Id"], "synthetic-session"
                )
                self.assertEqual(connection.close.call_count, 4)

    def test_failures_are_bounded_and_sanitized(self):
        failures = [
            OSError("synthetic sensitive error"),
            self.response(status=503),
            self.response(
                {"jsonrpc": "2.0", "id": 1, "error": {"message": "sensitive"}}
            ),
            self.response({"jsonrpc": "2.0", "id": 99, "result": {}}),
            self.response(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "result": {"protocolVersion": "unsupported"},
                }
            ),
        ]
        for failure in failures:
            with self.subTest(failure=failure):
                connection = Mock()
                if isinstance(failure, Exception):
                    connection.getresponse.side_effect = failure
                else:
                    connection.getresponse.return_value = failure
                with (
                    patch.object(
                        service.http.client, "HTTPConnection", return_value=connection
                    ),
                    patch.object(
                        service.time, "monotonic", side_effect=range(0, 200, 5)
                    ),
                    patch.object(service.time, "sleep"),
                    self.assertRaisesRegex(
                        ValueError,
                        "^MCP HTTP readiness did not succeed within 30 seconds$",
                    ),
                ):
                    service.readiness("172.29.0.1")
                self.assertLessEqual(connection.request.call_count, 2)

    def test_missing_catalog_and_notification_failure_do_not_qualify(self):
        for notification_status in (202, 503):
            with self.subTest(notification_status=notification_status):
                connection = Mock()
                connection.getresponse.side_effect = [
                    self.response(
                        {
                            "jsonrpc": "2.0",
                            "id": 1,
                            "result": {"protocolVersion": "2024-11-05"},
                        },
                        session="synthetic-session",
                    ),
                    self.response(status=notification_status),
                    self.response({"jsonrpc": "2.0", "id": 2, "result": {"tools": []}})
                    if notification_status == 202
                    else self.response(),
                    self.response(),
                ] + [OSError("synthetic unavailable endpoint")] * 20
                with (
                    patch.object(
                        service.http.client, "HTTPConnection", return_value=connection
                    ),
                    patch.object(
                        service.time, "monotonic", side_effect=range(0, 200, 2)
                    ),
                    patch.object(service.time, "sleep"),
                    self.assertRaisesRegex(
                        ValueError, "MCP HTTP readiness did not succeed"
                    ),
                ):
                    service.readiness("172.29.0.1")
                self.assertTrue(
                    any(
                        call.args[0] == "DELETE"
                        for call in connection.request.call_args_list
                    )
                )

    def test_trickled_body_cannot_extend_readiness_budget(self):
        response = self.response()
        response.read1 = Mock(return_value=b" ")
        connection = Mock()
        connection.getresponse.return_value = response
        with (
            patch.object(
                service.http.client, "HTTPConnection", return_value=connection
            ),
            patch.object(service.time, "monotonic", side_effect=range(0, 200, 2)),
            patch.object(service.time, "sleep"),
            self.assertRaisesRegex(ValueError, "MCP HTTP readiness did not succeed"),
        ):
            service.readiness("172.29.0.1")
        self.assertLess(response.read1.call_count, 15)


if __name__ == "__main__":
    unittest.main()
