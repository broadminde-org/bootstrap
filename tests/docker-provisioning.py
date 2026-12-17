"""Offline production-step checks with synthetic HOME and Homebrew commands."""

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
BASH = os.environ.get("DOCKER_TEST_BASH", "/opt/homebrew/bin/bash")


class DockerProvisioning(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(os.environ.get("TMPDIR", "/tmp")).resolve()
        self.scratch = tempfile.TemporaryDirectory(prefix="docker-provisioning.", dir=root)
        self.root = Path(self.scratch.name)
        self.repo = self.root / "repo"
        for relative in ("user/init.sh", "init.d/lib/conf.sh",
                         "user/init.d/lib/common.sh", "user/init.d/lib/os.sh"):
            target = self.repo / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / relative, target)
        shutil.copytree(REPO / "user/init.d/50-docker-plugins",
                        self.repo / "user/init.d/50-docker-plugins")
        self.home = self.root / "home"
        self.home.mkdir(mode=0o700)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        shutil.copyfile(BASH, self.bin / "bash")
        (self.bin / "bash").chmod(0o755)
        self.bash = str(self.bin / "bash")
        self.prefix = self.root / "brew prefix"
        self.plugins = self.prefix / "lib/docker/cli-plugins"
        self.plugins.mkdir(parents=True)
        self.stub(self.plugins / "docker-compose", "exit 99")
        self.stub(self.bin / "brew", '[[ "$*" == --prefix ]] || exit 97\n'
                  'printf "%s\\n" "$TEST_PREFIX"')
        self.stub(self.bin / "uname", 'printf "Darwin\\n"')
        self.stub(self.bin / "python3", f'exec "{sys.executable}" "$@"')
        for tool in ("docker", "colima", "sudo"):
            self.stub(self.bin / tool, "exit 98")
        self.config = self.repo / "bootstrap.conf.yml"
        self.config.write_text("capabilities:\n  docker: true\n")
        self.env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin",
                    "TEST_PREFIX": str(self.prefix), "DOCKER_TEST_BASH": BASH}
        self.target = self.home / ".docker/config.json"

    def tearDown(self) -> None:
        self.scratch.cleanup()

    def stub(self, path: Path, body: str) -> None:
        path.write_text(f"#!{self.bash}\nset -euo pipefail\n{body}\n")
        path.chmod(0o755)

    def run_step(self, success: bool = True,
                 extra_env: dict | None = None) -> subprocess.CompletedProcess:
        env = {**self.env, **(extra_env or {})}
        result = subprocess.run([self.bash, str(self.repo / "user/init.sh"), "50"],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success,
                         result.stdout + result.stderr)
        return result

    def existing(self, content: str, mode: int = 0o640) -> None:
        self.target.parent.mkdir(mode=0o700)
        self.target.write_text(content)
        self.target.chmod(mode)

    def test_absent_and_duplicate_free_rerun(self) -> None:
        self.run_step()
        self.assertEqual(json.loads(self.target.read_text()),
                         {"cliPluginsExtraDirs": [str(self.plugins)]})
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o600)
        before = self.target.stat()
        self.run_step()
        after = self.target.stat()
        self.assertEqual((before.st_ino, before.st_mtime_ns),
                         (after.st_ino, after.st_mtime_ns))

    def test_preserves_extras_modes_directories(self) -> None:
        data = {"syntheticExtra": {"keep": True}, "cliPluginsExtraDirs": ["/custom"]}
        self.existing(json.dumps(data))
        self.run_step()
        data["cliPluginsExtraDirs"].append(str(self.plugins))
        self.assertEqual(json.loads(self.target.read_text()), data)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o640)
        self.assertEqual(stat.S_IMODE(self.target.parent.stat().st_mode), 0o700)
        before = self.target.read_bytes()
        self.run_step()
        self.assertEqual(self.target.read_bytes(), before)

    def test_invalid_json_unchanged(self) -> None:
        for content in ("{", "[]", '{"x":1,"x":2}',
                        '{"cliPluginsExtraDirs":false}', '{"x":NaN}'):
            with self.subTest(content=content):
                if not self.target.exists():
                    self.existing(content)
                else:
                    self.target.write_text(content)
                self.run_step(False)
                self.assertEqual(self.target.read_text(), content)
                self.assertEqual(list(self.target.parent.glob(".config.json.*")), [])

    def test_symlink_destination(self) -> None:
        other = self.home / "other"
        other.write_text("{}")
        self.target.parent.mkdir(mode=0o700)
        self.target.symlink_to(other)
        self.run_step(False)
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(other.read_text(), "{}")

    def test_symlink_directory(self) -> None:
        other = self.home / "other"
        other.mkdir()
        self.target.parent.symlink_to(other)
        self.run_step(False)
        self.assertEqual(list(other.iterdir()), [])

    def test_unsafe_destination(self) -> None:
        self.existing("{}", 0o666)
        self.run_step(False)
        self.assertEqual(self.target.read_text(), "{}")

    def test_hardlinked_destination(self) -> None:
        self.existing("{}")
        alias = self.home / "alias"
        os.link(self.target, alias)
        self.run_step(False)
        self.assertEqual(alias.read_text(), "{}")

    def test_nonregular_destination(self) -> None:
        self.target.mkdir(parents=True)
        self.run_step(False)
        self.assertTrue(self.target.is_dir())

    def test_unsafe_home(self) -> None:
        self.home.chmod(0o777)
        self.run_step(False)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_missing_plugin_no_home_write(self) -> None:
        (self.plugins / "docker-compose").unlink()
        self.run_step(False)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_failed_replace_preserves_original(self) -> None:
        self.existing("{}")
        # Test-only interpreter stub injects replacement failure, then executes
        # the unchanged production helper through the unchanged production step.
        python = shutil.which("python3")
        self.assertIsNotNone(python)
        self.stub(self.bin / "python3", f'''exec "{python}" -c '
import os, runpy, sys
def fail(*args):
    raise OSError("synthetic replacement failure")
os.replace = fail
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
' "$@"''')
        self.run_step(False)
        self.assertEqual(self.target.read_text(), "{}")
        self.assertEqual(list(self.target.parent.glob(".config.json.*")), [])

    def test_docker_config_redirect(self) -> None:
        alt = self.home / "alt docker"
        alt.mkdir(mode=0o700)
        target = alt / "config.json"
        self.run_step(extra_env={"DOCKER_CONFIG": str(alt)})
        self.assertEqual(json.loads(target.read_text()),
                         {"cliPluginsExtraDirs": [str(self.plugins)]})
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertFalse((self.home / ".docker").exists())
        before = target.read_bytes()
        self.run_step(extra_env={"DOCKER_CONFIG": str(alt)})
        self.assertEqual(target.read_bytes(), before)

    def test_docker_config_redirect_preserves_extras(self) -> None:
        alt = self.home / "alt"
        alt.mkdir(mode=0o700)
        target = alt / "config.json"
        data = {"syntheticExtra": {"keep": True}}
        target.write_text(json.dumps(data))
        target.chmod(0o640)
        self.run_step(extra_env={"DOCKER_CONFIG": str(alt)})
        data["cliPluginsExtraDirs"] = [str(self.plugins)]
        self.assertEqual(json.loads(target.read_text()), data)
        self.assertFalse((self.home / ".docker").exists())

    def test_docker_config_relative_refused(self) -> None:
        self.run_step(False, extra_env={"DOCKER_CONFIG": "relative/docker"})
        self.assertEqual(list(self.home.iterdir()), [])

    def test_docker_config_dotdot_refused(self) -> None:
        self.run_step(False, extra_env={"DOCKER_CONFIG": str(self.home / ".." / "cfg")})
        self.assertEqual(list(self.home.iterdir()), [])

    def test_docker_config_symlink_refused(self) -> None:
        other = self.home / "other"
        other.mkdir()
        alt = self.home / "alt"
        alt.symlink_to(other)
        self.run_step(False, extra_env={"DOCKER_CONFIG": str(alt)})
        self.assertEqual(list(other.iterdir()), [])

    def test_docker_config_unsafe_base_refused(self) -> None:
        base = self.root / "base"
        base.mkdir(mode=0o700)
        base.chmod(0o777)
        self.run_step(False, extra_env={"DOCKER_CONFIG": str(base / "cfg")})
        self.assertEqual(list(base.iterdir()), [])

    def test_docker_config_unsafe_directory_refused(self) -> None:
        alt = self.home / "alt"
        alt.mkdir(mode=0o700)
        alt.chmod(0o777)
        self.run_step(False, extra_env={"DOCKER_CONFIG": str(alt)})
        self.assertEqual(list(alt.iterdir()), [])

    def test_docker_config_missing_base_refused(self) -> None:
        self.run_step(False, extra_env={"DOCKER_CONFIG": str(self.home / "missing" / "cfg")})
        self.assertEqual(list(self.home.iterdir()), [])

    def test_disabled_capability_no_home_write(self) -> None:
        self.config.write_text("capabilities:\n  docker: false\n")
        self.run_step()
        self.assertEqual(list(self.home.iterdir()), [])

    def test_linux_no_home_write(self) -> None:
        self.stub(self.bin / "uname", 'printf "Linux\\n"')
        self.run_step()
        self.assertEqual(list(self.home.iterdir()), [])

    def test_root_dependency_entrypoint_without_root_execution(self) -> None:
        source = REPO / "init.d/50-docker/run.macos.sh"
        self.stub(self.bin / "brew", '''if [[ "$*" == --prefix ]]; then
  printf "%s\\n" "$TEST_PREFIX"
elif [[ "$*" == 'install docker docker-compose colima' ]]; then
  printf 'stub install only\\n'
else
  exit 97
fi''')
        result = subprocess.run([BASH, str(source)], env=self.env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stub install only", result.stdout)
        self.assertEqual(list(self.home.iterdir()), [])
        result = subprocess.run(["/bin/bash", str(source)], env=self.env,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Bash 4.3", result.stderr)

    def test_handoff_arguments_offline_fixture(self) -> None:
        source = (REPO / "init.d/50-docker/run.macos.sh").read_text()
        self.assertEqual(source.count('[[ $EUID -eq 0 ]]'), 1)
        fixture = self.root / "root-fixture.sh"
        fixture.write_text(source.replace('[[ $EUID -eq 0 ]]',
                                         '[[ ${TEST_ROOT:-0} -eq 1 ]]'))
        self.stub(self.bin / "dscl", 'printf "NFSHomeDirectory: %s\\n" "$HOME"')
        self.stub(self.bin / "sudo", '''[[ "$1" == -u && "$2" == synthetic ]] || exit 97
shift 2
[[ "$1" == env && "$2" == "HOME=$HOME" ]] || exit 97
[[ "$3" == "PATH=$(dirname "$BASH"):$(dirname "$TEST_BREW"):$PATH" ]] || exit 97
[[ "$4" == "$BASH" && "$5" == "$TEST_SCRIPT" ]] || exit 97
printf 'handoff arguments verified; not executed\\n' ''')
        env = {**self.env, "TEST_ROOT": "1", "SUDO_USER": "synthetic",
               "TEST_BREW": str(self.bin / "brew"), "TEST_SCRIPT": str(fixture)}
        result = subprocess.run([self.bash, str(fixture)], env=env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("handoff arguments verified", result.stdout)
        env["SUDO_USER"] = "root"
        result = subprocess.run([self.bash, str(fixture)], env=env,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("non-root", result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
