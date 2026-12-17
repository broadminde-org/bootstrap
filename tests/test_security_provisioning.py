"""Offline shell reconciliation tests. No root checks or system commands run."""

import os
import json
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def section(step: str, name: str) -> str:
    source = (ROOT / "init.d" / step / "run.sh").read_text()
    return source.split(f"# BEGIN {name}\n", 1)[1].split(f"# END {name}", 1)[0]


class SecurityProvisioningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.work = Path(tempfile.mkdtemp(prefix="security-tests-", dir="/tmp/kilo"))

    def shell(self, script: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", "-c", "set -euo pipefail\n" + script],
            env={**os.environ, **env}, capture_output=True, text=True, check=False,
        )

    def fail2ban(self, validation: int = 0) -> subprocess.CompletedProcess[str]:
        return self.shell(
            'MARKER="# Managed by bootstrap/init.d/53-fail2ban. Do not edit by hand."\n'
            f'fail2ban-client() {{ return {validation}; }}\n'
            'changed=0\n' + section("53-fail2ban", "managed reconciliation")
            + '\nprintf "changed=%s\\n" "$changed"',
            JAIL_LOCAL=str(self.work / "jail.local"), FILTER_DIR=str(self.work),
        )

    def acquisition(self, log: Path) -> subprocess.CompletedProcess[str]:
        return self.shell(
            'MARKER="# Managed by bootstrap/init.d/54-crowdsec. Do not edit by hand"\n'
            'tmp_key="$ACQUIS_D/unused"\n'
            + section("54-crowdsec", "managed acquisition")
            + '\nprintf "changed=%s\\n" "$acquis_changed"',
            ACQUIS_D=str(self.work), CADDY_ACQUIS_DROPIN=str(self.work / "caddy.yaml"),
            RESOLVED_CADDY_LOG=str(log),
        )

    def test_ssh_only_and_idempotence(self) -> None:
        self.assertEqual(self.fail2ban().returncode, 0)
        jail = (self.work / "jail.local").read_text()
        self.assertIn("[sshd]", jail)
        self.assertNotIn("caddy-auth", jail)
        self.assertIn("changed=0", self.fail2ban().stdout)

    def test_owned_filter_removal_operator_preservation(self) -> None:
        owned = self.work / "caddy-auth.conf"
        owned.write_text("# Managed by bootstrap/init.d/53-fail2ban. Do not edit by hand.\n")
        operator = self.work / "netbird-installer.conf"
        operator.write_text("operator filter\n")
        self.assertEqual(self.fail2ban().returncode, 0)
        self.assertFalse(owned.exists())
        self.assertEqual(operator.read_text(), "operator filter\n")

    def test_operator_jail_and_symlink_refused(self) -> None:
        jail = self.work / "jail.local"
        jail.write_text("operator jail\n")
        self.assertNotEqual(self.fail2ban().returncode, 0)
        self.assertEqual(jail.read_text(), "operator jail\n")
        linkdir = self.work / "links"
        linkdir.mkdir()
        (linkdir / "jail.local").symlink_to(jail)
        self.work = linkdir
        self.assertNotEqual(self.fail2ban().returncode, 0)

    def test_failed_fail2ban_validation(self) -> None:
        self.assertNotEqual(self.fail2ban(validation=1).returncode, 0)

    def test_caddy_registry_preflight_refuses_before_managed_writes(self) -> None:
        body = section("60-caddy", "registry preflight")
        mocks = 'docker() { printf "%s" "${RUNNING:-}"; }\n'
        env = {"STACK_DIR": str(self.work)}
        self.assertEqual(self.shell(mocks + body, **env).returncode, 0)
        marker = self.work / ".route-initialized"
        marker.write_text("initialized\n")
        for running in ("", "container"):
            result = self.shell(mocks + body, **env, RUNNING=running)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("missing manifest", result.stderr)
        (self.work / ".route-state.json").write_text('{"entries":{}}')
        self.assertNotEqual(self.shell(mocks + body, **env).returncode, 0)
        self.assertEqual(self.shell(mocks + body, **env, RUNNING="container").returncode, 0)
        source = (ROOT / "init.d/60-caddy/run.sh").read_text()
        self.assertLess(source.index("# END registry preflight"), source.index("# Step 1: Seed"))

    def test_caddy_failed_build_preserves_identical_source_retry(self) -> None:
        source = (ROOT / "init.d/60-caddy/run.sh").read_text()
        start = source.index("image_changed=0\n")
        flags = source[start:source.index("\n# Keep main's single version input", start)]
        start = source.index("sync_file() {")
        sync = source[start:source.index('\nmkdir -p "$STACK_DIR/bin"', start)]
        dockerfile = self.work / "source.Dockerfile"
        dockerfile.write_text("FROM fixture\n")
        # Redirect install ownership only in this offline function copy.
        script = flags + sync.replace("install -g admins", "install")
        script += '\nsync_file "$SOURCE" "$STACK_DIR/Dockerfile" 0644 image_changed\n'
        env = {"STACK_DIR": str(self.work), "SOURCE": str(dockerfile)}
        failed = self.shell(script + 'false\n', **env)
        self.assertNotEqual(failed.returncode, 0)
        self.assertTrue((self.work / ".image-update-pending").exists())
        retry = self.shell(script + 'printf "retry=%s\\n" "$image_changed"\n', **env)
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertIn("retry=1", retry.stdout)
        self.assertLess(source.index('central_json "$was_running"'),
                        source.index('rm -f "$STACK_DIR/.image-update-pending"'))

    def test_caddy_build_argument_controls_compilation(self) -> None:
        dockerfile = (ROOT / "init.d/60-caddy/stack/Dockerfile").read_text()
        self.assertIn('xcaddy build "v${CADDY_VERSION}"', dockerfile)
        self.assertIn('AS builder\nARG CADDY_VERSION\n', dockerfile)

    def test_missing_empty_existing_and_removed_log(self) -> None:
        log = self.work / "access.log"
        self.assertEqual(self.acquisition(log).returncode, 0)
        dropin = self.work / "caddy.yaml"
        self.assertFalse(dropin.exists())
        self.assertIn("changed=0", self.acquisition(log).stdout)
        log.write_text("")
        self.assertIn("changed=1", self.acquisition(log).stdout)
        self.assertIn("type: caddy", dropin.read_text())
        log.write_text('{"request": {}, "status": 200}\n')
        self.assertIn("changed=0", self.acquisition(log).stdout)
        # Simulate loss without deleting test scratch files.
        log.rename(self.work / "retained.log")
        self.assertIn("changed=1", self.acquisition(log).stdout)
        self.assertFalse(dropin.exists())

    def test_full_acquisition_comparison_and_operator_refusal(self) -> None:
        log = self.work / "it's.log"
        log.write_text("")
        self.acquisition(log)
        dropin = self.work / "caddy.yaml"
        dropin.write_text(dropin.read_text() + "  stale: true\n")
        self.assertIn("changed=1", self.acquisition(log).stdout)
        self.assertNotIn("stale", dropin.read_text())
        self.assertIn("it''s.log", dropin.read_text())
        dropin.write_text("operator config\n")
        self.assertNotEqual(self.acquisition(log).returncode, 0)
        self.assertEqual(dropin.read_text(), "operator config\n")

    def test_lapi_gate_and_validation(self) -> None:
        config = self.work / "config.yaml"
        script = 'gateway=172.17.0.1\n'
        script += section("54-crowdsec", "LAPI safety gate")
        for listener in ("0.0.0.0:8080", "[::]:8080", "192.0.2.1:8080", "172x17x0x1:8080", ""):
            config.write_text(f"    listen_uri: {listener}\n")
            result = self.shell(script, CONFIG_YAML=str(config))
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("validated", result.stdout)
        config.write_text("    listen_uri: 127.0.0.1:8080\n")
        self.assertEqual(self.shell(script, CONFIG_YAML=str(config)).returncode, 0)
        config.write_text("    listen_uri: 172.17.0.1:8080\n")
        self.assertEqual(self.shell(script, CONFIG_YAML=str(config)).returncode, 0)
        config.write_text("    listen_uri: 172.17.0.1:8080\n    listen_uri: 127.0.0.1:8080\n")
        self.assertNotEqual(self.shell(script, CONFIG_YAML=str(config)).returncode, 0)
        config.write_text("    listen_uri: 172.17.0.1:8080\n")
        Path(str(config) + ".local").write_text("api:\n  server:\n    listen_uri: 0.0.0.0:8080\n")
        self.assertNotEqual(self.shell(script, CONFIG_YAML=str(config)).returncode, 0)

    def test_lapi_listener_and_host_client_rewrites_execute_and_are_idempotent(self) -> None:
        source = (ROOT / "init.d/54-crowdsec/run.sh").read_text()
        body = source.split('# BEGIN LAPI safety gate\n', 1)[1].split(
            'crowdsec -t -c "$CONFIG_YAML"', 1)[0]
        body = body.replace('/etc/crowdsec/', str(self.work) + '/')
        config = self.work / 'config.yaml'
        credentials = self.work / 'local_api_credentials.yaml'
        bouncers = self.work / 'bouncers'
        bouncers.mkdir()
        bouncer = bouncers / 'crowdsec-firewall-bouncer.yaml'
        for suffix in ('', '/'):
            config.write_text('    listen_uri: 127.0.0.1:8080\n')
            credentials.write_text(f'url: http://127.0.0.1:8080{suffix}\nlogin: preserved\n')
            bouncer.write_text(f'api_url: http://127.0.0.1:8080{suffix}\nother: preserved\n')
            result = self.shell(body, CONFIG_YAML=str(config), gateway='172.17.0.1')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(config.read_text(), '    listen_uri: 172.17.0.1:8080\n')
            self.assertEqual(credentials.read_text(), 'url: http://172.17.0.1:8080/\nlogin: preserved\n')
            self.assertEqual(bouncer.read_text(), 'api_url: http://172.17.0.1:8080/\nother: preserved\n')
            again = self.shell(body, CONFIG_YAML=str(config), gateway='172.17.0.1')
            self.assertEqual(again.returncode, 0, again.stderr)
        bouncer.write_text('api_url: http://192.0.2.1:8080/\n')
        self.assertNotEqual(self.shell(body, CONFIG_YAML=str(config), gateway='172.17.0.1').returncode, 0)
        self.assertEqual(bouncer.read_text(), 'api_url: http://192.0.2.1:8080/\n')

    def test_activation_order_and_no_broad_firewall_mutation(self) -> None:
        source = (ROOT / "init.d/54-crowdsec/run.sh").read_text()
        self.assertLess(source.index('crowdsec -t'), source.index('systemctl enable --now crowdsec'))
        self.assertIn('ufw allow in on "$edge_bridge" from "$edge_subnet" to "$gateway" port 8080', source)
        self.assertIn('type filter hook input priority -10', source)
        self.assertIn('ip daddr $gateway tcp dport 8080 drop', source)
        self.assertNotIn('0.0.0.0:8080', source)
        self.assertLess(source.index('nft --file "$guard"'), source.index('  crowdsec crowdsec-firewall-bouncer-iptables'))
        self.assertNotIn("usermod -aG crowdsec \"$SUDO_USER\"", source)
        self.assertIn("require_deploy_user", source)
        self.assertNotIn("awk", source)
        f2b = (ROOT / "init.d/53-fail2ban/run.sh").read_text()
        self.assertLess(f2b.index('fail2ban-client -t'), f2b.index('systemctl enable --now'))

    def test_crowdsec_package_upgrade_preserves_config_without_prompt(self) -> None:
        source = (ROOT / "init.d/54-crowdsec/run.sh").read_text()
        install = source.split('apt-get update\n', 1)[1].split('\n\n', 1)[0]
        result = self.shell('apt-get() { printf "%s\\n" "$@"; }\n' + install)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Dpkg::Options::=--force-confdef', result.stdout)
        self.assertIn('Dpkg::Options::=--force-confold', result.stdout)
        self.assertIn('crowdsec-firewall-bouncer-iptables', result.stdout)

    def test_ufw_ssh_config_uses_selected_yaml_and_normalizes(self) -> None:
        config = self.work / "selected.conf.yml"
        library = ROOT / "init.d/lib/conf.sh"
        body = section("52-ufw", "management SSH config")
        script = f'. "{library}"\nload_conf\n' + body + '\nprintf "cidr=%s\\n" "$MGMT_SSH_CIDR"\n'
        for value, expected in (('"0.0.0.0/0"', "0.0.0.0/0"),
                                ("192.0.2.17/24", "192.0.2.0/24"),
                                ('"2001:db8::17/64"', "2001:db8::/64"),
                                ("192.0.2.17/32", "192.0.2.17"),
                                ('"2001:db8::17/128"', "2001:db8::17")):
            config.write_text(f"caddy:\n  acme_email: other@example.invalid\nufw:\n  mgmt_ssh_cidr: {value}\n")
            result = self.shell(script, BOOTSTRAP_CONFIG_FILE=str(config), MGMT_SSH_CIDR="198.51.100.0/24")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"cidr={expected}", result.stdout)
        self.assertNotIn("env_file_value", body)
        source = (ROOT / "init.d/52-ufw/run.sh").read_text()
        self.assertLess(source.index("# END management SSH config"), source.index("mkdir -p"))

    def test_ufw_ssh_config_missing_empty_invalid_refused(self) -> None:
        config = self.work / "selected.conf.yml"
        script = f'. "{ROOT / "init.d/lib/conf.sh"}"\nload_conf\n' + section("52-ufw", "management SSH config")
        for text in ("caddy:\n  wildcards: dev\n", 'ufw:\n  mgmt_ssh_cidr: ""\n',
                     "ufw:\n  mgmt_ssh_cidr: invalid\n",
                     'ufw:\n  mgmt_ssh_cidr: "192.0.2.0/24 198.51.100.0/24"\n'):
            config.write_text(text)
            result = self.shell(script, BOOTSTRAP_CONFIG_FILE=str(config), MGMT_SSH_CIDR="0.0.0.0/0")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("ERROR: ufw.mgmt_ssh_cidr", result.stderr)

    def test_ufw_enable_gate_accepts_canonical_rules_and_refuses_missing(self) -> None:
        source = (ROOT / "init.d/52-ufw/run.sh").read_text()
        body = source[source.index('echo ""\nif ufw status'):]
        mocks = ('ufw() { case "$*" in "status") printf "Status: %s\\n" "$STATUS" ;; '
                 '"show added") printf "%s\\n" "$RULES" ;; '
                 '"--force enable") printf "ENABLED\\n" ;; "status verbose") : ;; '
                 '*) return 99 ;; esac; }\n')
        cases = (("192.0.2.0/24", "ufw allow from 192.0.2.0/24 to any port 22 proto tcp"),
                 ("2001:db8::/64", "ufw allow from 2001:db8::/64 to any port 22 proto tcp"),
                 ("0.0.0.0/0", "ufw allow 22/tcp comment 'SSH from management network'"),
                 ("::/0", "ufw allow 22/tcp comment 'SSH from management network'"))
        for cidr, rules in cases:
            result = self.shell(mocks + body, MGMT_SSH_CIDR=cidr, RULES=rules, STATUS="inactive")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("ENABLED", result.stdout)
        for cidr, rules in (("0.0.0.0/0", "ufw allow 443/tcp"),
                            ("192.0.2.0/24", "ufw allow from 198.51.100.0/24 to any port 22 proto tcp"),
                            ("192.0.2.0/24", "ufw allow from 192.0.2.0/24 to any port 220 proto tcp"),
                            ("192.0.2.0/24", "ufw allow from 192.0.2.0/24 to any port 22 proto udp"),
                            ("0.0.0.0/0", "")):
            result = self.shell(mocks + body, MGMT_SSH_CIDR=cidr, RULES=rules, STATUS="inactive")
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("ENABLED", result.stdout)
        active = self.shell(mocks + body, MGMT_SSH_CIDR="0.0.0.0/0", RULES="", STATUS="active")
        self.assertEqual(active.returncode, 0, active.stderr)
        self.assertNotIn("ENABLED", active.stdout)

    def test_documented_legacy_reset_is_bounded_and_backs_up(self) -> None:
        docs = (ROOT / "docs/central-caddy.md").read_text()
        body = 'config=/etc/crowdsec/config.yaml' + docs.split(
            'config=/etc/crowdsec/config.yaml', 1)[1].split('\n)\n```', 1)[0]
        config = self.work / "config.yaml"
        body = body.replace('/etc/crowdsec/config.yaml', str(config))
        mocks = 'systemctl() { printf "service %s\\n" "$*"; }\n'
        for text in ('    listen_uri: 0.0.0.0:8080\n',
                     '    listen_uri: 0.0.0.0:8080\n    listen_uri: 127.0.0.1:8080\n'):
            config.write_text(text)
            result = self.shell(mocks + body)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn('service', result.stdout)
            self.assertEqual(config.read_text(), text)
        original = ('api:\n  server:\n    listen_uri: 0.0.0.0:8080'
                    '  # managed by bootstrap/init.d/54-crowdsec - legacy\n'
                    'other: preserved\n')
        config.write_text(original)
        result = self.shell(mocks + body)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('    listen_uri: 127.0.0.1:8080\n', config.read_text())
        self.assertIn('other: preserved\n', config.read_text())
        backups = list(self.work.glob('config.yaml.before-lapi-reset.*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), original)

    def test_fail2ban_reloads_filter_only_change_and_stops_on_invalid(self) -> None:
        source = (ROOT / "init.d/53-fail2ban/run.sh").read_text()
        body = source.split("apt-get install -y fail2ban python3-systemd\n", 1)[1]
        mocks = (
            'MARKER="# Managed by bootstrap/init.d/53-fail2ban. Do not edit by hand."\n'
            'systemctl() { printf "systemctl %s\\n" "$*"; }\n'
            'fail2ban-client() { printf "client %s\\n" "$*"; '
            'if [[ "$1" == -t ]]; then return "${VALIDATION:-0}"; fi; }\n'
            'ufw() { printf "Status: active\\n"; }\n'
        )
        env = {"JAIL_LOCAL": str(self.work / "jail.local"), "FILTER_DIR": str(self.work)}
        self.assertEqual(self.shell(mocks + body, **env).returncode, 0)
        owned = self.work / "caddy-auth.conf"
        owned.write_text("# Managed by bootstrap/init.d/53-fail2ban. Do not edit by hand.\n")
        result = self.shell(mocks + body, **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("client reload", result.stdout)
        self.assertIn("client reload", self.shell(mocks + body, **env).stdout)
        invalid = self.shell(mocks + body, **env, VALIDATION="1")
        self.assertNotEqual(invalid.returncode, 0)
        self.assertNotIn("enable --now", invalid.stdout)
        self.assertNotIn("client reload", invalid.stdout)
        retry = self.shell(mocks + body, **env)
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertIn("client reload", retry.stdout)

    def test_crowdsec_validation_precedes_mocked_restart(self) -> None:
        config = self.work / "config.yaml"
        source = (ROOT / "init.d/54-crowdsec/run.sh").read_text()
        body = 'crowdsec -t -c "$CONFIG_YAML"\n' + source.split('crowdsec -t -c "$CONFIG_YAML"\n', 1)[1]
        mocks = (
            'cs_was_active=1\n'
            'crowdsec() { printf "validate\\n"; return "${VALIDATION:-0}"; }\n'
            'systemctl() { printf "systemctl %s\\n" "$*"; }\n'
            'cscli() { :; }\n'
            'configure_bouncer_ban_policy() { :; }\n'
            'verify_bouncer_ban_jumps() { :; }\n'
        )
        config.write_text("    listen_uri: 127.0.0.1:8080\n")
        result = self.shell(mocks + body, CONFIG_YAML=str(config))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(result.stdout.index("validate"), result.stdout.index("restart crowdsec"))
        invalid = self.shell(mocks + body, CONFIG_YAML=str(config), VALIDATION="1")
        self.assertNotEqual(invalid.returncode, 0)
        self.assertNotIn("systemctl", invalid.stdout)

    def test_lapi_guard_is_endpoint_and_interface_scoped(self) -> None:
        source = (ROOT / "init.d/54-crowdsec/run.sh").read_text()
        assignment = source.split('guard_text=', 1)[1].split('\nguard_candidate=', 1)[0]
        result = self.shell(
            'gateway=172.17.0.1\nedge_bridge=br-test\n'
            'edge_subnet=172.20.0.0/16\nguard_text=' + assignment
            + '\nprintf "%s\\n" "$guard_text"'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('iifname "br-test" ip saddr 172.20.0.0/16 accept', result.stdout)
        self.assertIn('ip daddr 172.17.0.1 tcp dport 8080 drop', result.stdout)
        self.assertNotIn('forward', result.stdout)
        self.assertNotIn('dnat', result.stdout)
        self.assertNotIn('redirect', result.stdout)

    def test_network_preflight_mapping_and_edge_validation(self) -> None:
        source = (ROOT / "init.d/54-crowdsec/run.sh").read_text()
        body = 'for cmd in ' + source.split('for cmd in ', 1)[1]
        body = body.split('install -d -m 0755 /etc/nftables.d', 1)[0]
        # Redirect daemon configuration to an offline fixture.
        daemon = self.work / "daemon.json"
        daemon.write_text("{}")
        body = body.replace("/etc/docker/daemon.json", str(daemon))
        mocks = (
            'command() { return 0; }\n'
            'ufw() { printf "Status: %s\\n" "${UFW_STATE:-active}"; }\n'
            'docker() { [[ "$1 $2" == "network inspect" ]] || return 99; '
            '[[ "${MISSING_EDGE:-0}" != 1 || "$3" != edge ]] || return 1; '
            'if [[ "$3" == bridge ]]; then printf "%s" "$BRIDGE"; '
            'else printf "%s" "$EDGE"; fi; }\n'
            'ip() { printf "    inet 172.17.0.1/16\\n"; }\n'
        )
        bridge = json.dumps([{"IPAM": {"Config": [{"Gateway": "172.17.0.1"}]}}])
        edge = {"Driver": "bridge", "Internal": False, "Id": "abcdef1234567890",
                "Options": {}, "IPAM": {"Config": [{"Subnet": "172.20.0.0/16"}]}}
        env = {"BRIDGE": bridge, "EDGE": json.dumps([edge])}
        good = self.shell(mocks + body, **env)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertNotEqual(self.shell(mocks + body, **env, MISSING_EDGE="1").returncode, 0)
        for value in ("0.0.0.0", "172.20.0.1", "192.0.2.1"):
            wrong = {**env, "BRIDGE": json.dumps([{"IPAM": {"Config": [{"Gateway": value}]}}])}
            self.assertNotEqual(self.shell(mocks + body, **wrong).returncode, 0)
        for configs in ([{"Gateway": "fd00::1"}],
                        [{"Gateway": "172.17.0.1"}, {"Gateway": "172.18.0.1"}]):
            wrong = {**env, "BRIDGE": json.dumps([{"IPAM": {"Config": configs}}])}
            self.assertNotEqual(self.shell(mocks + body, **wrong).returncode, 0)
        dual = {**env, "BRIDGE": json.dumps([{"IPAM": {"Config": [
            {"Gateway": "172.17.0.1"}, {"Gateway": "fd00::1"}]}}])}
        self.assertEqual(self.shell(mocks + body, **dual).returncode, 0)
        for override in ({"host-gateway-ip": "192.0.2.1"},
                         {"host-gateway-ips": ["172.17.0.1", "fd00::1"]}):
            daemon.write_text(json.dumps(override))
            self.assertNotEqual(self.shell(mocks + body, **env).returncode, 0)
        daemon.write_text('{"host-gateway-ips": ["172.17.0.1"]}')
        self.assertEqual(self.shell(mocks + body, **env).returncode, 0)
        self.assertNotEqual(self.shell(mocks + body, **env, UFW_STATE="inactive").returncode, 0)
        edge["Driver"] = "macvlan"
        self.assertNotEqual(self.shell(mocks + body, **{**env, "EDGE": json.dumps([edge])}).returncode, 0)

    def test_edge_owner_preserves_existing_and_validates(self) -> None:
        edge = {"Driver": "bridge", "Scope": "local", "Internal": False, "EnableIPv6": True,
                "Id": "abcdef1234567890", "Options": {},
                "IPAM": {"Config": [{"Subnet": "172.20.0.0/16", "Gateway": "172.20.0.1"},
                                    {"Subnet": "fd42:1724:0:1::/64", "Gateway": "fd42:1724:0:1::1"}]}}
        mocks = 'docker() { [[ "$1 $2" == "network inspect" ]] || return 99; printf "%s" "$EDGE"; }\n'
        body = section("50-docker", "edge network ownership")
        good = self.shell(mocks + body, EDGE=json.dumps([edge]))
        self.assertEqual(good.returncode, 0, good.stderr)
        ipv4_only = {**edge, "EnableIPv6": False}
        self.assertNotEqual(self.shell(mocks + body, EDGE=json.dumps([ipv4_only])).returncode, 0)
        for key, value in (("Driver", "overlay"), ("Internal", True), ("Scope", "swarm")):
            invalid = {**edge, key: value}
            self.assertNotEqual(self.shell(mocks + body, EDGE=json.dumps([invalid])).returncode, 0)
        edge["IPAM"]["Config"][0]["Gateway"] = "172.20.0.2"
        self.assertNotEqual(self.shell(mocks + body, EDGE=json.dumps([edge])).returncode, 0)
        edge["IPAM"]["Config"][0] = {"Subnet": "10.40.0.0/24", "Gateway": "10.40.0.1"}
        self.assertEqual(self.shell(mocks + body, EDGE=json.dumps([edge])).returncode, 0)
        edge["Options"] = {"com.docker.network.bridge.name": "invalid bridge"}
        self.assertNotEqual(self.shell(mocks + body, EDGE=json.dumps([edge])).returncode, 0)

    def test_edge_allocator_overlap_retry_and_failures(self) -> None:
        edge = json.dumps([{"Driver": "bridge", "Scope": "local", "Internal": False, "EnableIPv6": True,
                            "Id": "abcdef1234567890", "Options": {},
                            "IPAM": {"Config": [{"Subnet": "172.20.0.0/16", "Gateway": "172.20.0.1"},
                                                {"Subnet": "fd42:1724:0:1::/64", "Gateway": "fd42:1724:0:1::1"}]}}])
        state = self.work / "attempts"
        body = section("50-docker", "edge network ownership")
        mocks = (
            'inspects=0\ndocker() { if [[ "$2" == inspect ]]; then '
            'inspects=$((inspects+1)); [[ "$inspects" -gt 1 ]] || return 1; '
            'printf "%s" "$EDGE"; else '
            'printf "%s\\n" "$*" >> "$ATTEMPTS"; '
            'if [[ "$MODE" == overlap ]]; then printf "Pool overlaps"; return 1; fi; '
            'if [[ "$MODE" == fatal ]]; then printf "permission denied"; return 1; fi; '
            'if [[ ! -f "$ATTEMPTS.done" ]]; then touch "$ATTEMPTS.done"; printf "Pool overlaps"; return 1; fi; '
            'printf "created"; fi; }\n'
        )
        good = self.shell(mocks + body, EDGE=edge, ATTEMPTS=str(state), MODE="retry")
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(len(state.read_text().splitlines()), 2)
        for mode, count in (("overlap", 16), ("fatal", 1)):
            attempts = self.work / mode
            result = self.shell(mocks + body, EDGE=edge, ATTEMPTS=str(attempts), MODE=mode)
            self.assertNotEqual(result.returncode, 0)
            lines = attempts.read_text().splitlines()
            self.assertEqual(len(lines), count)
            self.assertEqual(len(set(lines)), count)

    def test_network_creation_owned_only_by_docker_step(self) -> None:
        docker = (ROOT / "init.d/50-docker/run.sh").read_text()
        self.assertLess(docker.index("systemctl enable --now docker"), docker.index("docker network create edge"))
        for step in ("54-crowdsec", "60-caddy"):
            source = (ROOT / "init.d" / step / "run.sh").read_text()
            self.assertNotIn("docker network create", source)
            self.assertIn("run root-tier 50-docker first", source)
        self.assertNotIn("CROWDSEC_LAPI_HOST_IPV4", (ROOT / "init.d/54-crowdsec/run.sh").read_text())

    def test_caddy_consumes_existing_edge_and_reserves_subnet_plus_two(self) -> None:
        source = (ROOT / "init.d/60-caddy/run.sh").read_text()
        body = source.split("# Step 4:", 1)[1].split("# Step 5:", 1)[0]
        body = 'docker network inspect edge' + body.split('docker network inspect edge', 1)[1]
        envfile = self.work / "infra.env"
        envfile.write_text("CADDY_EDGE_IPV4=obsolete\n")
        mocks = ('compose_changed=0\ndocker() { [[ "$1 $2 $3" == "network inspect edge" ]] || return 99; '
                 '[[ "${MISSING_EDGE:-0}" != 1 ]] || return 1; '
                 'printf \'[{"IPAM":{"Config":[{"Subnet":"10.40.0.0/24"}]}}]\'; }\n')
        result = self.shell(mocks + body, ENV_FILE=str(envfile), STACK_DIR=str(self.work))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(envfile.read_text(), "CADDY_EDGE_IPV4=10.40.0.2\n")
        self.assertTrue((self.work / ".compose-update-pending").is_file())
        self.assertNotEqual(self.shell(mocks + body, ENV_FILE=str(envfile),
                                      STACK_DIR=str(self.work), MISSING_EDGE="1").returncode, 0)

    def test_log_path_rejects_relative_and_multiline(self) -> None:
        script = f'. "{ROOT}/init.d/lib/caddy-log.sh"\nresolve_caddy_log result'
        for path in ("relative.log", "/log\nlabels:", "/log\r"):
            self.assertNotEqual(self.shell(script, CADDY_LOG_PATH=path).returncode, 0)


if __name__ == "__main__":
    unittest.main()
