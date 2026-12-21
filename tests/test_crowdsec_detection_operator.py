"""Offline operator-test orchestration checks; privileged commands are mocked."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DetectionOperatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.work = Path(tempfile.mkdtemp(prefix="detection-operator-", dir="/tmp/kilo"))
        self.config = self.work / "etc/crowdsec"
        self.parser = self.config / "parsers/s02-enrich/whitelists.yaml"
        self.parser.parent.mkdir(parents=True)
        self.original = self.config / "hub/whitelists.yaml"
        self.original.parent.mkdir()
        self.original.write_text('name: crowdsecurity/whitelists\nwhitelist:\n  cidr:\n    - "172.16.0.0/12"\n')
        self.parser.symlink_to("../../hub/whitelists.yaml")
        infra = self.work / "infra"
        infra.mkdir()
        self.source = (ROOT / "tests/operator_crowdsec_detection.sh").read_text().replace(
            "/etc/crowdsec", str(self.config)
        ).replace("/opt/infra/caddy", str(infra))
        self.log = self.work / "calls.log"

    def run_fixture(self, mode: str) -> subprocess.CompletedProcess[str]:
        mocks = r'''
id() { printf '%s\n' "${MOCK_UID:-0}"; }
sleep() { :; }
sha256sum() {
  if [[ "$1" == */whitelists.yaml ]]; then
    printf '940322deea257698388981529bbd59a62dc963e4dd489db44fccbfd127903a5d  %s\n' "$1"
  else
    printf '37ae1c9aded8bf4a198aba5d38a4d651831c2b4dfe3e8a50efd13d2f2d78209e  %s\n' "$1"
  fi
}
docker() {
  printf 'docker %s\n' "$*" >> "$CALL_LOG"
  case "$1" in
    inspect) if [[ "$2" == caddy ]]; then printf '172.24.0.2'; else printf '172.24.0.3'; fi ;;
    exec) if [[ "$3" == curl ]]; then printf '200'; else printf '15 mocked distinct probes\n'; fi ;;
    run) printf 'mock-container\n' ;;
  esac
  return 0
}
caddy-route() { printf 'route %s\n' "$*" >> "$CALL_LOG"; }
systemctl() { printf 'systemctl %s\n' "$*" >> "$CALL_LOG"; }
crowdsec() {
  printf 'validate\n' >> "$CALL_LOG"
  if [[ "$MODE" == validation ]] && grep -q '^filter:' "$parser"; then return 1; fi
  return 0
}
cscli() {
  printf 'cscli %s\n' "$*" >> "$CALL_LOG"
  if [[ "$1 $2" == 'decisions list' ]]; then printf '[]'; fi
  if [[ "$1 $2" == 'alerts list' ]]; then
    if [[ "$MODE" == missing ]]; then printf '[]'; else
      printf '[{"id":1,"kind":"crowdsec","scenario":"crowdsecurity/http-probing","source":{"ip":"172.24.0.3"},"events_count":11,"simulated":false,"events":[{"meta":[{"key":"target_fqdn","value":"%s"}]}],"decisions":[{"origin":"crowdsec","value":"172.24.0.3","type":"ban","simulated":false}]}]' "$host"
    fi
  fi
  if [[ "$MODE" == cleanup && "$1 $2" == 'decisions delete' ]]; then return 1; fi
}
'''
        return subprocess.run(
            ["bash", "-c", mocks + "\n" + self.source], capture_output=True,
            text=True, check=False,
            env={**os.environ, "MODE": mode, "CALL_LOG": str(self.log),
                 "LAPI_PROBE_IMAGE": "fixture-image", "MOCK_UID": "1000" if mode == "nonroot" else "0"},
        )

    def assert_restored(self) -> None:
        self.assertTrue(self.parser.is_symlink())
        self.assertEqual(os.readlink(self.parser), "../../hub/whitelists.yaml")
        self.assertNotIn("filter:", self.original.read_text())
        calls = self.log.read_text()
        self.assertIn("--origin crowdsec --scenario crowdsecurity/http-probing", calls)
        self.assertIn("route deregister cs-detection-", calls)
        self.assertIn("docker rm -f cs-detection-", calls)

    def test_automatic_detection_and_cleanup(self) -> None:
        result = self.run_fixture("success")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PASS: live Caddy requests", result.stdout)
        self.assert_restored()
        calls = self.log.read_text()
        self.assertNotIn("decisions add", calls)
        self.assertIn("--kind crowdsec --since 10m", calls)

    def test_missing_detection_fails_and_restores(self) -> None:
        result = self.run_fixture("missing")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no matching automatic alert", result.stderr)
        self.assert_restored()

    def test_invalid_candidate_fails_and_restores(self) -> None:
        result = self.run_fixture("validation")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("15 mocked distinct probes", result.stdout)
        self.assert_restored()

    def test_failed_decision_cleanup_retains_client_reservation(self) -> None:
        result = self.run_fixture("cleanup")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cleanup incomplete", result.stderr)
        self.assertTrue(self.parser.is_symlink())
        self.assertNotIn("docker rm -f", self.log.read_text())

    def test_nonroot_refused_before_privileged_commands(self) -> None:
        result = self.run_fixture("nonroot")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("existing operator root shell", result.stderr)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
