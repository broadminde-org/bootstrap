"""Offline provisioning regressions; all mutations use a temporary HOME."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
STEPS = ROOT / "user/init.d"


class Provisioning(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.env = dict(os.environ, HOME=str(self.home))

    def run_shell(self, code):
        return subprocess.run(
            ["bash", "-c", "set -euo pipefail\n" + code],
            env=self.env, text=True, capture_output=True,
        )

    def functions(self, step, start, end):
        source = (STEPS / step / "run.sh").read_text()
        return source[source.index(start):source.index(end)]

    def test_python_path_latest(self):
        uv = self.home / "bin/uv"
        uv.parent.mkdir()
        uv.write_text("#!/bin/bash\nprintf 'cpython-3.14.2-linux-x86_64-gnu\\n'\n")
        uv.chmod(0o755)
        self.env["PATH"] = f"{uv.parent}:{os.environ['PATH']}"
        code = self.functions("20-python", "resolve_latest_python()", '\nif [[ "$EE_UV_VERSION"')
        result = self.run_shell(code + "\nresolve_latest_python")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "3.14")

    def rc_code(self):
        helper = STEPS / "12-bashrc/managed-rc.sh"
        if helper.exists():
            return f'. "{helper}"\nMARKER_BEGIN=BEGIN\nMARKER_END=END\nSNIPPET_CONTENT=new\nprocess_rc_file() {{ managed_rc_block "$1" "$MARKER_BEGIN" "$MARKER_END" "$SNIPPET_CONTENT"; }}\n'
        return "MARKER_BEGIN=BEGIN\nMARKER_END=END\nSNIPPET_CONTENT=new\n" + self.functions("12-bashrc", "process_rc_file()", '\nfor rc_file in')

    def test_rc_symlink_mode(self):
        target = self.home / "private"
        target.write_text("custom\nBEGIN\nold\nEND\n")
        target.chmod(0o600)
        link = self.home / ".bashrc"
        link.symlink_to(target)
        result = self.run_shell(self.rc_code() + '\nprocess_rc_file "$HOME/.bashrc"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(link.is_symlink())
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertIn("BEGIN\nnew\nEND", target.read_text())

    def test_rc_invalid_markers(self):
        for text in ("END\nBEGIN\n", "BEGIN\nx\nEND\nBEGIN\ny\nEND\n", "BEGIN\nx\n", "END\n"):
            with self.subTest(text=text):
                rc = self.home / ".bashrc"
                rc.write_text(text)
                result = self.run_shell(self.rc_code() + '\nprocess_rc_file "$HOME/.bashrc"')
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(rc.read_text(), text)

    def test_rc_suffix_path_override_stays_after_block(self):
        helper = STEPS / "12-bashrc/managed-rc.sh"
        target = self.home / "private-rc"
        prefix = 'export PATH="/prefix"\n'
        suffix = 'export PATH="/custom-override"\n'
        target.write_text(prefix + '# BEGIN\nexport PATH="/old"\n# END\n' + suffix)
        target.chmod(0o600)
        rc = self.home / ".bashrc"
        rc.symlink_to(target)
        code = (
            f'. "{helper}"\n'
            'managed_rc_block "$HOME/.bashrc" "# BEGIN" "# END" '
            '\'export PATH="/managed"\'\n'
            '. "$HOME/.bashrc"\nprintf "%s\\n" "$PATH"'
        )
        expected = prefix + '# BEGIN\nexport PATH="/managed"\n# END\n' + suffix
        for _ in range(2):
            result = self.run_shell(code)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "/custom-override")
            self.assertEqual(target.read_text(), expected)
            self.assertTrue(rc.is_symlink())
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_go_private_shell(self):
        code = self.functions("25-go", "write_go_shell_env()", '\n# ---------------------------------------------------------------------------\n# Go dev tools')
        helper = STEPS / "12-bashrc/managed-rc.sh"
        prefix = f'. "{helper}"\n' if helper.exists() else ""
        code = prefix + "BOOTSTRAP_OS=linux\nGO_BIN=fake_go\nfake_go() { printf 'corp.example/*\\n'; }\nsed_i() { sed -i '' \"$@\"; }\n" + code
        result = self.run_shell(code + '\nwrite_go_shell_env\n. "$HOME/.profile"\nprintf "PRIVATE=%s\\n" "$GOPRIVATE"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PRIVATE=corp.example/*,github.com/broadminde-org/*", result.stdout)

    def test_rc_rerun_and_dangling(self):
        rc = self.home / ".bashrc"
        code = self.rc_code() + '\nprocess_rc_file "$HOME/.bashrc"'
        self.assertEqual(self.run_shell(code).returncode, 0)
        first = rc.read_bytes()
        self.assertEqual(self.run_shell(code).returncode, 0)
        self.assertEqual(rc.read_bytes(), first)
        rc.unlink()
        rc.symlink_to(self.home / "missing")
        self.assertNotEqual(self.run_shell(code).returncode, 0)
        self.assertTrue(rc.is_symlink())

    def node_code(self):
        helper = STEPS / "12-bashrc/managed-rc.sh"
        code = f'. "{helper}"\n' if helper.exists() else ""
        return code + 'NVM_DIR="$HOME/.nvm"\nEE_NODE_VERSION=24.1.0\n' + self.functions("35-node", "install_node()", '\n# ---------------------------------------------------------------------------\n# Global npm')

    def node_fixture(self):
        nvm = self.home / ".nvm"
        nvm.mkdir()
        (nvm / "nvm.sh").write_text('nvm() { if [[ "$1" == version ]]; then echo v24.1.0; fi; }\n')
        bin_dir = nvm / "versions/node/v24.1.0/bin"
        bin_dir.mkdir(parents=True)
        for name in ("node", "npm", "npx"):
            path = bin_dir / name
            path.write_text("#!/bin/bash\necho v24.1.0\n")
            path.chmod(0o755)
        self.env["PATH"] = f"{bin_dir}:{os.environ['PATH']}"
        return nvm

    def test_nvm_interrupted_download_rerun(self):
        nvm = self.node_fixture()
        original = (nvm / "nvm.sh").read_bytes()
        failed = self.run_shell(self.node_code() + '\ncurl() { return 1; }\ninstall_node')
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual((nvm / "nvm.sh").read_bytes(), original)
        stub = '\ncurl() { local out="$2"; if [[ "$out" == */nvm.sh ]]; then cp "$NVM_DIR/nvm.sh" "$out"; else printf "# fixture\\n" > "$out"; fi; }\n'
        result = self.run_shell(self.node_code() + stub + 'install_node\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.access(nvm / "nvm-exec", os.X_OK))
        self.assertTrue((nvm / "bash_completion").is_file())
        result = self.run_shell(self.node_code() + '\ncurl() { return 99; }\ninstall_node')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_zshenv_unrelated_path_preserved(self):
        nvm = self.node_fixture()
        for name in ("nvm-exec", "bash_completion"):
            path = nvm / name
            path.write_text("# fixture\n")
            path.chmod(0o755)
        target = self.home / "private-zshenv"
        text = 'export CUSTOM=keep\nexport PATH="/custom/.nvm/versions/node/custom/bin:$PATH"\n'
        target.write_text(text)
        target.chmod(0o600)
        rc = self.home / ".zshenv"
        rc.symlink_to(target)
        code = self.node_code() + '\nuname() { echo Darwin; }\ninstall_node'
        result = self.run_shell(code)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(rc.is_symlink())
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertIn(text, target.read_text())
        first = target.read_bytes()
        self.assertEqual(self.run_shell(code).returncode, 0)
        self.assertEqual(first, target.read_bytes())

    def test_go_real_config_cleanup(self):
        config = self.home / "Library/Application Support/go/env"
        config.parent.mkdir(parents=True)
        config.write_text("GOROOT=stale\nCUSTOM=keep\n")
        code = self.functions("25-go", "persist_go_env()", '\n# ---------------------------------------------------------------------------\n# Install')
        stub = '''
GO_BIN=fake_go
GO_TOOLCHAIN_PIN=go1.26.1
fake_go() {
  if [[ "$*" == 'env GOENV' ]]; then printf '%s\\n' "$HOME/Library/Application Support/go/env";
  elif [[ "$*" == 'env -u GOROOT' ]]; then printf 'CUSTOM=keep\\n' > "$HOME/Library/Application Support/go/env";
  elif [[ "$*" == 'env GOPRIVATE' ]]; then echo 'corp.example/*';
  elif [[ "$1 $2" == 'env -w' ]]; then printf '%s\\n' "${@:3}" >> "$HOME/Library/Application Support/go/env";
  else return 99; fi
}
env() { while [[ "$1" == *=* ]]; do shift; done; shift; fake_go "$@"; }
'''
        result = self.run_shell(stub + code + '\npersist_go_env')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("GOROOT=", config.read_text())
        self.assertIn("GOPRIVATE=corp.example/*,github.com/broadminde-org/*", config.read_text())

    def test_ssh_include_precedence(self):
        ssh = self.home / ".ssh"
        hosts = ssh / "hosts.d"
        hosts.mkdir(parents=True)
        target = self.home / "ssh-config"
        target.write_text('Host *\n  User wrong\nInclude ~/.ssh/hosts.d/*\n')
        target.chmod(0o600)
        (ssh / "config").symlink_to(target)
        code = self.functions("99-go-shared", "ensure_ssh_include()", '\nensure_ssh_include\n')
        stub = 'SSH_DIR="$HOME/.ssh"\nis_darwin() { return 0; }\nstat_perm() { echo 600; }\n'
        result = self.run_shell(stub + code + '\nensure_ssh_include')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((ssh / "config").is_symlink())
        self.assertTrue(target.read_text().startswith("Include ~/.ssh/hosts.d/*\n"))
        self.assertIn('Host *\n  User wrong', target.read_text())
        first = target.read_bytes()
        self.assertEqual(self.run_shell(stub + code + '\nensure_ssh_include').returncode, 0)
        self.assertEqual(first, target.read_bytes())

    def test_key_identity_and_writable_status(self):
        if subprocess.run(["bash", "-c", "command -v jq"], capture_output=True).returncode:
            self.skipTest("jq unavailable")
        key = self.home / "key"
        key.with_suffix(".pub").write_text("ssh-ed25519 AAAATEST local-comment\n")
        code = self.functions("99-go-shared", "register_deploy_key_with_gh()", '\nconfigure_repo_access()')
        for readonly, status in (("true", 0), ("false", 2)):
            with self.subTest(readonly=readonly):
                stub = f'''\ngh() {{
  if [[ "$1" == auth ]]; then return 0; fi
  printf '%s\\n' '[{{"key":"ssh-ed25519 AAAATEST other-comment","title":"fixture","read_only":{readonly}}}]'
}}
'''
                result = self.run_shell(stub + code + '\nregister_deploy_key_with_gh fixture/repo fixture "$HOME/key"')
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertNotIn("Registering read-only", result.stdout)
    def test_legacy_absent_token(self):
        (self.home / ".env").write_text("UNRELATED=value\n")
        code = self.functions("98-npm-shared", 'if [[ -z "$PACKAGES_TOKEN" && -f "$REPO_ROOT/.env"', '\nreadonly PACKAGES_TOKEN')
        result = self.run_shell('PACKAGES_TOKEN=""\nREPO_ROOT="$HOME"\n' + code)
        self.assertEqual(result.returncode, 0, result.stderr)

    def fixture_step(self, step):
        tree = self.home / "repo/user/init.d"
        shutil.copytree(STEPS / step, tree / step)
        lib = tree / "lib"
        lib.mkdir(exist_ok=True)
        (lib / "common.sh").write_text(
            'set -euo pipefail\nsync_dir_preserve() { :; }\n'
        )
        (lib / "os.sh").write_text(":\n")
        if step != "12-bashrc":
            shutil.copytree(STEPS / "12-bashrc", tree / "12-bashrc")
        return tree / step / "run.sh"

    def test_supported_rc_step_entrypoint(self):
        step = self.fixture_step("12-bashrc")
        rc = self.home / ".bashrc"
        rc.write_text("custom=keep\n")
        rc.chmod(0o600)
        code = f'bash "{step}"'
        result = self.run_shell(code)
        self.assertEqual(result.returncode, 0, result.stderr)
        first = rc.read_bytes()
        self.assertEqual(self.run_shell(code).returncode, 0)
        self.assertEqual(first, rc.read_bytes())
        self.assertEqual(rc.stat().st_mode & 0o777, 0o600)

    def test_missing_token_step_entrypoint(self):
        step = self.fixture_step("98-npm-shared")
        (self.home / "repo/.env").write_text("UNRELATED=fixture\n")
        self.env.pop("BROADMINDE_PACKAGES_TOKEN", None)
        result = self.run_shell(f'bash "{step}"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("auth skipped", result.stdout)
        self.assertFalse((self.home / ".npmrc").exists())

    def test_writable_registration_stops_before_read_probe(self):
        ssh = self.home / ".ssh"
        (ssh / "hosts.d").mkdir(parents=True)
        (ssh / "fixture").write_text("synthetic-private-fixture\n")
        (ssh / "fixture.pub").write_text("ssh-ed25519 AAAATEST fixture\n")
        (self.home / "known-hosts").write_text("synthetic-host-key\n")
        code = self.functions("99-go-shared", "configure_repo_access()", '\nconfigure_repo_access \\\n')
        stub = '''
SSH_DIR="$HOME/.ssh"
HOSTS_DIR="$SSH_DIR/hosts.d"
tmp_known_hosts="$HOME/known-hosts"
ssh() { printf '%s\\n' 'hostname github.com' 'user git' 'identitiesonly yes' "identityfile $SSH_DIR/fixture" "userknownhostsfile $SSH_DIR/known_hosts-fixture"; }
git() { if [[ "$*" == *--get* ]]; then echo https://github.com/fixture/repo; fi; }
gh() { return 0; }
register_deploy_key_with_gh() { return 2; }
run_with_timeout() { touch "$HOME/read-probed"; return 0; }
'''
        result = self.run_shell(stub + code + '\nconfigure_repo_access fixture/repo fixture-alias fixture')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.home / "read-probed").exists())

    def test_python_fresh_uv_before_latest(self):
        step = self.fixture_step("20-python")
        payload = self.home / "fixture-uv"
        payload.write_text('''#!/bin/bash
if [[ "$1" == --version ]]; then echo 'uv 0.9.0';
elif [[ "$*" == 'python list --all-versions' ]]; then echo cpython-3.14.2-linux-x86_64-gnu;
elif [[ "$*" == 'python list --only-installed' ]]; then :;
elif [[ "$*" == 'python install 3.14' ]]; then :;
else exit 98; fi
''')
        payload.chmod(0o755)
        stub = self.home / "stubs"
        stub.mkdir()
        for name, text in {
            "curl": '#!/bin/bash\nexit 0\n',
            "sh": '#!/bin/bash\ncp "$HOME/fixture-uv" "$HOME/.local/bin/uv"\n',
        }.items():
            path = stub / name
            path.write_text(text)
            path.chmod(0o755)
        self.env.update(EE_UV_VERSION="0.9.0", EE_PYTHON_VERSION="latest")
        self.env["PATH"] = f"{stub}:/usr/bin:/bin"
        result = self.run_shell(f'bash "{step}"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Resolved python latest -> 3.14", result.stdout)
        self.assertLess(result.stdout.index("uv 0.9.0 installed"), result.stdout.index("Resolved python"))


if __name__ == "__main__":
    unittest.main()
