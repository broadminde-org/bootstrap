"""Offline stdlib unittest source. No root, nft, Docker, or live registry."""

import copy
import importlib.machinery
import importlib.util
import io
import os
import socket
from pathlib import Path
import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch


SOURCE = Path(__file__).resolve().parents[1] / "firewall-rule"
loader = importlib.machinery.SourceFileLoader("firewall_rule", str(SOURCE))
spec = importlib.util.spec_from_loader(loader.name, loader)
fw = importlib.util.module_from_spec(spec)
loader.exec_module(fw)


def example(app="fixture", port=18443):
    return {"version": 1, "app": app, "owner": "deploy",
            "purpose": "overlay_host_service", "protocol": "tcp", "port": port,
            "ingress_interface": "wt0",
            "allowed_sources": ["100.100.100.10/32", "fd00:1234::10/128"]}


class MemoryStore:
    def __init__(self):
        self.files = {"state.json": fw.seal(fw.empty_state(None))}
        self.events = []
        self.fail_write = None
        self.locked = False

    def read(self, name):
        return copy.deepcopy(self.files.get(name))

    def write(self, name, value):
        self.events.append(("write", name))
        if self.fail_write == name:
            raise OSError("simulated durable commit failure")
        self.files[name] = copy.deepcopy(value)

    def remove(self, name):
        self.events.append(("remove", name))
        del self.files[name]

    @contextmanager
    def lock(self, exclusive=True):
        if self.locked:
            raise AssertionError("nested lock")
        self.locked = True
        self.events.append(("lock", exclusive))
        try:
            yield
        finally:
            self.locked = False


class FakeNft:
    def __init__(self):
        self.current = None
        self.checked = []
        self.applied = []
        self.fail_check = False
        self.fail_apply = False
        self.unavailable = False
        self.unrelated = {"docker": "unchanged", "netbird": "unchanged"}
        self.rule_json = {"nftables": []}
        self.deadline = None
        self.clock = fw.time.monotonic

    def ruleset(self):
        return copy.deepcopy(self.rule_json)

    def live(self):
        if self.unavailable:
            raise fw.Refusal("unavailable")
        return copy.deepcopy(self.current)

    def check(self, tx):
        self.checked.append(copy.deepcopy(tx))
        if self.fail_check:
            raise fw.Refusal("nft check failed")

    def apply(self, tx):
        self.applied.append(copy.deepcopy(tx))
        if self.fail_apply:
            raise fw.Refusal("atomic apply failed")
        self.current = [copy.deepcopy(cmd["add"]) for cmd in tx["nftables"] if "add" in cmd]


