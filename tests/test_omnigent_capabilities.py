"""Offline prerequisite checks; no provisioning steps are executed."""

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STEPS = [
    ROOT / "init.d/15-python-runtime",
    ROOT / "init.d/63-omnigent",
]


class OmnigentCapabilities(unittest.TestCase):
    def validate(
        self, docker: str, omnigent: str, playwright: str = "false"
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                "bash",
                "-c",
                (
                    '. "$1"; _CONF_LOADED=1; '
                    "_KNOWN_CAP[docker]=1; _KNOWN_CAP[omnigent]=1; "
                    "_KNOWN_CAP[playwright]=1; "
                    '_CAP_ENABLED[docker]="$2"; _CAP_ENABLED[omnigent]="$3"; '
                    '_CAP_ENABLED[playwright]="$4"; '
                    'shift 4; validate_step_requirements "$@"'
                ),
                "capability-test",
                str(ROOT / "init.d/lib/conf.sh"),
                docker,
                omnigent,
                playwright,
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

    def test_independent_playwright_consumer(self):
        self.assertFalse((ROOT / "init.d/25-node-runtime/.requires").exists())
        self.assertEqual(
            (ROOT / "init.d/38-playwright/.requires").read_text(), "playwright\n"
        )
        self.assertEqual(self.validate("false", "false", "true").returncode, 0)
        self.assertEqual(self.validate("true", "true", "true").returncode, 0)
        self.assertNotEqual(self.validate("false", "true", "true").returncode, 0)

    def test_old_owners_are_retired_in_source(self):
        for path in ("init.d/06-playwright-deps", "user/init.d/39-playwright"):
            with self.subTest(path=path):
                self.assertFalse((ROOT / path / "run.sh").exists())
                self.assertTrue((ROOT / (path + ".disabled") / "run.sh").is_file())

    def check_config(self, content):
        scratch = Path(
            tempfile.mkdtemp(prefix="playwright-conf-", dir=Path.home() / ".tmpdir")
        )
        config = scratch / "host.conf.yml"
        config.write_text(content)
        return subprocess.run(
            [
                "bash",
                "-c",
                (
                    '. "$1"; validate_capabilities "$2" && '
                    'load_conf "$2" && validate_node_consumers && '
                    'validate_playwright_versions "$2"'
                ),
                "config-test",
                str(ROOT / "init.d/lib/conf.sh"),
                str(config),
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_real_config_pins_and_capabilities(self):
        valid = (
            "capabilities:\n  playwright: true\nversions:\n"
            '  playwright: "1.66.1"\n  playwright_mcp: "0.0.88"\n'
        )
        for content in (
            valid,
            valid.replace('"1.66.1"', "latest"),
            valid.replace('  playwright_mcp: "0.0.88"\n', ""),
            "capabilities:\n  playwright: true\n",
        ):
            with self.subTest(content=content):
                self.assertEqual(self.check_config(content).returncode, 0)
        invalid = [
            valid.replace('"1.66.1"', '"1.66"'),
            valid + '  playwright: "1.66.1"\n',
            valid.replace("playwright: true", "playwright: yes"),
            valid.replace("playwright: true", "unknown: true"),
            valid.replace(
                "  playwright: true", "  playwright: true\n  playwright: false"
            ),
            valid.replace("versions:", "versions: {}"),
            valid + "versions: {}\n",
            valid.replace('  playwright: "1.66.1"', '    playwright: "1.66.1"'),
            valid.replace('  playwright: "1.66.1"', "  playwright: [1.66.1]"),
            'versions:\n  playwright: "1.66.1"\n',
        ]
        for content in invalid:
            with self.subTest(content=content):
                self.assertNotEqual(self.check_config(content).returncode, 0)
        self.assertEqual(
            self.check_config("capabilities:\n  playwright: false\n").returncode, 0
        )
        self.assertEqual(
            self.check_config("capabilities:\n  dev: true\n").returncode, 0
        )

    def test_effective_pins_stop_at_every_top_level_section(self):
        scratch = Path(
            tempfile.mkdtemp(prefix="playwright-boundary-", dir=Path.home() / ".tmpdir")
        )
        config = scratch / "host.conf.yml"
        config.write_text(
            "capabilities:\n  playwright: true\nversions:\n"
            '  playwright: "1.66.1"  \t\n  playwright_mcp: 0.0.88 \t\n'
            'Other:\n  playwright: latest\n  playwright_mcp: "99.0.0"\n'
        )
        result = subprocess.run(
            [
                "bash",
                "-c",
                (
                    '. "$1"; validate_capabilities "$2" && '
                    'load_conf "$2" && validate_playwright_versions "$2" && '
                    "get_pinned_version playwright && get_pinned_version playwright_mcp"
                ),
                "boundary-test",
                str(ROOT / "init.d/lib/conf.sh"),
                str(config),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["1.66.1", "0.0.88"])


if __name__ == "__main__":
    unittest.main()
