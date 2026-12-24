"""Offline source-generated context checks, without executing the provisioner."""

import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


STEP = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("caddy_context", STEP / "context.py")
CONTEXT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONTEXT)


class ContextTests(unittest.TestCase):
    def test_host_wildcard_resolves_selected_config_and_validates(self) -> None:
        source = (STEP / "run.sh").read_text()
        start = source.index('wildcards="$(get_caddy_conf wildcards')
        body = source[start:source.index('if [[ -z "$wildcards" ]]', start)]
        library = STEP.parents[1] / "init.d/lib/conf.sh"
        scratch = Path(tempfile.mkdtemp(prefix="caddy-host-", dir="/tmp/kilo"))
        config = scratch / "selected.conf.yml"
        cases = [
            (None, "", "fixture-host", 0, "|runtime-host"),
            ("false", "dev host", "fixture-host", 0, "dev host|runtime-host"),
            ("true", "", "fixture-host", 0, "host|fixture-host"),
            ("true", "* dev", "fixture-host", 0, "* dev host|fixture-host"),
            ("true", "dev host", "fixture-host", 0, "dev host|fixture-host"),
            ("true", "", "", 1, "requires a valid host.hostname"),
            ("true", "", "bad.name", 1, "requires a valid host.hostname"),
            ("true", "", "123", 1, "requires a valid host.hostname"),
            ("yes", "", "fixture-host", 1, "must be true or false"),
        ]
        for enabled, labels, host, status, expected in cases:
            with self.subTest(enabled=enabled, labels=labels, host=host):
                text = f'host:\n  hostname: "{host}"\ncaddy:\n  wildcards: "{labels}"\n'
                if enabled is not None:
                    text += f"  host_wildcard: {enabled}\n"
                config.write_text(text)
                script = ('. "$1"\nload_conf\nhostname() { printf "%s" "$RUNTIME_HOST"; }\n'
                          + body + '\nprintf "%s|%s" "$wildcards" "$wildcard_hostname"')
                result = subprocess.run(
                    ["bash", "-c", "set -euo pipefail\n" + script, "bash", str(library)],
                    env={**os.environ, "BOOTSTRAP_CONFIG_FILE": str(config),
                         "RUNTIME_HOST": host if enabled == "true" else "runtime-host"},
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertIn(expected, result.stdout + result.stderr)
        self.assertIn('--wildcards "$wildcards"', source)
        self.assertIn('zone_fqdn="$wildcard_hostname.$base_domain"', source)
        config.write_text('host:\n  hostname: fixture-host\ncaddy:\n  host_wildcard: true\n')
        result = subprocess.run(
            ["bash", "-c", "set -euo pipefail\n" + script, "bash", str(library)],
            env={**os.environ, "BOOTSTRAP_CONFIG_FILE": str(config),
                 "RUNTIME_HOST": "different-host"},
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("01-hostname before 60-caddy", result.stderr)

    def test_access_walk_prints_automatic_host_delegation(self) -> None:
        scratch = Path(tempfile.mkdtemp(prefix="caddy-host-walk-", dir="/tmp/kilo"))
        config = scratch / "selected.conf.yml"
        source = (STEP.parents[1] / "user/init.d/30-scripts/scripts/bootstrap-access").read_text()
        start = source.index("stage_caddy_acmedns() {")
        body = source[start:source.index("stage_caddy() {", start)]
        for labels in ("", "dev", "host", "dev host", "*"):
            with self.subTest(labels=labels):
                config.write_text('host:\n  hostname: fixture-host\ncaddy:\n'
                                  f'  host_wildcard: true\n  wildcards: "{labels}"\n'
                                  '  base_domain: example.invalid\n')
                script = ('. "$1"\nload_conf\nlog() { :; }\n'
                          'hostname() { printf different-host; }\n' + body
                          + '\nstage_caddy_acmedns\n')
                result = subprocess.run(
                    ["bash", "-c", "set -euo pipefail\n" + script, "bash",
                     str(STEP.parents[1] / "init.d/lib/conf.sh")],
                    env={**os.environ, "BOOTSTRAP_CONFIG_FILE": str(config),
                         "ACMEDNS_JSON": str(scratch / "missing.json"),
                         "ACMEDNS_REGISTER": "/usr/bin/true"},
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.count("_acme-challenge.fixture-host.example.invalid"), 1)
                self.assertIn("covers fixture-host.example.invalid and *.fixture-host.example.invalid", result.stdout)
                self.assertNotIn("different-host", result.stdout)

    def test_host_zone_addresses_cover_apex_only_when_enabled(self) -> None:
        source = (STEP / "run.sh").read_text()
        start = source.index('      site_addresses="*.$zone_fqdn"')
        body = source[start:source.index('      # shellcheck', start)]
        for label, enabled, expected in (
            ("host", "true", "fixture.example.invalid, *.fixture.example.invalid"),
            ("host", "false", "*.fixture.example.invalid"),
            ("dev", "true", "*.fixture.example.invalid"),
        ):
            with self.subTest(label=label, enabled=enabled):
                result = subprocess.run(
                    ["bash", "-c", 'set -euo pipefail\n' + body
                     + 'printf "%s" "$site_addresses"'],
                    env={**os.environ, "label": label, "host_wildcard": enabled,
                         "zone_fqdn": "fixture.example.invalid"},
                    capture_output=True, text=True, check=True,
                )
                self.assertEqual(result.stdout, expected)
        self.assertIn('readiness_hosts+=("$zone_fqdn")', source)

    def test_ipv6_tcp_readiness_uses_supported_command_and_propagates_failure(self) -> None:
        source = (STEP / "run.sh").read_text()
        start = source.index("  curl -6 -sS --noproxy")
        probe = source[start:source.index('  if [[ -n "$wildcards" ]]', start)]
        probe = probe.splitlines()[1]
        # Parse curl options with the real CLI, but never perform a transfer.
        # Mock only the TCP open; execute the real timeout on a harmless command.
        mocks = r'''
curl() { command curl -q "$@" --help >/dev/null; }
timeout() {
  [[ "$#" -eq 4 && "$1" == 5 && "$2" == bash && "$3" == -c &&
     "$4" == ':</dev/tcp/::1/443' ]] || return 99
  command timeout "$1" bash -c 'exit "$PROBE_STATUS"'
}
'''
        for status in (0, 1, 124):
            with self.subTest(status=status):
                result = subprocess.run(
                    ["bash", "-c", "set -euo pipefail\n" + mocks + probe],
                    env={**os.environ, "PROBE_STATUS": str(status)},
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, status, result.stderr)
        legacy = subprocess.run(
            ["bash", "-c", mocks +
             "curl -6 -sS --noproxy '*' --max-time 5 --connect-only 'http://[::1]:443/'"],
            capture_output=True, text=True, timeout=10,
        )
        self.assertNotEqual(legacy.returncode, 0)
        self.assertIn("--connect-only", legacy.stderr)

    def test_linux_discovery_retains_portal_and_wildcard_configuration(self) -> None:
        result = CONTEXT.discovery(Path("/fixture/home"), True, "fixture-host",
                                   "example.invalid", "image", "* dev host")
        self.assertEqual(result["base_domain"], "example.invalid")
        self.assertEqual(result["portal_mode"], "image")
        self.assertEqual(result["wildcards"], ["*", "dev", "host"])
        self.assertTrue(result["status"]["ready"])

    def test_single_host_compose_and_privilege_split(self) -> None:
        compose = (STEP / "stack/compose.yaml").read_text()
        self.assertIn("name: infra", compose)
        self.assertIn("context: ./caddy", compose)
        self.assertIn("./www:/srv/www:ro", compose)
        self.assertEqual((STEP / "stack/.dockerignore").read_text().splitlines()[1:],
                         ["**", "!Dockerfile"])
        source = (STEP / "run.sh").read_text()
        self.assertIn('"/opt/infra/compose.yaml"', source)
        self.assertIn("require_deploy_user", source)
        self.assertIn("-aG admins,docker", source)
        self.assertIn("-m 2770", source)
        self.assertIn('chmod 0660 "$STACK_DIR/.routes.lock"', source)
        self.assertNotIn("sudo -n cscli", source)

    def test_log_resolver_defaults_to_infra_without_user_or_legacy_context(self) -> None:
        library = STEP.parents[1] / "init.d/lib/caddy-log.sh"
        result = subprocess.run(["bash", "-c", '. "$1"; unset CADDY_LOG_PATH; '
                                 'resolve_caddy_log result; printf "%s" "$result"',
                                 "bash", str(library)], check=True, capture_output=True, text=True)
        self.assertEqual(result.stdout, "/opt/infra/caddy/logs/access.log")

    def test_discovery_is_value_free_and_relocatable(self) -> None:
        result = CONTEXT.discovery(Path("/fixture/home"), False, "fixture-host")
        self.assertEqual(result["registration"]["cli"], "/usr/local/bin/caddy-route")
        self.assertEqual(result["static_assets"]["host_path"], "/opt/infra/www")
        self.assertEqual(result["static_assets"]["container_mount"], "/srv/www")
        self.assertFalse(result["status"]["running"])

    def test_shared_credential_replacement_keeps_group_access(self) -> None:
        scratch = Path.home() / ".tmpdir"
        scratch.mkdir(mode=0o700, exist_ok=True)
        home = Path(tempfile.mkdtemp(prefix="caddy-credentials-", dir=scratch))
        target = home / ".env"
        target.write_text("PRESERVED=fixture\nCROWDSEC_BOUNCER_KEY=old\n")
        helper = STEP.parents[1] / "user/init.d/30-scripts/scripts/lib/access-common.sh"
        subprocess.run(["bash", "-c", '. "$1"; write_env_value "$2" CROWDSEC_BOUNCER_KEY '
                        'fixture-key 0660', "bash", str(helper), str(target)],
                       check=True, capture_output=True)
        self.assertEqual(target.stat().st_mode & 0o777, 0o660)
        self.assertIn("PRESERVED=fixture", target.read_text())
        self.assertIn("CROWDSEC_BOUNCER_KEY=fixture-key", target.read_text())

    def test_acme_email_rendering_uses_selected_conf_not_environment_file(self) -> None:
        scratch = Path(tempfile.mkdtemp(prefix="caddy-email-", dir="/tmp/kilo"))
        config = scratch / "selected.conf.yml"
        envfile = scratch / "infra.env"
        original = "ACME_EMAIL=legacy@example.invalid\nCROWDSEC_BOUNCER_KEY=\nCROWDSEC_API_URL=\n"
        envfile.write_text(original)
        source = (STEP / "run.sh").read_text()
        start = source.index('ACME_EMAIL="$(get_caddy_conf')
        body = source[start:source.index('if [[ ! -f "$STACK_DIR/Caddyfile"', start)]
        script = '. "$1"\nload_conf\n' + body + '\nprintf "%s\\n" "$rendered"\n'
        library = STEP.parents[1] / "init.d/lib/conf.sh"
        for value, expected in ((None, None), ('""', None),
                                ('"operator@example.invalid"', "operator@example.invalid"),
                                ('operator+certs@example.invalid', "operator+certs@example.invalid")):
            with self.subTest(value=value):
                text = 'caddy:\n  wildcards: "dev host"\n'
                if value is not None:
                    text += f"  acme_email: {value}\n"
                config.write_text(text)
                results = [subprocess.run(
                    ["bash", "-c", "set -euo pipefail\n" + script, "bash", str(library)],
                    capture_output=True, text=True, check=False,
                    env={**os.environ, "BOOTSTRAP_CONFIG_FILE": str(config),
                         "ACME_EMAIL": "environment@example.invalid",
                         "ENV_FILE": str(envfile), "SRC_DIR": str(STEP / "stack")},
                ) for _ in range(2)]
                for result in results:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertNotIn("legacy@example.invalid", result.stdout)
                    self.assertNotIn("environment@example.invalid", result.stdout)
                    self.assertNotIn("cert issuance will fail", result.stdout)
                    if expected:
                        self.assertIn(f"\temail {expected}\n", result.stdout)
                    else:
                        self.assertNotRegex(result.stdout, r"(?m)^\s*email\s")
                        self.assertIn("ACME contact email is optional", result.stdout)
                self.assertEqual(results[0].stdout, results[1].stdout)
                self.assertEqual(envfile.read_text(), original)
        self.assertNotIn("ACME_EMAIL=", (STEP / "stack/.env.example").read_text())

    def test_access_walk_checks_config_without_prompt_or_env_write(self) -> None:
        scratch = Path(tempfile.mkdtemp(prefix="caddy-email-walk-", dir="/tmp/kilo"))
        config = scratch / "selected.conf.yml"
        envfile = scratch / "infra.env"
        envfile.write_text("ACME_EMAIL=legacy@example.invalid\n")
        source = (STEP.parents[1] / "user/init.d/30-scripts/scripts/bootstrap-access").read_text()
        start = source.index("stage_caddy_acme_email() {")
        body = source[start:source.index("stage_caddy_acmedns() {", start)]
        self.assertNotIn("read -", body)
        self.assertNotIn("write_env_value", body)
        script = ('. "$1"\nload_conf\nok() { printf "ok %s\\n" "$*"; }\n'
                  'warn() { printf "warn %s\\n" "$*"; }\n'
                  + body + '\nstage_caddy_acme_email\n')
        for value in ('""', '"operator@example.invalid"'):
            config.write_text(f"caddy:\n  acme_email: {value}\n")
            result = subprocess.run(
                ["bash", "-c", "set -euo pipefail\n" + script, "bash",
                 str(STEP.parents[1] / "init.d/lib/conf.sh")],
                capture_output=True, text=True, check=False,
                env={**os.environ, "BOOTSTRAP_CONFIG_FILE": str(config),
                     "CONFIG_FILE": str(config), "CADDY_ENV": str(envfile)},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("cert issuance will fail", result.stdout + result.stderr)
            self.assertIn("optional" if value == '\"\"' else "configured", result.stdout)
            self.assertEqual(envfile.read_text(), "ACME_EMAIL=legacy@example.invalid\n")

    def test_discovery_contract(self) -> None:
        result = CONTEXT.discovery(Path("/fixture/home"), False, "fixture-host")
        self.assertEqual(result["version"], 2)
        self.assertEqual(result["documentation"]["path"],
                          "/opt/infra/caddy/docs/central-caddy.md")
        self.assertFalse(result["status"]["running"])
        self.assertIn("register_private", result["registration"]["commands"])
        self.assertEqual(result["registration"]["commands"]["topology"],
                         "caddy-route topology --json")
        self.assertEqual(result["firewall"]["source_step"], "init.d/62-firewall-rule")
        self.assertNotIn("token", str(result).lower())

    def test_provisioning_ships_authoritative_docs_without_execution(self) -> None:
        source = (STEP / "run.sh").read_text()
        for name in ("central-caddy.md", "private-dev-routing.md",
                     "private-dev-routing-acceptance.md"):
            authoritative = STEP.parents[1] / "docs" / name
            self.assertTrue(authoritative.is_file(), authoritative)
        self.assertIn('"$STACK_DIR/bin/caddy_route.py"', source)
        self.assertIn("CADDY_ROUTE_LOCK_FD", source)
        self.assertNotIn('--install --source-root', source)
        self.assertNotIn('$HOME', source.split('STACK_DIR=')[1])

    def test_offline_generated_context_matches_sources_and_preserves_extras(self) -> None:
        scratch = Path.home() / ".tmpdir"
        scratch.mkdir(mode=0o700, exist_ok=True)
        home = Path(tempfile.mkdtemp(prefix="caddy-context-", dir=scratch))
        extra = home / ".kilo/skills/central-caddy/user-extra.txt"
        extra.parent.mkdir(parents=True)
        extra.write_text("preserve user-owned context")
        CONTEXT.install_context(STEP.parents[1], home)
        CONTEXT.install_context(STEP.parents[1], home)
        for name in CONTEXT.DOCUMENTS:
            self.assertEqual((home / ".local/share/bootstrap/caddy/docs" / name).read_bytes(),
                              (STEP.parents[1] / "docs" / name).read_bytes())
        self.assertEqual((home / ".local/share/bootstrap/caddy/docs/firewall-operations.md").read_bytes(),
                          (STEP.parents[1] / "init.d/62-firewall-rule/OPERATIONS.md").read_bytes())
        for name in ("central-caddy", "firewall-rule"):
            self.assertEqual((home / ".kilo/skills" / name / "SKILL.md").read_bytes(),
                              (STEP.parents[1] / "user/init.d/60-caddy-context/kilo/skills" / name / "SKILL.md").read_bytes())
        self.assertEqual(extra.read_text(), "preserve user-owned context")


if __name__ == "__main__":
    unittest.main()