class PolicyTests(unittest.TestCase):
    def test_examples(self):
        root = SOURCE.parent
        p = fw.decode((root / "overlay.example.json").read_bytes())
        self.assertEqual(fw.policy(p, p["app"], None), p)
        config = fw.operator_config(fw.decode((root / "operator.example.json").read_bytes()))
        p = fw.decode((root / "caddy.example.json").read_bytes())
        self.assertEqual(fw.policy(p, p["app"], config), p)
        self.assertEqual(fw.decode((root / "initial-state.example.json").read_bytes()),
                         {"version": 1, "apps": {}})

    def test_unknown_duplicate_version_types(self):
        with self.assertRaises(fw.Refusal):
            fw.decode(b'{"version":1,"version":1}')
        for field, value in (("extra", 1), ("version", True), ("version", 2),
                             ("port", True), ("port", "18443"), ("protocol", "udp"),
                             ("app", "../app"), ("owner", "$(id)"),
                             ("ingress_interface", "wt0;id")):
            with self.subTest(field=field, value=value), self.assertRaises(fw.Refusal):
                fw.policy(dict(example(), **{field: value}), "fixture", None)

    def test_empty_broad_overlay_and_overlapping(self):
        for allowed in ([], ["0.0.0.0/0"], ["100.64.0.0/10"], ["10.0.0.0/23"],
                        ["::/0"], ["fd00::/48"], ["0.0.0.0/32"],
                        ["100.100.100.10/32", "100.100.100.0/24"],
                        ["100.100.100.10/24"]):
            with self.subTest(allowed=allowed), self.assertRaises(fw.Refusal):
                fw.policy(dict(example(), allowed_sources=allowed), "fixture", None)

    def test_public_ports(self):
        for p in (0, 80, 443, 65536):
            with self.subTest(port=p), self.assertRaises(fw.Refusal):
                fw.policy(example(port=p), "fixture", None)

    def test_caddy_caller_not_policy_chosen(self):
        config = fw.operator_config({"version": 1, "caddy_address": "192.0.2.10",
                                     "caddy_interface": "br-fixture"})
        p = dict(example(), purpose="caddy_host_backend",
                 ingress_interface="br-fixture", allowed_sources=["192.0.2.10/32"])
        fw.policy(p, "fixture", config)
        for c, change in ((None, {}), (config, {"allowed_sources": ["192.0.2.1/32"]}),
                          (config, {"allowed_sources": ["192.0.2.0/24"]}),
                          (config, {"ingress_interface": "edge"})):
            with self.assertRaises(fw.Refusal):
                fw.policy(dict(p, **change), "fixture", c)

    def test_publication_always_unsupported(self):
        p = dict(example(), purpose="docker_published_backend",
                 destination="192.0.2.20", translated_port=8080)
        with self.assertRaisesRegex(fw.Refusal, "unsupported"):
            fw.policy(p, "fixture", None)
        p = fw.decode((SOURCE.parent / "publication.unsupported.example.json").read_bytes())
        with self.assertRaisesRegex(fw.Refusal, "unsupported"):
            fw.policy(p, p["app"], None)

    def test_bounded_json(self):
        for data in (b"[]", b'{"v":NaN}', b"x" * (fw.LIMIT + 1)):
            with self.assertRaises(fw.Refusal):
                fw.decode(data)

    def test_no_symlink_or_traversal_reads(self):
        # Inject the OS boundary; never create scratch outside designated dirs.
        with patch.object(fw.os, "open", side_effect=OSError("symlink")) as opening:
            with self.assertRaises(OSError):
                fw.safe_read("/untrusted/policy.json")
            self.assertTrue(opening.called)
        for path in ("relative.json", "/a/../b", "/a/./b"):
            with self.assertRaises(fw.Refusal):
                fw.safe_read(path)

    def test_regular_file_nofollow_bounded_os_boundary(self):
        fake_stat = type("Stat", (), {"st_uid": 0, "st_mode": 0o100600, "st_size": 8})()
        with patch.object(fw.os, "open", side_effect=[7, 8]) as opening, \
                patch.object(fw.os, "fstat", return_value=fake_stat), \
                patch.object(fw.os, "read", side_effect=[b'{"v":1}', b""]), \
                patch.object(fw.os, "close"):
            self.assertEqual(fw.safe_read("/policy", trusted=True), b'{"v":1}')
            self.assertTrue(opening.call_args_list[1].args[1] & os.O_NOFOLLOW)
            self.assertTrue(opening.call_args_list[1].args[1] & os.O_NONBLOCK)


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.nft = FakeNft()
        self.controller = fw.Controller(self.store, self.nft, None, topology=lambda *_: None)

    def register(self, app="fixture", port=18443):
        return self.controller.mutate("register", app, example(app, port))

    def test_legacy_null_operator_adoption_preserves_apps_and_is_idempotent(self):
        self.register()
        config = {"version": 1, "caddy_address": "192.0.2.10", "caddy_interface": "br-edge"}
        controller = fw.Controller(self.store, self.nft, config, topology=lambda *_: None)
        before = copy.deepcopy(self.controller.desired())
        self.assertEqual(controller.adopt_operator_config()["status"], "operator-adopted")
        adopted = controller.desired()
        self.assertEqual(adopted["config"], config)
        self.assertEqual(adopted["apps"], before["apps"])
        self.assertEqual(adopted["generation"], before["generation"] + 1)
        generation = adopted["generation"]
        self.assertEqual(controller.adopt_operator_config()["status"], "unchanged")
        self.assertEqual(controller.desired()["generation"], generation)
        self.store.files["journal.json"] = fw.seal({"version": 1})
        with self.assertRaisesRegex(fw.Refusal, "stable existing registry"):
            controller.adopt_operator_config()

    def test_both_families_one_atomic_owned_table_transaction(self):
        self.register()
        self.assertEqual(len(self.nft.applied), 1)
        tx = self.nft.applied[0]
        self.assertTrue(all(cmd["add"][next(iter(cmd["add"]))]["family"] == "inet"
                            for cmd in tx["nftables"]))
        exprs = [r["expr"] for r in fw.rules(self.store.files["state.json"])]
        self.assertIn("ip6", str(exprs))
        self.assertIn("ip", str(exprs))
        self.assertNotIn("accept", str(exprs))
        self.assertEqual(self.nft.unrelated, {"docker": "unchanged", "netbird": "unchanged"})

    def test_repeat_idempotent(self):
        self.register()
        self.register()
        self.assertEqual(len(self.nft.applied), 1)

    def test_global_port_conflict_other_interface_and_family(self):
        self.register()
        p = dict(example("other"), ingress_interface="eth0", allowed_sources=["fd00::10/128"])
        with self.assertRaisesRegex(fw.Refusal, "port already owned"):
            self.controller.mutate("register", "other", p)
        self.assertEqual(len(self.nft.applied), 1)

    def test_deregister_always_tombstone_and_retains_other_app(self):
        self.register()
        self.register("other", 18444)
        old_other = copy.deepcopy(self.store.files["state.json"]["apps"]["other"])
        self.controller.mutate("deregister", "fixture")
        state = self.store.files["state.json"]
        self.assertEqual(state["apps"]["other"], old_other)
        self.assertTrue(state["apps"]["fixture"]["tombstone"])
        app_rules = [r for r in fw.rules(state) if r["comment"].startswith("fixture:")]
        self.assertEqual(len(app_rules), 1)
        self.assertEqual(app_rules[0]["expr"][-1], {"drop": None})
        with self.assertRaises(fw.Refusal):
            self.controller.check_live("fixture")

    def test_port_migration_cannot_abandon_old_endpoint(self):
        self.register()
        with self.assertRaises(fw.Refusal):
            self.controller.mutate("register", "fixture", example(port=18444))

    def test_failed_validation_preserves_registry_effective_and_no_journal(self):
        self.register()
        old = copy.deepcopy(self.store.files)
        live = copy.deepcopy(self.nft.current)
        self.nft.fail_check = True
        with self.assertRaises(fw.Refusal):
            self.register("other", 18444)
        self.assertEqual(old, self.store.files)
        self.assertEqual(live, self.nft.current)

    def test_failed_atomic_apply_retains_prior_protection_and_durable_intent(self):
        self.register()
        live = copy.deepcopy(self.nft.current)
        self.nft.fail_apply = True
        with self.assertRaises(fw.Refusal):
            self.register("other", 18444)
        self.assertEqual(live, self.nft.current)
        self.assertIn("journal.json", self.store.files)
        self.nft.fail_apply = False
        self.controller.mutate("reconcile")
        self.assertNotIn("journal.json", self.store.files)
        self.assertIn("other", self.store.files["state.json"]["apps"])

    def test_crash_between_apply_and_registry_commit_rolls_forward(self):
        self.register()
        self.store.fail_write = "state.json"
        with self.assertRaises(OSError):
            self.register("other", 18444)
        self.assertNotIn("other", self.store.files["state.json"]["apps"])
        self.assertIn("other:deny", str(self.nft.current))
        self.store.fail_write = None
        self.controller.mutate("reconcile")
        self.assertIn("other", self.store.files["state.json"]["apps"])
        self.assertNotIn("journal.json", self.store.files)

    def test_crash_after_commit_before_journal_removal(self):
        self.register()
        real_remove = self.store.remove
        with patch.object(self.store, "remove", side_effect=OSError("crash")):
            with self.assertRaises(OSError):
                self.register("other", 18444)
        self.assertIn("other", self.store.files["state.json"]["apps"])
        self.controller.mutate("reconcile")
        self.assertNotIn("journal.json", self.store.files)
        self.assertIsNotNone(real_remove)

    def test_corrupt_registry_or_journal_never_flushes_protection(self):
        self.register()
        live = copy.deepcopy(self.nft.current)
        old = copy.deepcopy(self.store.files["state.json"])
        for bad in ({}, dict(old, extra=1), dict(old, version=2)):
            self.store.files["state.json"] = bad
            with self.assertRaises(fw.Refusal):
                self.controller.mutate("reconcile")
            self.assertEqual(live, self.nft.current)
        self.store.files["state.json"] = old
        self.store.files["journal.json"] = {"version": 1}
        with self.assertRaises(fw.Refusal):
            self.controller.mutate("reconcile")
        self.assertEqual(live, self.nft.current)

    def test_hook_attachment_and_rule_drift(self):
        self.register()
        self.nft.current[1]["chain"]["prio"] = 10
        self.assertTrue(self.controller.inspect()["drift"])
        with self.assertRaises(fw.Refusal):
            self.controller.check_live("fixture")
        self.controller.mutate("reconcile")
        self.assertFalse(self.controller.inspect()["drift"])
        self.nft.current[-1]["rule"]["expr"][-1] = {"accept": None}
        self.assertTrue(self.controller.inspect()["drift"])

    def test_known_netbird_external_chain_rules_do_not_cause_drift_or_reapply(self):
        self.register()
        applied = len(self.nft.applied)
        wt_input = {"rule": {"family": "inet", "table": fw.TABLE, "chain": "input", "expr": [
            fw.match({"meta": {"key": "iifname"}}, "wt0"),
            {"counter": {"packets": 170, "bytes": 19240}}, {"accept": None}]}}
        wt_forward_established = {"rule": {"family": "inet", "table": fw.TABLE,
                                           "chain": "forward", "expr": [
            fw.match({"meta": {"key": "oifname"}}, "wt0"),
            {"match": {"left": {"ct": {"key": "state"}}, "op": "in",
                       "right": ["established", "related"]}},
            {"counter": {"packets": 0, "bytes": 0}}, {"accept": None}]}}
        wt_forward = {"rule": {"family": "inet", "table": fw.TABLE, "chain": "forward", "expr": [
            fw.match({"meta": {"key": "iifname"}}, "wt0"),
            {"counter": {"packets": 0, "bytes": 0}}, {"accept": None}]}}
        self.nft.current[2:2] = [wt_input]
        self.nft.current.extend([wt_forward_established, wt_forward])
        report = self.controller.inspect()
        self.assertEqual(report["status"], "converged")
        self.assertFalse(report["effective_drift"])
        self.assertEqual(self.controller.check_live("fixture")["status"], "protected")
        self.controller.mutate("reconcile")
        self.assertEqual(len(self.nft.applied), applied)
        self.nft.current[2]["rule"]["expr"][0]["match"]["right"] = "eth0"
        self.assertTrue(self.controller.inspect()["effective_drift"])

    def test_unavailable_is_not_empty_or_converged(self):
        self.register()
        self.nft.unavailable = True
        report = self.controller.inspect()
        self.assertEqual(report["status"], "unavailable")
        self.assertIsNone(report["drift"])
        with self.assertRaises(fw.Refusal):
            self.controller.check_live("fixture")

    def test_missing_registry_is_not_initialization(self):
        del self.store.files["state.json"]
        with self.assertRaises(fw.Refusal):
            self.controller.mutate("reconcile")
        self.assertEqual(self.nft.applied, [])

    def test_all_mutations_and_inspection_use_fd_lock_boundary(self):
        self.register()
        self.controller.inspect()
        self.assertIn(("lock", True), self.store.events)
        self.assertIn(("lock", False), self.store.events)

    def test_operator_identity_change_retains_protection(self):
        self.register()
        live = copy.deepcopy(self.nft.current)
        changed = {"version": 1, "caddy_address": "192.0.2.10", "caddy_interface": "br-fixture"}
        controller = fw.Controller(self.store, self.nft, changed, topology=lambda *_: None)
        with self.assertRaises(fw.Refusal):
            controller.mutate("reconcile")
        self.assertEqual(self.nft.current, live)

    def test_shared_lock_opens_readonly_without_creation(self):
        store = object.__new__(fw.Store)
        store.fd = 7
        fake_stat = type("Stat", (), {"st_uid": 0, "st_mode": 0o100600})()
        with patch.object(fw.os, "open", return_value=8) as opening, \
                patch.object(fw.os, "fstat", return_value=fake_stat), \
                patch.object(fw.os, "close"), patch.object(fw.fcntl, "flock") as flock:
            with store.lock(False):
                self.assertEqual(flock.call_args.args, (8, fw.fcntl.LOCK_SH | fw.fcntl.LOCK_NB))
            flags = opening.call_args.args[1]
            self.assertFalse(flags & os.O_CREAT)
            self.assertFalse(flags & os.O_RDWR)
            self.assertTrue(flags & os.O_NOFOLLOW)

    def test_effective_json_handle_normalization_keeps_hooks(self):
        self.register()
        value = {"nftables": [{"metainfo": {"json_schema_version": 1}},
                               *copy.deepcopy(self.nft.current)]}
        for obj in value["nftables"][1:]:
            obj[next(iter(obj))]["handle"] = 999
        self.assertEqual(fw.effective_objects(value), self.nft.current)


