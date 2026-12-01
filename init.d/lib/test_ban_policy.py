#!/usr/bin/env python3
"""Offline policy tests; no daemon, privilege escalation or real firewall calls."""

import configparser
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

import yaml

from fail2ban.server.actions import Actions
from fail2ban.version import version as fail2ban_version
from fail2ban.helpers import extractOptions


LIB = Path(__file__).with_name("ban-policy.sh")
STEPS = LIB.parent.parent
PREVIOUS_POLICY = """# Managed by bootstrap/init.d/53-fail2ban. SSH retains its existing UFW action.
# Separate action/chain names avoid shared flush/unban state between actions.
[caddy-auth]
action = ufw
         iptables[actname=forward, name=caddy-auth-forward, type=allports, chain=FORWARD, protocol=all, blocktype=DROP]
         iptables[actname=docker, name=caddy-auth-docker, type=allports, chain=DOCKER-USER, protocol=all, blocktype=DROP]

[netbird-installer]
action = ufw
         iptables[actname=forward, name=netbird-installer-forward, type=allports, chain=FORWARD, protocol=all, blocktype=DROP]
         iptables[actname=docker, name=netbird-installer-docker, type=allports, chain=DOCKER-USER, protocol=all, blocktype=DROP]
"""


class BanPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(
            prefix="ban-policy-test.", dir=Path.home() / ".tmpdir"
        ))
        self.root.chmod(0o700)
        self.template = self.root / "template"
        self.template.write_text("fixture policy\n")
        self.target = self.root / "target"

    def install(self, previous_hash: str = "") -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", "-c", '. "$1"; install_ban_policy "$2" "$3" "${4:-}"; '
             'printf "%s\\n" "$BAN_POLICY_CHANGED"',
             "fixture", str(LIB), str(self.template), str(self.target), previous_hash],
            capture_output=True, text=True, check=False,
        )

    def test_install_and_noop_preserve_content_and_mtime(self) -> None:
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "true\n")
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        original = self.target.stat().st_mtime_ns
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "false\n")
        self.assertEqual(self.target.read_bytes(), self.template.read_bytes())
        self.assertEqual(self.target.stat().st_mtime_ns, original)

    def test_foreign_file_is_not_overwritten_or_printed(self) -> None:
        self.target.write_text("fixture-sensitive-value\n")
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.target.read_text(), "fixture-sensitive-value\n")
        self.assertNotIn("fixture-sensitive-value", result.stdout + result.stderr)

    def test_exact_previous_policy_upgrade_and_noop(self) -> None:
        previous_hash = hashlib.sha256(PREVIOUS_POLICY.encode()).hexdigest()
        source = (STEPS / "53-fail2ban/run.sh").read_text()
        self.assertIn(f"PREVIOUS_POLICY_SHA256={previous_hash}", source)
        self.target.write_text(PREVIOUS_POLICY)
        self.target.chmod(0o600)
        result = self.install(previous_hash)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "true\n")
        original = self.target.stat().st_mtime_ns
        result = self.install(previous_hash)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "false\n")
        self.assertEqual(self.target.stat().st_mtime_ns, original)

    def test_previous_policy_with_local_extras_is_preserved(self) -> None:
        previous_hash = hashlib.sha256(PREVIOUS_POLICY.encode()).hexdigest()
        edited = PREVIOUS_POLICY + "# local extra\n"
        self.target.write_text(edited)
        result = self.install(previous_hash)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.target.read_text(), edited)

    def test_symlink_is_not_followed(self) -> None:
        self.target.symlink_to(self.template)
        self.assertNotEqual(self.install().returncode, 0)
        self.assertTrue(self.target.is_symlink())

    def test_directory_is_not_replaced(self) -> None:
        self.target.mkdir()
        self.assertNotEqual(self.install().returncode, 0)
        self.assertTrue(self.target.is_dir())

    def test_writable_parent_is_rejected(self) -> None:
        self.root.chmod(0o770)
        self.assertNotEqual(self.install().returncode, 0)
        self.assertFalse(self.target.exists())

    def test_writable_existing_policy_is_rejected(self) -> None:
        self.target.write_bytes(self.template.read_bytes())
        self.target.chmod(0o666)
        self.assertNotEqual(self.install().returncode, 0)

    def test_missing_ipv6_docker_chain_fails_without_mutation(self) -> None:
        result = subprocess.run(
            ["bash", "-c", '. "$1"; '
             'iptables() { [[ "$1 $2" == "-w -S" ]]; }; '
             'ip6tables() { [[ "$3" != DOCKER-USER ]]; }; '
             'require_docker_ban_chains', "fixture", str(LIB)],
            capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ip6tables DOCKER-USER", result.stderr)

    def test_required_chain_checks_are_readonly(self) -> None:
        result = subprocess.run(
            ["bash", "-c", '. "$1"; '
             'iptables() { [[ "$1 $2" == "-w -S" && $# == 3 ]]; }; '
             'ip6tables() { iptables "$@"; }; '
             'require_docker_ban_chains', "fixture", str(LIB)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_installed_110_reload_discards_new_action_but_initial_load_keeps_it(self) -> None:
        if fail2ban_version != "1.1.0":
            self.skipTest("reproduction is specific to the verified installed 1.1.0")

        class InertAction:
            def __init__(self, *args: object) -> None:
                pass

            def clearAllParams(self) -> None:
                pass

            def reload(self, **kwargs: object) -> None:
                pass

            def stop(self) -> None:
                pass

        jail = SimpleNamespace(name="fixture", database=None)
        with mock.patch("fail2ban.server.actions.CommandAction", InertAction):
            actions = Actions(jail)
            actions.add("ufw")
            actions.reload(begin=True)
            actions.add("ufw", reload=True)
            actions.add("docker", reload=True)
            self.assertEqual(list(actions._actions), ["ufw", "docker"])
            actions.reload(begin=False)
            self.assertEqual(list(actions._actions), ["ufw"])

            fresh = Actions(jail)
            fresh.add("ufw")
            fresh.add("docker")
            fresh.reload(begin=False)
            self.assertEqual(list(fresh._actions), ["ufw", "docker"])

    def test_bouncer_template_covers_both_families_without_secrets(self) -> None:
        config = yaml.safe_load(
            (STEPS / "54-crowdsec/firewall-bouncer.yaml.local").read_text()
        )
        self.assertEqual(config, {
            "mode": "iptables", "disable_ipv4": False, "disable_ipv6": False,
            "deny_action": "DROP",
            "iptables_chains": ["INPUT", "FORWARD", "DOCKER-USER"],
            "iptables_v4_chains": [], "iptables_v6_chains": [],
        })

    def test_http_docker_actions_are_scoped_and_ssh_is_not_overridden(self) -> None:
        config = configparser.ConfigParser()
        config.read_string("[caddy-auth]\nport = 443\n[netbird-installer]\nport = 443\n")
        config.read(STEPS / "53-fail2ban/forward-bans.local")
        self.assertEqual(config.sections(), ["caddy-auth", "netbird-installer"])
        for jail in config.sections():
            actions = config[jail]["action"].splitlines()
            self.assertEqual(actions[0], "ufw")
            self.assertEqual(len(actions), 2)
            name, options = extractOptions(actions[1])
            self.assertEqual(name, "iptables")
            self.assertEqual(options, {
                "actname": "docker", "name": f"{jail}-docker",
                "type": "multiport", "chain": "DOCKER-USER", "port": "443",
                "protocol": "tcp", "blocktype": "DROP",
            })

    def test_host_only_bouncer_template_has_no_docker_dependency(self) -> None:
        config = yaml.safe_load(
            (STEPS / "54-crowdsec/firewall-bouncer-host.yaml.local").read_text()
        )
        self.assertEqual(config["iptables_chains"], ["INPUT", "FORWARD"])
        self.assertFalse(config["disable_ipv4"])
        self.assertFalse(config["disable_ipv6"])

    def test_normal_policy_upgrade_restarts_same_named_actions(self) -> None:
        source = (STEPS / "53-fail2ban/run.sh").read_text()
        normal = source.split('post_filter_hash=', 1)[1]
        self.assertIn(
            'if [[ "$BAN_POLICY_CHANGED" == true ]] || ! verify_http_docker_actions',
            normal,
        )

    def test_bouncer_selects_host_or_dual_stack_policy(self) -> None:
        source = (STEPS / "54-crowdsec/run.sh").read_text()
        definition = source.split("configure_bouncer_ban_policy() {", 1)[1].split("\n}", 1)[0]
        for ipv4, ipv6, expected in [(0, 0, "firewall-bouncer.yaml.local"),
                                     (1, 1, "firewall-bouncer-host.yaml.local"),
                                     (0, 1, None), (1, 0, None)]:
            with self.subTest(ipv4=ipv4, ipv6=ipv6):
                script = (
                    f'iptables() {{ return {ipv4}; }}; '
                    f'ip6tables() {{ return {ipv6}; }}; '
                    'require_docker_ban_chains() { iptables && ip6tables; }; '
                    'python3() { :; }; '
                    'install_ban_policy() { printf "%s\\n" "$1"; }; '
                    'STEP_DIR=fixture; BOUNCER_CONFIG=fixture; '
                    'configure_bouncer_ban_policy() {' + definition + '\n}; '
                    'configure_bouncer_ban_policy'
                )
                result = subprocess.run(["bash", "-euc", script],
                                        capture_output=True, text=True, check=False)
                if expected is None:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, "")
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), f"fixture/{expected}")

    def test_targeted_restart_commands_do_not_restart_daemon_or_ssh(self) -> None:
        source = (STEPS / "53-fail2ban/run.sh").read_text()
        definition = source.split("restart_http_ban_jails() {", 1)[1].split("\n}", 1)[0]
        script = ('fail2ban-client() { printf "%s\\n" "$*"; }; '
                  "restart_http_ban_jails() {" + definition + "\n}; "
                  "restart_http_ban_jails")
        result = subprocess.run(
            ["bash", "-euc", script], capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            "reload --restart --if-exists caddy-auth",
            "reload --restart --if-exists netbird-installer",
        ])

    def test_action_postcondition_rejects_inactive_or_obsolete_actions(self) -> None:
        source = (STEPS / "53-fail2ban/run.sh").read_text()
        definition = source.split("verify_http_docker_actions() {", 1)[1].split("\n}", 1)[0]
        script = ("verify_http_docker_actions() {" + definition + "\n}; "
                  'fail2ban-client() { printf "%s\\n" "$FIXTURE_ACTIONS"; }; '
                  "verify_http_docker_actions")
        for actions, expected_success in [
            ("ufw\ndocker", True),
            ("The jail caddy-auth has the following actions:\nufw, docker", True),
            ("The jail netbird-installer has the following actions:\nufw, docker", True),
            ("docker, ufw", True),
            ("ufw", False),
            ("ufw\ndocker\nforward", False),
            ("ufw, docker, forward", False),
            ("ufw, docker-other", False),
        ]:
            with self.subTest(actions=actions):
                result = subprocess.run(
                    ["bash", "-euc", script], capture_output=True, text=True,
                    env={"PATH": "/usr/bin:/bin", "FIXTURE_ACTIONS": actions},
                    check=False,
                )
                self.assertEqual(result.returncode == 0, expected_success, result.stderr)

    def test_existing_http_filters_detect_both_address_families(self) -> None:
        source = (STEPS / "53-fail2ban/run.sh").read_text()
        filters = [line for line in source.splitlines()
                   if line.startswith("failregex = ")]
        self.assertEqual(len(filters), 2)
        for index, uri in enumerate(["/api/fixture", "/install/fixture"]):
            log = self.root / f"http-{index}.log"
            log.write_text("\n".join(json.dumps({
                "level": "info", "ts": 1796054400.0,
                "request": {"client_ip": ip, "uri": uri}, "status": 401,
            }, separators=(",", ":")) for ip in ["203.0.113.42", "2001:db8::42"])
                           + "\n")
            regex = filters[index].split(" = ", 1)[1]
            result = subprocess.run(
                ["fail2ban-regex", str(log), regex],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("2 matched", result.stdout)


if __name__ == "__main__":
    unittest.main()
