"""Offline copies of real runners; only synthetic steps can be executed."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = 'versions:\n  playwright: "1.66.1"\n  playwright_mcp: "0.0.88"\n'
VALID = "capabilities:\n  playwright: true\n" + PINS


@unittest.skipIf(os.geteuid() == 0, "Fixtures must run as a non-root user")
class PlaywrightRunners(unittest.TestCase):
    def setUp(self):
        parent = Path.home() / ".tmpdir"
        self.assertTrue(parent.is_dir(), "Provision HOME/.tmpdir before testing")
        # Retain scratch for the provisioned tmpfiles policy, never delete it here.
        self.fixture = Path(tempfile.mkdtemp(prefix="playwright-runners-", dir=parent))
        self.home = self.fixture / "home"
        self.home.mkdir()
        self.repo = self.fixture / "bootstrap"
        (self.repo / "init.d/lib").mkdir(parents=True)
        (self.repo / "user/init.d").mkdir(parents=True)
        for source in (
            "init.sh",
            "user/init.sh",
            "init.d/lib/conf.sh",
            "example.bootstrap.conf.yml",
        ):
            shutil.copyfile(ROOT / source, self.repo / source)
        runner = self.repo / "init.sh"
        text = runner.read_text()
        guard = "if [[ $EUID -ne 0 ]]; then"
        self.assertEqual(text.count(guard), 1)
        # The sole runner modification: disable its root guard in this copy only.
        runner.write_text(text.replace(guard, "if false; then", 1))
        self.bin = self.fixture / "bin"
        self.bin.mkdir()
        for command in ("apt-get", "curl", "node", "python", "python3", "uv"):
            stub = self.bin / command
            stub.write_text('#!/usr/bin/env bash\necho "FORBIDDEN TOOL" >&2\nexit 97\n')
            stub.chmod(0o700)
        self.marker = self.fixture / "executed"
        for tier in ("root", "user"):
            self.step(tier, "05-unrelated")
            self.step(tier, "25-node-runtime")
            self.step(tier, "38-playwright", "playwright\n")
        self.step("root", "06-playwright-deps.disabled", "unknown_retired\n")
        self.step("user", "39-playwright.disabled", "unknown_retired\n")

    def step(self, tier, name, requires=None):
        base = self.repo / ("init.d" if tier == "root" else "user/init.d")
        directory = base / name
        directory.mkdir()
        (directory / "run.sh").write_text(
            "#!/usr/bin/env bash\nset -euo pipefail\n"
            f'printf "%s\\n" "{tier}:{name}" >> "$TEST_MARKER"\n'
        )
        if requires is not None:
            (directory / ".requires").write_text(requires)

    def run_runner(self, tier, args=("5",), config=VALID):
        if config is not None:
            (self.repo / "bootstrap.conf.yml").write_text(config)
        env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "TMPDIR": str(self.fixture),
            "TEST_MARKER": str(self.marker),
            "LC_ALL": "C",
        }
        script = self.repo / ("init.sh" if tier == "root" else "user/init.sh")
        result = subprocess.run(
            ["/bin/bash", str(script), *args],
            cwd=self.repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertNotIn("FORBIDDEN TOOL", result.stderr)
        return result

    def assert_preflight_failure(self, result, diagnostic):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(diagnostic, result.stderr)
        self.assertFalse(self.marker.exists(), "Preflight executed a step")
        self.assertNotIn("==> Running", result.stdout)

    def test_node_consumer_prerequisite_before_unrelated_selector(self):
        for tier in ("root", "user"):
            for playwright in ("false", "true"):
                with self.subTest(tier=tier, playwright=playwright):
                    config = (
                        "capabilities:\n  docker: false\n  omnigent: true\n"
                        f"  playwright: {playwright}\n" + PINS
                    )
                    self.assert_preflight_failure(
                        self.run_runner(tier, config=config), "requires 'docker: true'"
                    )

    def test_invalid_capabilities_before_selection(self):
        cases = (
            ("capabilities:\n  playwright: yes\n", "malformed capability"),
            (
                "capabilities:\n  playwright: true\n  playwright: false\n",
                "duplicate capability",
            ),
            ("capabilities:\n  unknown_fixture: true\n", "unknown capability"),
            ("versions:\n  node: latest\n", "missing capabilities block"),
            (
                "capabilities:\n  dev: false\ncapabilities:\n  dev: true\n",
                "duplicate capabilities block",
            ),
        )
        for tier in ("root", "user"):
            for config, diagnostic in cases:
                with self.subTest(tier=tier, config=config):
                    self.assert_preflight_failure(
                        self.run_runner(tier, config=config), diagnostic
                    )

    def test_unknown_active_requirement_across_tiers(self):
        for tier in ("root", "user"):
            (
                self.repo
                / ("init.d" if tier == "root" else "user/init.d")
                / "38-playwright/.requires"
            ).write_text("unknown_fixture\n")
        for tier in ("root", "user"):
            with self.subTest(tier=tier):
                self.assert_preflight_failure(
                    self.run_runner(tier), "invalid or unknown capability"
                )

    def test_unknown_requirement_only_in_other_tier(self):
        (self.repo / "user/init.d/38-playwright/.requires").write_text(
            "unknown_fixture\n"
        )
        self.assert_preflight_failure(
            self.run_runner("root"), "invalid or unknown capability"
        )
        (self.repo / "user/init.d/38-playwright/.requires").write_text("playwright\n")
        (self.repo / "init.d/38-playwright/.requires").write_text("unknown_fixture\n")
        self.assert_preflight_failure(
            self.run_runner("user"), "invalid or unknown capability"
        )

    def test_absent_config(self):
        self.assert_preflight_failure(
            self.run_runner("user", config=None), "bootstrap config missing"
        )
        self.assertFalse((self.repo / "bootstrap.conf.yml").exists())
        self.assert_preflight_failure(
            self.run_runner("root", config=None), "bootstrap config missing"
        )
        self.assertEqual(
            (self.repo / "bootstrap.conf.yml").read_bytes(),
            (self.repo / "example.bootstrap.conf.yml").read_bytes(),
        )

    def test_playwright_pins_preflight(self):
        cases = (
            VALID.replace('"1.66.1"', '"1.66.1-alpha"'),
            VALID.replace('"1.66.1"', '"1.66"'),
            VALID.replace('"1.66.1"', '"01.70.2"'),
            VALID + '  playwright: "1.66.1"\n',
        )
        for tier in ("root", "user"):
            for config in cases:
                with self.subTest(tier=tier, config=config):
                    self.assert_preflight_failure(
                        self.run_runner(tier, config=config), "ERROR:"
                    )

    def test_missing_latest_and_exact_requests_pass_preflight(self):
        for tier in ("root", "user"):
            for config in (
                "capabilities:\n  playwright: true\n",
                VALID.replace('"1.66.1"', '"latest"'),
                VALID.replace('  playwright_mcp: "0.0.88"\n', ""),
                VALID.replace('"1.66.1"', '"1.70.2"'),
            ):
                with self.subTest(tier=tier, config=config):
                    self.marker.write_text("")
                    result = self.run_runner(tier, ("38",), config)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(self.marker.read_text(), f"{tier}:38-playwright\n")

    def test_playwright_only_selectors_without_python(self):
        cases = (
            (("5",), ["05-unrelated"]),
            (("05-unrelated",), ["05-unrelated"]),
            (("25",), ["25-node-runtime"]),
            (("38-playwright",), ["38-playwright"]),
            (("--from", "25"), ["25-node-runtime", "38-playwright"]),
        )
        for tier in ("root", "user"):
            for args, expected in cases:
                with self.subTest(tier=tier, args=args):
                    # Reset only the synthetic execution log, not host state.
                    self.marker.write_text("")
                    result = self.run_runner(tier, args)
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    self.assertEqual(
                        self.marker.read_text().splitlines(),
                        [f"{tier}:{name}" for name in expected],
                    )
        self.assertFalse((self.repo / "init.d/15-python-runtime").exists())

    def test_retired_and_invalid_selectors_error(self):
        cases = (
            ("root", ("6",)),
            ("root", ("06-playwright-deps",)),
            ("user", ("39",)),
            ("user", ("39-playwright",)),
            ("root", ("999",)),
            ("user", ("999",)),
            ("root", ("--from",)),
            ("user", ("--from", "bad")),
            ("root", ("--unknown",)),
            ("user", ("typo",)),
        )
        for tier, args in cases:
            with self.subTest(tier=tier, args=args):
                self.assert_preflight_failure(self.run_runner(tier, args), "Error:")


if __name__ == "__main__":
    unittest.main()