class FakeConnection:
    def __init__(self, frames, uid=1000):
        self.frames = list(frames)
        self.uid = uid
        self.sent = []
        self.timeout = None
        self.connected = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def settimeout(self, timeout):
        self.timeout = timeout

    def recv(self, limit):
        value = self.frames.pop(0) if self.frames else b""
        if isinstance(value, OSError):
            raise value
        if len(value) > limit:
            self.frames.insert(0, value[limit:])
        return value[:limit]

    def sendall(self, data):
        self.sent.append(data)

    def getsockopt(self, *args):
        return fw.struct.pack("3i", 123, self.uid, self.uid)

    def connect(self, path):
        self.connected = path


class StatusTests(unittest.TestCase):
    def setUp(self):
        self.store, self.nft = MemoryStore(), FakeNft()
        self.controller = fw.Controller(self.store, self.nft, None, topology=lambda *_: None)
        self.controller.mutate("register", "fixture", example())

    def request(self, data=b'{"app":"fixture"}'):
        return fw.status_request(data, lambda: self.controller)

    def test_idle_connection_does_not_block_another_status_request(self):
        idle_server, idle_client = socket.socketpair()
        active_server, active_client = socket.socketpair()
        try:
            fw.dispatch_status_connection(idle_server, lambda: self.controller)
            fw.dispatch_status_connection(active_server, lambda: self.controller)
            active_client.settimeout(1)
            active_client.sendall(b'{"app":"fixture"}\n')
            response = bytearray()
            while not response.endswith(b"\n"):
                response.extend(active_client.recv(65536))
            self.assertEqual(fw.decode(response)["status"], "protected")
        finally:
            for connection in (idle_client, active_client):
                connection.close()

    def test_live_status_is_one_app_and_readonly(self):
        self.controller.mutate("register", "other", example("other", 18444))
        before = copy.deepcopy(self.store.files)
        applied = len(self.nft.applied)
        result = self.request()
        self.assertEqual(result["status"], "protected")
        self.assertTrue(result["authoritative"])
        self.assertEqual(result["policy"], example())
        self.assertNotIn("other", fw.encode(result).decode())
        self.assertNotIn("effective", result)
        self.assertEqual(self.store.files, before)
        self.assertEqual(len(self.nft.applied), applied)

    def test_unknown_mutating_duplicate_and_oversize_requests_refused_before_inspect(self):
        for data in (b'{"app":"fixture","command":"register"}',
                     b'{"app":"fixture","app":"other"}', b'{}',
                     b'{"app":"../fixture"}', b'{"app":1}',
                     b'x' * (fw.REQUEST_LIMIT + 1)):
            with self.subTest(data=data[:80]), patch.object(self.controller, "inspect") as inspect:
                result = self.request(data)
                self.assertEqual(result["status"], "unavailable")
                self.assertFalse(result["authoritative"])
                self.assertIsNone(result["policy"])
                inspect.assert_not_called()

    def test_unknown_app_and_corruption_do_not_expose_registry_or_errors(self):
        result = self.request(b'{"app":"unknown"}')
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["policy"])
        self.store.files["state.json"] = {"secret": "do-not-expose"}
        result = self.request()
        self.assertNotIn("secret", fw.encode(result).decode())
        self.assertNotIn("error", result)
        self.assertFalse(result["authoritative"])

    def test_hook_loss_journal_and_tombstone_never_report_protected(self):
        self.nft.current[1]["chain"]["hook"] = "forward"
        self.assertEqual(self.request()["status"], "drift")
        self.controller.mutate("reconcile")
        self.store.files["journal.json"] = {"version": 1}
        before = copy.deepcopy(self.store.files)
        self.assertEqual(self.request()["status"], "unavailable")
        self.assertEqual(self.store.files, before)  # no journal recovery over RPC
        del self.store.files["journal.json"]
        self.controller.mutate("deregister", "fixture")
        self.assertEqual(self.request()["status"], "drift")

    def test_unavailable_and_busy_are_failclosed(self):
        self.nft.unavailable = True
        self.assertEqual(self.request()["status"], "unavailable")
        self.nft.unavailable = False
        with patch.object(self.controller, "inspect", side_effect=fw.Refusal("busy")):
            self.assertFalse(self.request()["authoritative"])

    def test_caddy_identity_is_root_derived_and_change_refuses(self):
        config = fw.operator_config({"version": 1, "caddy_address": "192.0.2.10",
                                     "caddy_interface": "br-fixture"})
        store, nft = MemoryStore(), FakeNft()
        store.files["state.json"] = fw.seal(fw.empty_state(config))
        controller = fw.Controller(store, nft, config, topology=lambda *_: None)
        p = dict(example(), purpose="caddy_host_backend", ingress_interface="br-fixture",
                 allowed_sources=["192.0.2.10/32"])
        controller.mutate("register", "fixture", p)
        result = fw.status_request(b'{"app":"fixture"}', lambda: controller)
        self.assertEqual(result["caller_identity"], {"address": "192.0.2.10", "interface": "br-fixture"})
        changed = fw.Controller(store, nft, dict(config, caddy_address="192.0.2.11"),
                                topology=lambda *_: None)
        result = fw.status_request(b'{"app":"fixture"}', lambda: changed)
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["caller_identity"])

    def test_connection_frames_and_timeout_are_bounded(self):
        connection = FakeConnection([b'{"app":', b'"fixture"}\n'])
        fw.handle_status_connection(connection, lambda: self.controller)
        self.assertGreater(connection.timeout, 0)
        self.assertLessEqual(connection.timeout, fw.SOCKET_TIMEOUT)
        self.assertEqual(fw.decode(connection.sent[0])["status"], "protected")
        for frames in ([b'{"app":"fixture"}\n{}\n'], [b'{}'],
                       [b'x' * (fw.REQUEST_LIMIT + 1)], [TimeoutError("timeout")]):
            connection = FakeConnection(frames)
            fw.handle_status_connection(connection, lambda: self.controller)
            self.assertEqual(fw.decode(connection.sent[0])["status"], "unavailable")

    def test_nonroot_client_requires_root_peer_no_cache_fallback(self):
        response = self.request()
        connection = FakeConnection([fw.encode(response)], uid=0)
        with patch.object(fw, "verify_socket_path"), \
                patch.object(fw.socket, "socket", return_value=connection), \
                patch.object(fw, "safe_read", side_effect=AssertionError("no cache reads")):
            self.assertEqual(fw.socket_inspect("fixture"), response)
        self.assertEqual(connection.connected, fw.STATUS_SOCKET)
        self.assertEqual(connection.sent, [fw.encode({"app": "fixture"})])
        connection = FakeConnection([fw.encode(response)], uid=1000)
        with patch.object(fw, "verify_socket_path"), \
                patch.object(fw.socket, "socket", return_value=connection):
            with self.assertRaises(fw.Refusal):
                fw.socket_inspect("fixture")
        self.assertEqual(connection.sent, [])

    def test_inconsistent_client_response_refused(self):
        response = dict(self.request(), authoritative=False)
        connection = FakeConnection([fw.encode(response)], uid=0)
        with patch.object(fw, "verify_socket_path"), \
                patch.object(fw.socket, "socket", return_value=connection):
            with self.assertRaises(fw.Refusal):
                fw.socket_inspect("fixture")

    def test_socket_path_nofollow_root_owner_and_mode(self):
        good = type("Stat", (), {"st_uid": 0, "st_mode": 0o040755})()
        endpoint = type("Stat", (), {"st_uid": 0, "st_mode": 0o140666})()
        with patch.object(fw.os, "open", side_effect=[7, 8, 9]) as opening, \
                patch.object(fw.os, "close"), patch.object(fw.os, "fstat", return_value=good), \
                patch.object(fw.os, "stat", return_value=endpoint) as stating:
            fw.verify_socket_path()
            self.assertTrue(opening.call_args.args[1] & os.O_NOFOLLOW)
            self.assertIs(stating.call_args.kwargs["follow_symlinks"], False)
        for mode, uid in ((0o140666, 1000), (0o120777, 0), (0o140660, 0)):
            bad = type("Stat", (), {"st_uid": uid, "st_mode": mode})()
            with patch.object(fw.os, "open", side_effect=[7, 8, 9]), \
                    patch.object(fw.os, "close"), patch.object(fw.os, "fstat", return_value=good), \
                    patch.object(fw.os, "stat", return_value=bad):
                with self.assertRaises(fw.Refusal):
                    fw.verify_socket_path()

    def test_cached_snapshot_never_authoritative(self):
        cache = MemoryStore()
        controller = fw.Controller(self.store, self.nft, None, cache, topology=lambda *_: None)
        controller.mutate("register", "other", example("other", 18444))
        snapshot = cache.files["status.json"]
        self.assertIs(snapshot["authoritative"], False)
        self.assertEqual(snapshot["status"], "cached-not-authoritative")
        self.assertIsNone(snapshot["drift"])

    def test_server_requires_fixed_root_activated_listener(self):
        for name, uid in (("/untrusted/status.sock", 0), (fw.STATUS_SOCKET, 1000)):
            listener = MagicMock()
            listener.__enter__.return_value = listener
            listener.family, listener.type = fw.socket.AF_UNIX, fw.socket.SOCK_STREAM
            listener.getsockname.return_value = name
            listener.getsockopt.return_value = 1
            fake_stat = type("Stat", (), {"st_uid": uid})()
            with patch.object(fw, "verify_socket_path"), patch.object(fw.os, "dup", return_value=8) as dup, \
                    patch.object(fw.socket, "socket", return_value=listener), \
                    patch.object(fw.os, "fstat", return_value=fake_stat):
                with self.assertRaises(fw.Refusal):
                    fw.serve_status(lambda: self.controller)
                dup.assert_called_once_with(3)
                listener.accept.assert_not_called()

    def test_busy_shared_registry_never_blocks_status(self):
        store = object.__new__(fw.Store)
        store.fd = 7
        fake_stat = type("Stat", (), {"st_uid": 0, "st_mode": 0o100600})()
        with patch.object(fw.os, "open", return_value=8), \
                patch.object(fw.os, "fstat", return_value=fake_stat), \
                patch.object(fw.os, "close"), \
                patch.object(fw.fcntl, "flock", side_effect=BlockingIOError("busy")):
            with self.assertRaisesRegex(fw.Refusal, "busy"):
                with store.lock(False):
                    self.fail("busy status must not acquire lock")


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.store, self.nft = MemoryStore(), FakeNft()
        self.controller = fw.Controller(self.store, self.nft, None, topology=lambda *_: None)
        self.controller.mutate("register", "fixture", example())

    def pending(self, action="register"):
        prior = self.controller.desired()
        candidate = copy.deepcopy(prior)
        candidate["generation"] += 1
        if action == "deregister":
            candidate["apps"]["fixture"]["tombstone"] = True
        return {"version": 1, "previous": prior, "candidate": candidate,
                "action": action, "app": None if action == "reconcile" else "fixture"}

    def assert_refused_without_apply(self):
        live = copy.deepcopy(self.nft.current)
        applied, checked = len(self.nft.applied), len(self.nft.checked)
        before = copy.deepcopy(self.store.files)
        with self.assertRaises(fw.Refusal):
            self.controller.mutate("reconcile")
        self.assertEqual(len(self.nft.applied), applied)
        self.assertEqual(len(self.nft.checked), checked)
        self.assertEqual(self.nft.current, live)
        self.assertEqual(self.store.files, before)

    def test_valid_json_state_deletion_or_cidr_bitflip_rejected(self):
        original = copy.deepcopy(self.store.files["state.json"])
        self.store.files["journal.json"] = fw.seal(self.pending())
        for change in ("deletion", "cidr"):
            self.store.files["state.json"] = copy.deepcopy(original)
            if change == "deletion":
                self.store.files["state.json"]["apps"] = {}
            else:
                self.store.files["state.json"]["apps"]["fixture"]["policy"]["allowed_sources"] = ["100.100.100.11/32"]
            self.assert_refused_without_apply()

    def test_missing_integrity_state_and_journal_refused(self):
        original = copy.deepcopy(self.store.files["state.json"])
        self.store.files["journal.json"] = fw.seal(self.pending())
        del self.store.files["state.json"]["integrity"]
        self.assert_refused_without_apply()
        self.store.files["state.json"] = original
        del self.store.files["journal.json"]["integrity"]
        self.assert_refused_without_apply()

    def test_valid_shape_journal_bitflip_rejected(self):
        journal = fw.seal(self.pending())
        journal["candidate"]["apps"] = {}
        self.store.files["journal.json"] = journal
        self.assert_refused_without_apply()

    def test_resealed_deletion_or_migration_still_rejected(self):
        for change in ("delete", "owner", "port", "purpose"):
            journal = self.pending()
            if change == "delete":
                journal["candidate"]["apps"] = {}
            else:
                p = journal["candidate"]["apps"]["fixture"]["policy"]
                if change == "owner":
                    p["owner"] = "other-owner"
                elif change == "port":
                    p["port"] = 18444
                else:
                    # Validate the invariant directly, independently of schema.
                    with patch.object(fw, "validate_state", side_effect=lambda state, _: state):
                        p["purpose"] = "caddy_host_backend"
                        self.store.files["journal.json"] = fw.seal(journal)
                        self.assert_refused_without_apply()
                    continue
            self.store.files["journal.json"] = fw.seal(journal)
            self.assert_refused_without_apply()

    def test_reconcile_cannot_reset_tombstone_or_change_allowlist(self):
        self.controller.mutate("deregister", "fixture")
        for change in ("tombstone", "allowlist"):
            journal = self.pending("reconcile")
            entry = journal["candidate"]["apps"]["fixture"]
            if change == "tombstone":
                entry["tombstone"] = False
            else:
                entry["policy"]["allowed_sources"] = ["100.100.100.11/32"]
            self.store.files["journal.json"] = fw.seal(journal)
            self.assert_refused_without_apply()

    def test_deregister_cannot_change_policy(self):
        journal = self.pending("deregister")
        journal["candidate"]["apps"]["fixture"]["policy"]["ingress_interface"] = "eth0"
        self.store.files["journal.json"] = fw.seal(journal)
        self.assert_refused_without_apply()

    def test_root_and_socket_share_formatter_and_pending_never_protected(self):
        with patch.object(fw.time, "time", return_value=123):
            self.assertEqual(self.controller.inspect("fixture"),
                             fw.status_request(b'{"app":"fixture"}', lambda: self.controller))
        self.store.files["journal.json"] = fw.seal(self.pending())
        self.assertEqual(self.controller.inspect()["status"], "drift")
        self.assertEqual(self.controller.inspect("fixture")["status"], "drift")
        del self.store.files["journal.json"]
        self.controller.mutate("deregister", "fixture")
        self.assertEqual(self.controller.inspect()["status"], "converged")
        self.assertEqual(self.controller.inspect("fixture")["status"], "drift")

    def test_loopback_return_precedes_tombstone_deny_only_local(self):
        self.controller.mutate("deregister", "fixture")
        rules = fw.rules(self.controller.desired())
        self.assertEqual(rules[0]["expr"], [fw.match({"meta": {"key": "iifname"}}, "lo"), {"return": None}])
        self.assertEqual(rules[1]["expr"][-1], {"drop": None})
        self.assertNotIn("bridge", str(rules[0]))

    def test_initialize_seals_state_and_uses_exclusive_creation(self):
        memory = MemoryStore()
        memory.files = {}
        real = object.__new__(fw.Store)
        real.fd, real.read, real.write = 7, memory.read, memory.write
        with patch.object(fw.os, "open", return_value=8) as opening, \
                patch.object(fw.os, "close"), patch.object(fw.os, "fchmod"), \
                patch.object(fw.os, "fsync"), patch.object(fw.fcntl, "flock"):
            real.initialize(fw.empty_state(None), FakeNft())
            self.assertTrue(opening.call_args.args[1] & os.O_EXCL)
            self.assertTrue(opening.call_args.args[1] & os.O_NOFOLLOW)
        self.assertEqual(fw.unseal(memory.files["state.json"]), fw.empty_state(None))

    def test_initialize_refuses_existing_state_live_table_or_lock(self):
        memory = MemoryStore()
        real = object.__new__(fw.Store)
        real.fd, real.read, real.write = 7, memory.read, memory.write
        with patch.object(fw.os, "open") as opening:
            with self.assertRaises(fw.Refusal):
                real.initialize(fw.empty_state(None), FakeNft())
            opening.assert_not_called()
        memory.files = {}
        nft = FakeNft()
        nft.current = []
        with patch.object(fw.os, "open") as opening:
            with self.assertRaises(fw.Refusal):
                real.initialize(fw.empty_state(None), nft)
            opening.assert_not_called()
        with patch.object(fw.os, "open", side_effect=FileExistsError("lock exists")):
            with self.assertRaises(FileExistsError):
                real.initialize(fw.empty_state(None), FakeNft())
        self.assertEqual(memory.files, {})


