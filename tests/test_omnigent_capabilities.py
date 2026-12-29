"""Offline prerequisite checks; no provisioning steps are executed."""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STEPS = [
    ROOT / "init.d/15-python-runtime",
    ROOT / "init.d/25-node-runtime",
    ROOT / "init.d/63-omnigent",
]


class OmnigentCapabilities(unittest.TestCase):
    def validate(self, docker: str, omnigent: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                "bash",
                "-c",
                (
                    '. "$1"; _CONF_LOADED=1; '
                    "_KNOWN_CAP[docker]=1; _KNOWN_CAP[omnigent]=1; "
                    '_CAP_ENABLED[docker]="$2"; _CAP_ENABLED[omnigent]="$3"; '
                    'shift 3; validate_step_requirements "$@"'
                ),
                "capability-test",
                str(ROOT / "init.d/lib/conf.sh"),
                docker,
                omnigent,
                *map(str, STEPS),
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_prerequisite_order(self):
        for step in STEPS:
            self.assertEqual(
                (step / ".requires").read_text().splitlines(), ["docker", "omnigent"]
            )

    def test_enabled_requires_docker(self):
        result = self.validate("false", "true")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires 'docker: true'", result.stderr)

    def test_both_enabled(self):
        self.assertEqual(self.validate("true", "true").returncode, 0)

    def test_disabled_omnigent_needs_no_docker(self):
        self.assertEqual(self.validate("false", "false").returncode, 0)


if __name__ == "__main__":
    unittest.main()
