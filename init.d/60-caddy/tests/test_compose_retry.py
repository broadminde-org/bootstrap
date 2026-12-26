"""Exercise source-owned retry paths offline, never invoking Docker/provisioning."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / "run.sh").read_text()


def section(start: str, end: str) -> str:
    return SOURCE[SOURCE.index(start):SOURCE.index(end, SOURCE.index(start))]


class ComposeRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = Path.home() / ".tmpdir"
        scratch.mkdir(mode=0o700, exist_ok=True)
        self.home = Path(tempfile.mkdtemp(prefix="caddy-compose-retry-", dir=scratch))
        (self.home / "bin").mkdir()
        route = self.home / "bin/caddy-route"
        route.write_text('#!/usr/bin/env bash\nprintf "route %s\\n" "$*" >> "$STACK_DIR/calls"\n')
        route.chmod(0o700)
        (self.home / "source.yaml").write_text("new service\n")
        (self.home / "compose.yaml").write_text("old service\n")
        (self.home / "Caddyfile").write_text("fixture config\n")
        (self.home / ".env").write_text(
            "CROWDSEC_BOUNCER_KEY=\nCADDY_EDGE_IPV4=old\n"
        )

    @property
    def pending(self) -> Path:
        return self.home / ".compose-update-pending"

    def run_source(self, change: str = "", *, running: bool = True,
                   failure: str = "", private: bool = False) -> subprocess.CompletedProcess:
        initialization = section("image_changed=0", "# Keep main's single version")
        sync = section("sync_file() {", 'mkdir -p "$STACK_DIR/bin"')
        refusal = section("# Private-state recreation", 'if [[ -z "$wildcards" ]]')
        application = SOURCE[SOURCE.index("wait_healthy() {"):]
        mocks = r'''
export STACK_DIR
ENV_FILE="$STACK_DIR/.env"
wildcards=""; CROWDSEC_BOUNCER_KEY=""
cap_enabled() { return 0; }
cscli() { printf 'fixture-key'; }
install() {
  [[ -e "$STACK_DIR/.compose-update-pending" ]] || return 91
  command install -m "$4" "$5" "$6"
}
sed() {
  [[ -e "$STACK_DIR/.compose-update-pending" ]] || return 92
  command sed "$@"
}
compose() {
  printf 'compose %s\n' "$*" >> "$STACK_DIR/calls"
  [[ "$FAILURE" != apply ]]
}
docker() {
  case "$1" in
    ps) [[ "$RUNNING" == 1 ]] && printf 'fixture-container\n'; return 0 ;;
    inspect) printf 'healthy\n' ;;
    exec) [[ "$FAILURE" != postcondition ]] ;;
    *) return 93 ;;
  esac
}
jq() { [[ "$PRIVATE" == 0 ]]; }
curl() { return 0; }
timeout() { return 0; }
ss() { return 0; }
central_json() { return 0; }
'''
        return subprocess.run(
            ["bash", "-c", "set -euo pipefail\n" + mocks + initialization
             + sync + change + "\n" + refusal + application],
            env={**os.environ, "STACK_DIR": str(self.home),
                 "RUNNING": str(int(running)), "FAILURE": failure,
                 "PRIVATE": str(int(private))},
            capture_output=True, text=True, timeout=10,
        )

    def assert_retry(self, change: str) -> None:
        failed = self.run_source(change, failure="apply")
        self.assertNotEqual(failed.returncode, 0, failed.stdout + failed.stderr)
        self.assertTrue(self.pending.exists())
        retried = self.run_source(change)
        self.assertEqual(retried.returncode, 0, retried.stdout + retried.stderr)
        self.assertFalse(self.pending.exists())
        calls = (self.home / "calls").read_text()
        self.assertEqual(calls.count("compose up -d --no-build caddy"), 2)
        self.assertNotIn("compose build caddy", calls)
        unchanged = self.run_source(change)
        self.assertEqual(unchanged.returncode, 0, unchanged.stderr)
        self.assertEqual((self.home / "calls").read_text().count("compose up"), 2)

    def test_provision_admission_has_no_strict_reconcile_prerequisite(self) -> None:
        admission = section('provision_active=0', 'ACME_EMAIL=')
        self.assertIn('"$STACK_DIR/bin/caddy-route" begin-provision', admission)
        self.assertNotIn('"$STACK_DIR/bin/caddy-route" reconcile', admission)

    def test_compose_write_failure_then_identical_retry_and_noop(self) -> None:
        self.assert_retry(
            'sync_file "$STACK_DIR/source.yaml" "$STACK_DIR/compose.yaml" '
            '0644 compose_changed\n'
        )

    def test_edge_env_only_failure_then_identical_retry(self) -> None:
        self.assert_retry(
            'caddy_edge_ipv4=fixture-address\n'
            + section('if ! grep -qxF "CADDY_EDGE_IPV4=',
                      "# ---------------------------------------------------------------------------\n# Step 5:")
        )

    def test_bouncer_env_only_failure_then_identical_retry(self) -> None:
        self.assert_retry(section("if cap_enabled public; then",
                                  "# ---------------------------------------------------------------------------\n# Step 3:"))

    def test_postcondition_failure_retains_pending(self) -> None:
        self.pending.touch()
        failed = self.run_source(failure="postcondition")
        self.assertNotEqual(failed.returncode, 0)
        self.assertTrue(self.pending.exists())
        self.assertEqual(self.run_source().returncode, 0)
        self.assertFalse(self.pending.exists())

    def test_postcondition_streams_current_host_caddyfile(self) -> None:
        (self.home / "Caddyfile").write_text("current host config\n")
        validation = section("  # Validate the actual host snapshot",
                             "  # CrowdSec bouncer link")
        mocks = r'''
docker() {
  [[ "$#" -eq 9 && "$1" == exec && "$2" == -i && "$3" == caddy &&
     "$4" == caddy && "$5" == adapt && "$6" == --config && "$7" == - &&
     "$8" == --adapter && "$9" == caddyfile ]] || return 91
  local adapted
  adapted="$(cat)"
  [[ "$adapted" == "current host config" ]]
}
'''
        result = subprocess.run(
            ["bash", "-c", "set -euo pipefail\n" + mocks + validation],
            env={**os.environ, "STACK_DIR": str(self.home)},
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS: Caddyfile adapts", result.stdout)

    def test_private_and_corrupt_refusal_retains_pending(self) -> None:
        for manifest in ('{"entries":{"app":{"intent":"private"}}}', 'corrupt'):
            with self.subTest(manifest=manifest):
                (self.home / ".route-state.json").write_text(manifest)
                self.pending.touch()
                refused = self.run_source(private=True)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("prevents automatic Caddy recreation", refused.stderr)
                self.assertTrue(self.pending.exists())
                self.assertFalse((self.home / "calls").exists())

    def test_fresh_stopped_stack_retains_pending_until_running_retry(self) -> None:
        change = ('sync_file "$STACK_DIR/source.yaml" "$STACK_DIR/compose.yaml" '
                  '0644 compose_changed\n')
        for _ in range(2):
            stopped = self.run_source(change, running=False)
            self.assertEqual(stopped.returncode, 0, stopped.stderr)
            self.assertTrue(self.pending.exists())
            self.assertFalse((self.home / "calls").exists())
        self.assertEqual(self.run_source(change).returncode, 0)
        self.assertFalse(self.pending.exists())

    def test_initialized_stopped_preflight_preserves_pending_and_files(self) -> None:
        self.pending.touch()
        (self.home / ".route-state.json").write_text('{"entries":{}}')
        preflight = section("# BEGIN registry preflight", "# END registry preflight")
        result = subprocess.run(
            ["bash", "-c", 'set -euo pipefail\ndocker() { return 0; }\n'
             + preflight], env={**os.environ, "STACK_DIR": str(self.home)},
            capture_output=True, text=True, timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("stopped Caddy registry", result.stderr)
        self.assertTrue(self.pending.exists())
        self.assertEqual((self.home / "compose.yaml").read_text(), "old service\n")

    def test_image_cleanup_uses_resolved_volume_without_service_network(self) -> None:
        cleanup = section('  cleanup_spec=', '  rm -f "$STACK_DIR/.last-pushed.sha256"')
        config = {"services": {"caddy": {
            "image": "fixture-caddy:local", "volumes": [
                {"type": "volume", "source": "config", "target": "/config"}],
            "networks": {"edge": {"ipv4_address": "172.20.0.2"}}}},
            "volumes": {"config": {"name": "custom_config_volume"}}}
        mocks = r'''
compose() {
  [[ "$*" == 'config --format json' ]] || return 90
  printf '%s' "$COMPOSE_FIXTURE"
}
docker() {
  [[ "$#" -eq 13 && "$1" == run && "$2" == --rm && "$3" == --pull=never &&
     "$4" == --network && "$5" == none && "$6" == --mount &&
     "$7" == type=volume,src=custom_config_volume,dst=/config &&
     "$8" == --entrypoint && "$9" == rm && "${10}" == fixture-caddy:local &&
     "${11}" == -f && "${12}" == /config/autosave.json &&
     "${13}" == /config/caddy/autosave.json ]] || return 91
}
'''
        for invalid in (False, True):
            with self.subTest(invalid=invalid):
                if invalid:
                    config["services"]["caddy"]["volumes"][0]["type"] = "bind"
                result = subprocess.run(
                    ["bash", "-c", "set -euo pipefail\n" + mocks + cleanup],
                    env={**os.environ, "COMPOSE_FIXTURE": json.dumps(config)},
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode == 0, not invalid, result.stderr)


if __name__ == "__main__":
    unittest.main()