def dnat_rule(original_port=18443):
    expressions = [] if original_port is None else [fw.match(
        {"payload": {"protocol": "tcp", "field": "dport"}}, original_port)]
    return {"rule": {"expr": expressions + [{"dnat": {"addr": "192.0.2.20", "port": 8080}}]}}


class TopologyTests(unittest.TestCase):
    def setUp(self):
        self.nft = FakeNft()
        self.topology = fw.NativeTopology(self.nft)
        self.config = {"version": 1, "caddy_address": "192.0.2.10", "caddy_interface": "br-fixture"}
        self.network_id = "a" * 64
        self.attachments = {"edge": {"NetworkID": self.network_id, "IPAddress": "192.0.2.10",
                                      "IPAMConfig": {"IPv4Address": "192.0.2.10"}}}
        self.network = {"Id": self.network_id, "Driver": "bridge",
                        "Options": {"com.docker.network.bridge.name": "br-fixture"}}

    def test_dnat_conflict_unknown_dynamic_and_opaque_refuse(self):
        for rule in (dnat_rule(), dnat_rule(None), dnat_rule({"set": [18443, 18444]}),
                     {"rule": {"expr": [{"xt": {"name": "DNAT"}}]}}):
            with self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [rule]}, 18443)
        fw.no_dnat_conflict({"nftables": [dnat_rule(80), dnat_rule(443)]}, 18443)
        udp = dnat_rule(None)
        udp["rule"]["expr"].insert(0, fw.match({"meta": {"key": "l4proto"}}, "udp"))
        fw.no_dnat_conflict({"nftables": [udp]}, 18443)

    def test_interface_missing_refuses(self):
        with patch.object(fw.socket, "if_nametoindex", side_effect=OSError("absent")):
            with self.assertRaises(fw.Refusal):
                self.topology.check(example(), None)

    def test_observed_xt_names_and_host_dnat_ports(self):
        rules = []
        matches = {"ip": ("addrtype", "comment", "conntrack", "icmp", "set"),
                   "ip6": ("addrtype", "comment", "conntrack", "hl", "icmp6", "rt", "set")}
        for family, names in matches.items():
            for name in names:
                rules.append({"rule": {"family": family, "table": "arbitrary", "chain": "untrusted-name",
                                       "expr": [{"xt": {"type": "match", "name": name}}]}})
            for name in ("LOG", "NFLOG", "REJECT", "MASQUERADE"):
                rules.append({"rule": {"family": family,
                                       "expr": [{"xt": {"type": "target", "name": name}}]}})
        rules.append({"rule": {"family": "ip", "expr": [{"xt": {"type": "target", "name": "CHECKSUM"}}]}})
        for port in (80, 443, 8082):
            rule = dnat_rule(port)
            rule["rule"].update(family="ip", table="nat", chain="DOCKER")
            rule["rule"]["expr"][-1] = {"xt": {"type": "target", "name": "DNAT"}}
            rule["rule"]["expr"].insert(1, {"counter": {"packets": 422, "bytes": 23337}})
            if port == 8082:
                rule["rule"]["expr"].insert(0, fw.match({"payload": {"protocol": "ip", "field": "daddr"}}, "127.0.0.1"))
            rules.append(rule)
        fw.no_dnat_conflict({"nftables": rules}, 18444)
        renamed = copy.deepcopy(rules)
        for obj in renamed:
            obj["rule"].update(table="not-a-nat-name", chain="not-docker")
        fw.no_dnat_conflict({"nftables": renamed}, 18444)

    def test_xt_schema_unknown_pairs_and_families_refuse(self):
        for xt in (None, [], {}, {"name": "LOG"}, {"type": "target"},
                   {"type": True, "name": "LOG"}, {"type": "target", "name": 1},
                   {"type": "target", "name": "LOG", "rev": 0},
                   {"type": "match", "name": "LOG"}, {"type": "target", "name": "set"},
                   {"type": "target", "name": "SET"}, {"type": "target", "name": "CT"},
                   {"type": "target", "name": "REDIRECT"}, {"type": "target", "name": "TPROXY"},
                   {"type": "match", "name": "unknown"}):
            with self.subTest(xt=xt), self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [{"rule": {"family": "ip", "expr": [{"xt": xt}]}}]}, 18444)
        for family, name, kind in (("bridge", "LOG", "target"), ("inet", "LOG", "target"),
                                   ("arp", "comment", "match"), ("ip", "icmp6", "match"),
                                   ("ip6", "icmp", "match"), ("ip6", "CHECKSUM", "target")):
            with self.subTest(family=family, name=name), self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [{"rule": {"family": family, "expr": [
                    {"xt": {"type": kind, "name": name}}]}}]}, 18444)

    def test_opaque_dnat_requires_earlier_exact_nonconflicting_port(self):
        for port in (None, 18444, True, 0, 65536, "80", {"set": [80, 443]}, {"range": [80, 443]}):
            rule = dnat_rule(port)
            rule["rule"]["family"] = "ip"
            rule["rule"]["expr"][-1] = {"xt": {"type": "target", "name": "DNAT"}}
            with self.subTest(port=port), self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [rule]}, 18444)
        rule = dnat_rule(80)
        rule["rule"]["family"] = "ip"
        rule["rule"]["expr"][-1] = {"xt": {"type": "target", "name": "DNAT"}}
        rule["rule"]["expr"].reverse()
        with self.assertRaises(fw.Refusal):
            fw.no_dnat_conflict({"nftables": [rule]}, 18444)

    def test_opaque_dnat_udp_exclusion_is_earlier_and_explicit(self):
        for protocol in ("udp", 17):
            rule = {"rule": {"family": "ip", "expr": [
                fw.match({"meta": {"key": "l4proto"}}, protocol),
                {"xt": {"type": "target", "name": "DNAT"}}]}}
            fw.no_dnat_conflict({"nftables": [rule]}, 18444)
            rule["rule"]["expr"].reverse()
            with self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [rule]}, 18444)
        with self.assertRaises(fw.Refusal):
            fw.no_dnat_conflict({"nftables": [{"rule": {"family": "ip6", "expr": [
                {"xt": {"type": "match", "name": "icmp6"}},
                {"xt": {"type": "target", "name": "DNAT"}}]}}]}, 18444)

    def test_safe_xt_never_hides_native_conflict_or_other_unknown_extension(self):
        for translation in (dnat_rule(18444), {"rule": {"expr": [{"tproxy": {"port": 18444}}]}}):
            translation["rule"]["family"] = "ip"
            translation["rule"]["expr"].insert(0, {"xt": {"type": "target", "name": "LOG"}})
            with self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [translation]}, 18444)
        with self.assertRaises(fw.Refusal):
            fw.no_dnat_conflict({"nftables": [{"rule": {"family": "ip", "expr": [
                {"xt": {"type": "match", "name": "comment"}},
                {"xt": {"type": "target", "name": "UNKNOWN"}}]}}]}, 18444)

    def test_translation_prefix_mutation_control_flow_and_multiple_targets_refuse(self):
        for expression in ({"mangle": {"key": {"payload": {"protocol": "tcp", "field": "dport"}}, "value": 80}},
                           {"jump": {"target": "another-chain"}}, {"goto": {"target": "another-chain"}},
                           {"unknown": None}, {"xt": {"type": "target", "name": "MASQUERADE"}}):
            rule = dnat_rule(80)
            rule["rule"]["family"] = "ip"
            rule["rule"]["expr"].insert(1, expression)
            with self.subTest(expression=expression), self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [rule]}, 18444)
        rule = dnat_rule(80)
        rule["rule"]["family"] = "ip"
        rule["rule"]["expr"].append({"xt": {"type": "target", "name": "DNAT"}})
        with self.assertRaises(fw.Refusal):
            fw.no_dnat_conflict({"nftables": [rule]}, 18444)

    def test_multiple_port_predicates_and_malformed_expressions_refuse(self):
        rule = dnat_rule(80)
        rule["rule"]["expr"].insert(0, fw.match({"payload": {"protocol": "tcp", "field": "dport"}}, 443))
        with self.assertRaises(fw.Refusal):
            fw.no_dnat_conflict({"nftables": [rule]}, 18444)
        for expression in (None, [], {}, {"counter": {}, "xt": {"type": "target", "name": "LOG"}}):
            with self.subTest(expression=expression), self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [{"rule": {"family": "ip", "expr": [expression]}}]}, 18444)

    def test_nontranslation_comment_text_is_not_a_translation_operation(self):
        rule = {"rule": {"expr": [{"log": {"prefix": "dnat redirect"}}], "comment": "dnat"}}
        fw.no_dnat_conflict({"nftables": [rule]}, 18444)

    def test_unknown_native_operations_refuse_without_translation(self):
        for expression in ({"unknown": None}, {"queue": None}, {"dup": {}}, {"fwd": {}}, {"flow": {}}):
            for prefix in ([], [{"xt": {"type": "target", "name": "LOG"}}]):
                with self.subTest(expression=expression, prefix=prefix), self.assertRaises(fw.Refusal):
                    fw.no_dnat_conflict({"nftables": [{"rule": {"family": "ip", "expr": prefix + [expression]}}]}, 18444)
        for expression in ({"counter": {}}, {"accept": None}, {"drop": None}, {"return": None},
                           {"log": {}}, {"jump": {"target": "filter-chain"}}, {"snat": {}},
                           {"masquerade": None}, {"notrack": None}, {"limit": {}}, {"quota": {}}):
            fw.no_dnat_conflict({"nftables": [{"rule": {"expr": [expression]}}]}, 18444)

    def test_udp_exclusion_does_not_skip_malformed_predicate_validation(self):
        udp = fw.match({"meta": {"key": "l4proto"}}, "udp")
        target = {"xt": {"type": "target", "name": "DNAT"}}
        extra = copy.deepcopy(udp)
        extra["match"]["unknown"] = True
        for expressions in ([extra, target], [udp, {"match": None}, target],
                            [udp, fw.match({"payload": {"protocol": "tcp", "field": "dport"}}, {"set": [80, 443]}), target]):
            with self.subTest(expressions=expressions), self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [{"rule": {"family": "ip", "expr": expressions}}]}, 18444)

    def test_observed_netbird_mark_and_mss_assignments(self):
        rules = []
        for family, mss in (("ip", 1240), ("ip6", 1220)):
            for key, values in (({"ct": {"key": "mark"}}, (113936, 113937)),
                                ({"meta": {"key": "mark"}}, (113952,)),
                                ({"tcp option": {"name": "maxseg", "field": "size"}}, (mss,))):
                for value in values:
                    rules.append({"rule": {"family": family, "table": "not-netbird", "chain": "arbitrary", "expr": [
                        fw.match({"meta": {"key": "iifname"}}, "wt0"),
                        {"mangle": {"key": key, "value": value}}]}})
        fw.no_dnat_conflict({"nftables": rules}, 18444)

    def test_assignment_destination_protocol_unknown_and_dynamic_refuse(self):
        for key in ({"payload": {"protocol": "tcp", "field": "dport"}},
                    {"payload": {"protocol": "tcp", "field": "sport"}},
                    {"payload": {"protocol": "ip", "field": "daddr"}},
                    {"payload": {"protocol": "ip6", "field": "daddr"}},
                    {"meta": {"key": "l4proto"}}, {"ct": {"key": "zone"}},
                    {"tcp option": {"name": "unknown", "field": "size"}}):
            with self.subTest(key=key), self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [{"rule": {"family": "ip", "expr": [
                    {"mangle": {"key": key, "value": 80}}]}}]}, 18444)
        for value in (True, "113936", -1, 0x100000000, {"meta": {"key": "mark"}}):
            with self.subTest(value=value), self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [{"rule": {"family": "ip", "expr": [
                    {"mangle": {"key": {"ct": {"key": "mark"}}, "value": value}}]}}]}, 18444)
        for value in (0, 65536, True):
            with self.subTest(mss=value), self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [{"rule": {"family": "ip6", "expr": [
                    {"mangle": {"key": {"tcp option": {"name": "maxseg", "field": "size"}}, "value": value}}]}}]}, 18444)

    def test_assignment_malformed_schema_and_family_refuse(self):
        valid = {"key": {"meta": {"key": "mark"}}, "value": 113952}
        for assignment in (None, {}, dict(valid, unknown=True), {"key": valid["key"]}, {"value": 1}):
            with self.subTest(assignment=assignment), self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [{"rule": {"family": "ip", "expr": [
                    {"mangle": assignment}]}}]}, 18444)
        with self.assertRaises(fw.Refusal):
            fw.no_dnat_conflict({"nftables": [{"rule": {"family": "bridge", "expr": [{"mangle": valid}]}}]}, 18444)

    def test_allowed_assignment_does_not_hide_conflict_or_certify_translation_prefix(self):
        assignment = {"mangle": {"key": {"ct": {"key": "mark"}}, "value": 113936}}
        for port in (80, 18444):
            rule = dnat_rule(port)
            rule["rule"]["family"] = "ip"
            rule["rule"]["expr"].insert(1, assignment)
            with self.subTest(port=port), self.assertRaises(fw.Refusal):
                fw.no_dnat_conflict({"nftables": [rule]}, 18444)
        with self.assertRaises(fw.Refusal):
            fw.no_dnat_conflict({"nftables": [
                {"rule": {"family": "ip", "expr": [assignment]}}, dnat_rule(18444)]}, 18444)

    def test_static_reservation_required_not_current_ephemeral_ip(self):
        fw.static_caddy_identity(self.attachments, self.network, self.config)
        for change in (None, {}, {"IPv4Address": "192.0.2.11"}):
            value = copy.deepcopy(self.attachments)
            value["edge"]["IPAMConfig"] = change
            with self.assertRaises(fw.Refusal):
                fw.static_caddy_identity(value, self.network, self.config)

    def test_current_address_bridge_or_network_mismatch_refuses(self):
        for field, value in (("IPAddress", "192.0.2.11"), ("NetworkID", "b" * 64)):
            attachments = copy.deepcopy(self.attachments)
            attachments["edge"][field] = value
            with self.assertRaises(fw.Refusal):
                fw.static_caddy_identity(attachments, self.network, self.config)
        for network in (dict(self.network, Driver="overlay"),
                        dict(self.network, Options={"com.docker.network.bridge.name": "wrong"})):
            with self.assertRaises(fw.Refusal):
                fw.static_caddy_identity(self.attachments, network, self.config)

    def test_default_bridge_derivation_and_extra_attachment(self):
        config = dict(self.config, caddy_interface="br-" + self.network_id[:12])
        fw.static_caddy_identity(self.attachments, dict(self.network, Options={}), config)
        with self.assertRaises(fw.Refusal):
            fw.static_caddy_identity(dict(self.attachments, extra=self.attachments["edge"]), self.network, self.config)

    def test_live_activation_refuses_dnat_but_registration_can_stage(self):
        store = MemoryStore()
        self.nft.rule_json = {"nftables": [dnat_rule()]}
        controller = fw.Controller(store, self.nft, None)
        controller.mutate("register", "fixture", example())
        with patch.object(fw.socket, "if_nametoindex", return_value=1):
            self.assertEqual(controller.inspect("fixture")["status"], "unavailable")
            with self.assertRaises(fw.Refusal):
                controller.check_live("fixture")

    def test_check_live_explains_topology_refusal_without_changing_inspection(self):
        store = MemoryStore()
        controller = fw.Controller(store, self.nft, None,
                                   topology=lambda *_: None)
        controller.mutate("register", "fixture", example())
        controller.topology = MagicMock(side_effect=fw.Refusal("opaque destination target"))
        before = copy.deepcopy(store.files)
        result = controller.inspect("fixture")
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(result["authoritative"])
        self.assertNotIn("error", result)
        self.assertNotIn("reason", result)
        with self.assertRaisesRegex(fw.Refusal, "native topology check failed: opaque destination target"):
            controller.check_live("fixture")
        self.assertEqual(store.files, before)
        self.assertEqual(len(self.nft.applied), 1)

    def test_fixed_docker_commands_only_public_network_metadata(self):
        p = dict(example(), purpose="caddy_host_backend", ingress_interface="br-fixture",
                 allowed_sources=["192.0.2.10/32"])
        with patch.object(fw.socket, "if_nametoindex", return_value=1), \
                patch.object(self.topology, "docker", side_effect=[self.attachments, self.network]) as docker:
            self.topology.check(p, self.config)
        self.assertEqual(docker.call_args_list[0].args[0], ["inspect", "caddy", "--format", "{{json .NetworkSettings.Networks}}"])
        self.assertEqual(docker.call_args_list[1].args[0][:3], ["network", "inspect", self.network_id])
        self.assertNotIn("Env", str(docker.call_args_list))

    def test_live_caddy_unreserved_refuses_despite_matching_rules(self):
        store = MemoryStore()
        store.files["state.json"] = fw.seal(fw.empty_state(self.config))
        controller = fw.Controller(store, self.nft, self.config)
        p = dict(example(), purpose="caddy_host_backend", ingress_interface="br-fixture",
                 allowed_sources=["192.0.2.10/32"])
        controller.mutate("register", "fixture", p)
        attachments = copy.deepcopy(self.attachments)
        attachments["edge"]["IPAMConfig"] = None
        with patch.object(fw.socket, "if_nametoindex", return_value=1), \
                patch.object(fw.NativeTopology, "docker", side_effect=[attachments, self.network]):
            result = controller.inspect("fixture")
            self.assertEqual(result["status"], "unavailable")
            self.assertFalse(result["authoritative"])
            self.assertIsNone(result["caller_identity"])


