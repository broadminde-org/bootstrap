"""Offline acceptance checks: all Docker/service/firewall commands are mocked."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class LapiOperatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.work = Path(tempfile.mkdtemp(prefix="lapi-operator-", dir="/tmp/kilo"))
        self.log = self.work / "calls.log"
        self.source = (ROOT / "tests/operator_lapi_probes.sh").read_text()
        self.guard = '''table inet bootstrap_crowdsec {
chain input {
 type filter hook input priority filter - 10; policy accept;
 iifname "wt0" counter packets 10 bytes 100 accept
 ip daddr 172.17.0.1 tcp dport 8080 iifname "lo" accept
 ip daddr 172.17.0.1 tcp dport 8080 iifname "br-abcdef123456" ip saddr 172.24.0.0/16 accept
 ip daddr 172.17.0.1 tcp dport 8080 drop
}
}'''

    def run_fixture(self, **overrides: str) -> subprocess.CompletedProcess[str]:
        self.log.write_text("")
        env = {**os.environ, "CALL_LOG": str(self.log), "MOCK_UID": "0",
               "BRIDGE": json.dumps([{"IPAM": {"Config": [{"Gateway": "172.17.0.1"}]}}]),
               "EDGE": json.dumps([{"Driver": "bridge", "Scope": "local", "Internal": False,
                                    "Id": "abcdef1234567890", "Options": {},
                                    "IPAM": {"Config": [{"Subnet": "172.24.0.0/16"}]}}]),
               "CADDY": json.dumps({"edge": {"IPAddress": "172.24.0.2"}}),
               "MAPPING": "172.17.0.1 host.docker.internal",
               "LISTENERS": "LISTEN 0 4096 172.17.0.1:8080 0.0.0.0:*",
               "GUARD": self.guard, "UFW_STATUS": "Status: active",
               "HOST_CODE": "200", "EDGE_CODE": "200", "NEGATIVE_CODE": "000",
               "NEGATIVE_EXIT": "28", **overrides}
        env.pop("LAPI_PROBE_IMAGE", None)
        mocks = r'''
id() { printf '%s\n' "$MOCK_UID"; }
systemctl() {
  printf 'systemctl %s\n' "$*" >> "$CALL_LOG"
  [[ "$*" != *"${FAILED_SERVICE:-no-such-service}"* ]]
}
ss() { printf '%s\n' "$LISTENERS"; }
nft() { printf 'nft %s\n' "$*" >> "$CALL_LOG"; printf '%s\n' "$GUARD"; }
ufw() { printf 'ufw %s\n' "$*" >> "$CALL_LOG"; printf '%s\n' "$UFW_STATUS"; }
curl() { printf 'host-probe %s\n' "$*" >> "$CALL_LOG"; printf '%s' "$HOST_CODE"; }
docker() {
  printf 'docker %s\n' "$*" >> "$CALL_LOG"
  case "$1 $2" in
    'image inspect')
      [[ "${IMAGE_MISSING:-0}" == 0 ]] || return 125
      printf 'sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' ;;
    'network inspect') if [[ "$3" == bridge ]]; then printf '%s' "$BRIDGE"; else printf '%s' "$EDGE"; fi ;;
    'inspect caddy') printf '%s' "$CADDY" ;;
    'exec caddy')
      if [[ "$3" == awk ]]; then awk "$4" <<< "$MAPPING"; else
        [[ "${BOUNCER_FAILED:-0}" == 0 ]] || return 1
      fi ;;
    'container inspect') [[ "${LEFTOVER:-0}" == 1 ]] || return 1 ;;
    'rm -f') [[ "${CLEANUP_FAILED:-0}" == 0 ]] || return 1 ;;
    'run --rm')
      if [[ "$*" == *'--network bridge'* ]]; then
        printf '%s' "$NEGATIVE_CODE"; return "$NEGATIVE_EXIT"
      else printf '%s' "$EDGE_CODE"; fi ;;
    *) return 99 ;;
  esac
}
'''
        return subprocess.run(["bash", "-c", mocks + self.source], env=env,
                              capture_output=True, text=True, check=False)

    def test_success_and_cleanup_do_not_repair_live_state(self) -> None:
        result = self.run_fixture(LEFTOVER="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Host HTTP 200", result.stdout)
        self.assertIn("Edge HTTP 200", result.stdout)
        self.assertIn("Default-bridge HTTP 000; curl exit 28", result.stdout)
        self.assertIn("PASS: host and edge reachable", result.stdout)
        calls = self.log.read_text()
        self.assertIn("image inspect --format {{.Id}} curlimages/curl:latest", calls)
        self.assertIn("--pull=never", calls)
        self.assertIn("docker rm -f lapi-probe-", calls)
        self.assertIn("crowdsec health", calls)
        self.assertIn("crowdsec ping", calls)
        for forbidden in ("systemctl restart", "systemctl reload", "ufw reload", "nft --file",
                          "docker pull", "decisions add", "route register"):
            self.assertNotIn(forbidden, calls)

    def test_negative_probe_requires_timeout_not_transport_or_docker_error(self) -> None:
        for exit_code, http_code in (("0", "200"), ("7", "000"), ("125", "000"), ("28", "200")):
            with self.subTest(exit_code=exit_code, http_code=http_code):
                result = self.run_fixture(NEGATIVE_EXIT=exit_code, NEGATIVE_CODE=http_code)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("PASS:", result.stdout)

    def test_dual_stack_duplicate_hosts_and_exact_alias_selection(self) -> None:
        mapping = ("fd00:db8::1 host.docker.internal\n"
                   "172.17.0.1 host.docker.internal host.docker.internal\n"
                   "172.17.0.1 host.docker.internal\n"
                   "172.99.0.1 unrelated # host.docker.internal\n"
                   "172.98.0.1 host.docker.internal.invalid\n")
        result = self.run_fixture(MAPPING=mapping)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Caddy injected host.docker.internal IPv4: 172.17.0.1", result.stdout)
        self.assertNotIn("getent hosts", self.log.read_text())

    def test_missing_wrong_or_conflicting_injected_ipv4_fails_with_diagnostics(self) -> None:
        for mapping in ("fd00:db8::1 host.docker.internal", "172.24.0.1 host.docker.internal",
                        "172.17.0.1 host.docker.internal\n172.24.0.1 host.docker.internal"):
            result = self.run_fixture(MAPPING=mapping)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Default bridge IPv4 gateway: 172.17.0.1", result.stdout)
            self.assertIn("Caddy injected host.docker.internal IPv4:", result.stdout)
            self.assertNotIn("host-probe", self.log.read_text())
            self.assertNotIn("PASS:", result.stdout)

    def test_positive_probes_require_healthy_http_response(self) -> None:
        for key in ("HOST_CODE", "EDGE_CODE"):
            result = self.run_fixture(**{key: "404"})
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("PASS:", result.stdout)

    def test_bad_topology_listener_guard_or_service_fails_before_probes(self) -> None:
        cases = ({"FAILED_SERVICE": "crowdsec-firewall-bouncer"},
                 {"UFW_STATUS": "Status: inactive"},
                 {"MAPPING": "172.24.0.1 host.docker.internal"},
                 {"CADDY": json.dumps({"edge": {"IPAddress": "172.24.0.3"}})},
                 {"CADDY": json.dumps({"edge": {"IPAddress": "172.24.0.2"}, "bridge": {}})},
                 {"LISTENERS": "LISTEN 0 4096 0.0.0.0:8080 0.0.0.0:*"},
                 {"GUARD": self.guard.replace(" ip daddr 172.17.0.1 tcp dport 8080 drop", "")},
                 {"GUARD": self.guard.replace(" type filter hook input priority filter - 10; policy accept;", "")},
                 {"BRIDGE": json.dumps([{"IPAM": {"Config": [{"Gateway": "172.17.0.1"},
                                                                {"Gateway": "172.18.0.1"}]}}])})
        for case in cases:
            with self.subTest(case=case):
                result = self.run_fixture(**case)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("host-probe", self.log.read_text())
                self.assertNotIn("PASS:", result.stdout)

    def test_bouncer_or_cleanup_failure_does_not_report_pass(self) -> None:
        for case in ({"BOUNCER_FAILED": "1"}, {"LEFTOVER": "1", "CLEANUP_FAILED": "1"}):
            result = self.run_fixture(**case)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("PASS:", result.stdout)

    def test_nonroot_or_missing_image_stops_before_live_inspection(self) -> None:
        for case in ({"MOCK_UID": "1000"}, {"IMAGE_MISSING": "1"}):
            result = self.run_fixture(**case)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("systemctl", self.log.read_text())
            self.assertNotIn("PASS:", result.stdout)


if __name__ == "__main__":
    unittest.main()