class DeadlineTests(unittest.TestCase):
    def test_trickle_read_does_not_reset_deadline(self):
        connection = FakeConnection([b'{', b'"', b'a', b'pp":"fixture"}\n'])
        with self.assertRaisesRegex(fw.Refusal, "deadline"):
            fw.receive_frame(connection, 1024, deadline=5,
                             clock=iter([0, 1, 2, 3, 4, 5]).__next__)
        self.assertEqual(len(connection.frames), 1)

    def test_slow_processing_closes_without_late_protected_response(self):
        connection = FakeConnection([b'{"app":"fixture"}\n'])
        store, nft = MemoryStore(), FakeNft()
        controller = fw.Controller(store, nft, None, topology=lambda *_: None)
        controller.mutate("register", "fixture", example())
        times = iter([0, 0, 0, 0, 6, 6])
        fw.handle_status_connection(connection, lambda: controller, clock=times.__next__)
        self.assertEqual(connection.sent, [])

    def test_nft_subprocess_uses_total_remaining_budget(self):
        nft = fw.Nft(deadline=5, clock=lambda: 3)
        proc = type("Proc", (), {"stdout": b'{}', "stderr": b'', "returncode": 0})()
        with patch.object(fw.subprocess, "run", return_value=proc) as run:
            nft.run(["-j", "list", "ruleset"])
        self.assertEqual(run.call_args.kwargs["timeout"], 2)


class InspectCliTests(unittest.TestCase):
    def test_root_configuration_error_is_flat_unavailable_json(self):
        output = io.StringIO()
        with patch.object(fw.sys, "argv", ["firewall-rule", "inspect", "fixture", "--json"]), \
                patch.object(fw.sys, "stdout", output), patch.object(fw.os, "geteuid", return_value=0), \
                patch.object(fw.os, "environ", {}), patch.object(fw.os, "umask"), \
                patch.object(fw, "Store", return_value=MemoryStore()), \
                patch.object(fw, "Nft", return_value=FakeNft()), \
                patch.object(fw, "load_config", side_effect=fw.Refusal("corrupt root identity")):
            self.assertEqual(fw.main(), 1)
        value = fw.decode(output.getvalue().encode())
        self.assertEqual(value["app"], "fixture")
        self.assertEqual(value["status"], "unavailable")
        self.assertNotIn("error", value)

    def test_nonroot_missing_socket_is_same_flat_unavailable_json(self):
        output = io.StringIO()
        with patch.object(fw.sys, "argv", ["firewall-rule", "inspect", "fixture", "--json"]), \
                patch.object(fw.sys, "stdout", output), patch.object(fw.os, "geteuid", return_value=1000), \
                patch.object(fw, "socket_inspect", side_effect=fw.Refusal("no socket")):
            self.assertEqual(fw.main(), 1)
        self.assertEqual(fw.decode(output.getvalue().encode())["status"], "unavailable")


class AddCommandTests(unittest.TestCase):
    def run_add(self, controller, uid=0):
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(fw.sys, "argv", ["firewall-rule", "add", "fixture", "policy.json"]), \
                patch.object(fw.sys, "stdout", output), patch.object(fw.sys, "stderr", errors), \
                patch.object(fw.os, "geteuid", return_value=uid), \
                patch.object(fw.os, "environ", {}), patch.object(fw.os, "umask"), \
                patch.object(fw, "Store"), patch.object(fw, "Nft"), \
                patch.object(fw, "load_config", return_value=None), \
                patch.object(fw, "safe_read", return_value=fw.encode(example())), \
                patch.object(fw, "Controller", return_value=controller):
            code = fw.main()
        return code, output.getvalue(), errors.getvalue()

    def test_add_registers_then_checks_live(self):
        controller = MagicMock()
        controller.check_live.return_value = {"app": "fixture", "status": "protected"}
        code, output, errors = self.run_add(controller)
        self.assertEqual(code, 0)
        self.assertEqual(errors, "")
        self.assertEqual(fw.decode(output.encode())["status"], "protected")
        self.assertEqual([call[0] for call in controller.mock_calls], ["mutate", "check_live"])
        controller.mutate.assert_called_once_with("register", "fixture", example())
        controller.check_live.assert_called_once_with("fixture")

    def test_live_check_failure_keeps_registered_policy(self):
        for error in (fw.Refusal("no live protection"), OSError("inspection failed")):
            with self.subTest(error=error):
                controller = MagicMock()
                controller.check_live.side_effect = error
                code, output, errors = self.run_add(controller)
                self.assertEqual(code, 1)
                self.assertEqual(output, "")
                self.assertIn("policy remains registered; backend activation refused", errors)
                controller.mutate.assert_called_once_with("register", "fixture", example())

    def test_registration_failure_skips_live_check(self):
        controller = MagicMock()
        controller.mutate.side_effect = fw.Refusal("registration failed")
        code, _, errors = self.run_add(controller)
        self.assertEqual(code, 1)
        self.assertIn("registration failed", errors)
        controller.check_live.assert_not_called()

    def test_add_requires_root(self):
        controller = MagicMock()
        code, _, errors = self.run_add(controller, uid=1000)
        self.assertEqual(code, 1)
        self.assertIn("root operator required", errors)
        controller.mutate.assert_not_called()
        controller.check_live.assert_not_called()


if __name__ == "__main__":
    unittest.main()
