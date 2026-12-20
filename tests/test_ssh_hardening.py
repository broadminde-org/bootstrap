"""Offline transaction tests; never invoke provisioning or a live SSH service."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
STEP = ROOT / "init.d/51-ssh-hardening"
MARKER = "Managed by bootstrap/init.d/51-ssh-hardening"
LEGACY = (
    "60-auth.conf", "61-hardening.conf", "00-bootstrap-auth.conf",
    "01-bootstrap-hardening.conf",
)

# Ownership alone is virtualized. Contents, modes, snapshots and renames are real.
MOCK = r'''#!/usr/bin/env python3
import json, os, pathlib, signal, subprocess, sys
p = pathlib.Path(os.environ['FIXTURE'])
args = sys.argv[1:]
cmd = pathlib.Path(sys.argv[0]).name
with (p / 'calls').open('a') as f:
    f.write(json.dumps([cmd, *args]) + '\n')
fault = os.environ.get('FAULT', '')
def count(name):
    target = p / ('count-' + name)
    n = int(target.read_text()) + 1 if target.exists() else 1
    target.write_text(str(n))
    return n
if cmd == 'getent':
    print('deploy:x:1000:1000::' + str(p / 'home') + ':/bin/bash')
elif cmd == 'id':
    print('1000' if args[0] == '-u' else 'deploy admins')
elif cmd == 'stat':
    target = pathlib.Path(args[-1])
    mode = format(target.stat().st_mode & 0o7777, 'o')
    if not target.is_relative_to(p):
        mode = '755'
    fmt = args[1]
    owner = '999' if fault == 'owner' and target == p / 'home' else '0'
    print(fmt.replace('%u', owner).replace('%g', '0').replace('%a', mode))
elif cmd == 'chown':
    pass
elif cmd in ('cp', 'mv'):
    if fault == 'rename' and cmd == 'mv':
        sys.exit(1)
    if fault == 'restore' and cmd == 'cp' and '.bootstrap-ssh.' in args[-2]:
        sys.exit(1)
    sys.exit(subprocess.call(['/usr/bin/' + cmd, *args]))
elif cmd == 'install':
    if fault == 'install' or (fault == 'candidate' and '-d' not in args):
        sys.exit(1)
    clean = []
    i = 0
    while i < len(args):
        if args[i] in ('-o', '-g'):
            i += 2
        else:
            clean.append(args[i]); i += 1
    sys.exit(subprocess.call(['/usr/bin/install', *clean]))
elif cmd == 'sshd':
    if args[0] == '-t':
        n = count('syntax')
        sys.exit(1 if fault == 'syntax' or
                 (fault == 'rollback-syntax' and n > 1) else 0)
    context = args[-1]
    values = {'authorizedkeysfile': '.ssh/authorized_keys .ssh/authorized_keys2',
              'authenticationmethods': 'any'}
    files = [p / 'sshd_config', *sorted((p / 'dropins').glob('*.conf'))]
    seen = set()
    for file in files:
        active = True
        for line in file.read_text().splitlines():
            words = line.split()
            if not words or words[0].startswith('#'):
                continue
            key = words[0].lower()
            if key == 'match':
                active = len(words) == 3 and words[1].lower() == 'user' and (
                    'user=' + words[2] + ',' in context)
                continue
            if active and key not in seen and key != 'include':
                values[key] = ' '.join(words[1:]).lower(); seen.add(key)
    if os.environ.get('KEY_PATH'):
        values['authorizedkeysfile'] = os.environ['KEY_PATH']
    if fault == 'dns':
        values['usedns'] = 'yes'
    # Injection applies only after reconciliation, not enrollment preflight.
    if (p / 'dropins/00-bootstrap-sshd.conf').exists():
        if os.environ.get('OVERRIDE'):
            key, value = os.environ['OVERRIDE'].split('=', 1)
            values[key] = value
        if fault == 'remote' and 'addr=192.0.2.1,' in context:
            values['passwordauthentication'] = 'yes'
        if fault == 'root' and 'user=root,' in context:
            values['permitrootlogin'] = 'yes'
    for key, value in values.items():
        print(key, value)
elif cmd == 'systemctl':
    if args[0] == 'cat':
        sys.exit(0 if args[1] == os.environ.get('SERVICE', 'ssh.service') else 1)
    if args[0] == 'reload':
        n = count('reload')
        if fault == 'signal' and n == 1:
            os.kill(os.getppid(), signal.SIGTERM)
        sys.exit(1 if fault == 'rollback-reload' or
                 (fault in ('reload', 'restore') and n == 1) else 0)
    if args[0] == 'is-active':
        n = count('health')
        sys.exit(1 if fault == 'rollback-health' or
                 (fault in ('health', 'rollback-syntax') and n == 1) else 0)
else:
    raise AssertionError(cmd)
'''


class SSHHardeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("ssh-keygen"):
            raise unittest.SkipTest("real ssh-keygen is required for key fixtures")
        cls.scratch = Path(tempfile.mkdtemp(prefix="ssh-tests-", dir="/tmp/kilo"))
        cls.key = cls.scratch / "key"
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(cls.key)],
            check=True, capture_output=True,
        )
        source = (STEP / "run.sh").read_text()
        cls.transaction = source.split("# BEGIN SSH transaction\n", 1)[1].split(
            "# END SSH transaction", 1
        )[0]

    def setUp(self):
        self.p = Path(tempfile.mkdtemp(prefix="case-", dir=self.scratch))
        self.home = self.p / "home"
        (self.home / ".ssh").mkdir(parents=True, mode=0o700)
        self.home.chmod(0o700)
        self.key_file = self.home / ".ssh/authorized_keys"
        self.key_file.write_bytes(self.key.with_suffix(".pub").read_bytes())
        self.key_file.chmod(0o600)
        self.drop = self.p / "dropins"
        self.drop.mkdir()
        self.drop.chmod(0o755)
        self.base = self.p / "sshd_config"
        self.base.write_text(
            "Include sshd_config.d/*.conf\n# operator policy\n"
            "Match User bmcluster\n    ForceCommand internal-sftp\n"
        )
        self.base_bytes = self.base.read_bytes()
        self.bin = self.p / "bin"
        self.bin.mkdir()
        for cmd in (
            "getent", "id", "stat", "chown", "install", "sshd", "systemctl",
            "cp", "mv",
        ):
            path = self.bin / cmd
            path.write_text(MOCK)
            path.chmod(0o755)
        self.dest = self.drop / "00-bootstrap-sshd.conf"

    def run_transaction(self, **extra):
        env = dict(os.environ)
        env.pop("SSH_CONNECTION", None)
        env.update(
            PATH=f"{self.bin}:{os.environ['PATH']}", FIXTURE=str(self.p),
            DEPLOY_USER="deploy", SSHD_CONFIG=str(self.base),
            DROP_IN_DIR=str(self.drop), STEP_DIR=str(STEP),
        )
        env.update(extra)
        result = subprocess.run(
            ["bash", "-c", "set -euo pipefail\n" + self.transaction],
            env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(self.base.read_bytes(), self.base_bytes)
        return result

    def calls(self):
        return [json.loads(line) for line in (self.p / "calls").read_text().splitlines()]

    def reloads(self):
        return [c for c in self.calls() if c[:2] == ["systemctl", "reload"]]

    def assert_preflight_failure(self, **extra):
        result = self.run_transaction(**extra)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse(self.dest.exists())
        self.assertFalse(any(c[0] == "install" for c in self.calls()))
        self.assertFalse(self.reloads())
        return result

    def test_fresh_install_and_unchanged_rerun(self):
        result = self.run_transaction()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.dest.read_bytes(), (STEP / self.dest.name).read_bytes())
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o644)
        self.assertEqual(self.drop.stat().st_mode & 0o777, 0o755)
        self.assertEqual(len(self.reloads()), 1)
        result = self.run_transaction()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("skipping SSH reload", result.stdout)
        self.assertEqual(len(self.reloads()), 1)

    def test_invalid_enrollment_before_writes(self):
        for data in (b"", b"# comment only\n", b"not a public key\n"):
            with self.subTest(data=data):
                self.key_file.write_bytes(data)
                self.assert_preflight_failure()
        self.key_file.unlink()
        self.assert_preflight_failure()

    def test_unsafe_key_modes_and_symlink(self):
        for path in (self.home, self.home / ".ssh", self.key_file):
            with self.subTest(path=path.name):
                old = path.stat().st_mode & 0o777
                path.chmod(0o777)
                self.assert_preflight_failure()
                path.chmod(old)
        self.key_file.unlink()
        self.key_file.symlink_to(self.key.with_suffix(".pub"))
        self.assert_preflight_failure()

    def test_unsupported_key_paths(self):
        for value in ("none", "/external/keys", ".ssh/authorized_keys2"):
            with self.subTest(value=value):
                self.assert_preflight_failure(KEY_PATH=value)

    def test_dns_and_wrong_owner_refused_before_writes(self):
        for fault in ("dns", "owner"):
            with self.subTest(fault=fault):
                self.assert_preflight_failure(FAULT=fault)

    def test_migration_and_unmarked_preservation(self):
        for name in LEGACY:
            (self.drop / name).write_text(f"# {MARKER}\nPasswordAuthentication yes\n")
        preserved = {
            "10-userlimit.conf": "# unmarked\nMaxSessions 3\n",
            "20-hardening.conf": "PasswordAuthentication no\n",
            "50-cloud-init.conf": "PasswordAuthentication yes\n",
            "99-local.conf": "# unrelated\n",
        }
        for name, text in preserved.items():
            (self.drop / name).write_text(text)
        result = self.run_transaction()
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in LEGACY:
            self.assertFalse((self.drop / name).exists())
        for name, text in preserved.items():
            self.assertEqual((self.drop / name).read_text(), text)

    def test_unmarked_legacy_is_not_removed(self):
        for name in LEGACY:
            (self.drop / name).write_text("# operator-owned\n")
        self.assertEqual(self.run_transaction().returncode, 0)
        for name in LEGACY:
            self.assertEqual((self.drop / name).read_text(), "# operator-owned\n")

    def test_unmarked_destination_and_legacy_symlink_refused(self):
        self.dest.write_text("# operator-owned\n")
        self.assertNotEqual(self.run_transaction().returncode, 0)
        self.assertEqual(self.dest.read_text(), "# operator-owned\n")
        self.dest.unlink()
        (self.drop / LEGACY[0]).symlink_to(self.base)
        self.assert_preflight_failure()

    def test_syntax_failure_restores_metadata_and_migration(self):
        old = f"# {MARKER}\nPasswordAuthentication no\n"
        self.dest.write_text(old)
        self.dest.chmod(0o640)
        self.drop.chmod(0o750)
        legacy = self.drop / LEGACY[0]
        legacy.write_text(old)
        legacy.chmod(0o600)
        os.utime(self.drop, ns=(1_600_000_000_000_000_000,) * 2)
        directory_mtime = self.drop.stat().st_mtime_ns
        file_mtime = self.dest.stat().st_mtime_ns
        result = self.run_transaction(FAULT="syntax")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.dest.read_text(), old)
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.drop.stat().st_mode & 0o777, 0o750)
        self.assertEqual(self.drop.stat().st_mtime_ns, directory_mtime)
        self.assertEqual(self.dest.stat().st_mtime_ns, file_mtime)
        self.assertEqual(legacy.read_text(), old)
        self.assertEqual(legacy.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.reloads())

    def test_absence_restored_on_validation_failure(self):
        self.drop.rmdir()
        result = self.run_transaction(FAULT="syntax")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.drop.exists())
        self.assertFalse(self.reloads())

    def test_every_policy_assertion_fails_before_activation(self):
        policy = (STEP / "00-bootstrap-sshd.conf").read_text()
        for line in policy.splitlines():
            if line.startswith("#"):
                continue
            key = line.split()[0].lower()
            with self.subTest(key=key):
                result = self.run_transaction(OVERRIDE=f"{key}=incorrect")
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.dest.exists())
                self.assertFalse(self.reloads())

    def test_access_restrictions_fail_closed(self):
        for override in (
            "authenticationmethods=publickey,password", "allowusers=other",
            "denyusers=dep*", "allowgroups=other", "denygroups=admins",
            "allowusers=deploy@host", "denyusers=!other",
        ):
            with self.subTest(override=override):
                result = self.run_transaction(OVERRIDE=override)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.dest.exists())
                self.assertFalse(self.reloads())

    def test_remote_and_root_context_assertions(self):
        for fault in ("remote", "root"):
            with self.subTest(fault=fault):
                result = self.run_transaction(
                    FAULT=fault, SSH_CONNECTION="192.0.2.1 2222 192.0.2.2 22"
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.dest.exists())
                self.assertFalse(self.reloads())
        contexts = [c[-1] for c in self.calls() if c[:2] == ["sshd", "-T"]]
        self.assertTrue(any("addr=::1," in c for c in contexts))
        self.assertTrue(any("addr=192.0.2.1," in c for c in contexts))
        self.assertTrue(any("user=root," in c for c in contexts))

    def test_invalid_remote_context_before_writes(self):
        for connection in (
            "bad", "192.0.2.1 0 192.0.2.2 22",
            "999.0.2.1 22 192.0.2.2 22", "192.0.2.1 22 192.0.2.2 65536",
        ):
            with self.subTest(connection=connection):
                self.assert_preflight_failure(SSH_CONNECTION=connection)

    def test_reload_and_health_failures_attempt_rollback_activation(self):
        for fault in ("reload", "health"):
            with self.subTest(fault=fault):
                before = len(self.reloads()) if (self.p / "calls").exists() else 0
                result = self.run_transaction(FAULT=fault)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.dest.exists())
                self.assertEqual(len(self.reloads()) - before, 2)
                # Reset command counters so each injection targets first activation.
                for name in ("reload", "health"):
                    (self.p / f"count-{name}").write_text("0")

    def test_rollback_activation_failure_retains_recovery_data(self):
        for fault in ("rollback-reload", "rollback-health", "rollback-syntax"):
            with self.subTest(fault=fault):
                result = self.run_transaction(FAULT=fault)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Recovery failed", result.stderr)
                self.assertTrue(list(self.p.glob(".bootstrap-ssh.*")))
                self.assertFalse(self.dest.exists())
                for name in ("reload", "health", "syntax"):
                    (self.p / f"count-{name}").write_text("0")

    def test_sshd_service_fallback_and_missing_service(self):
        result = self.run_transaction(SERVICE="sshd.service")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.reloads()[-1][-1], "sshd.service")
        result = self.run_transaction(SERVICE="missing.service")
        self.assertNotEqual(result.returncode, 0)

    def test_install_failure_never_activates(self):
        result = self.run_transaction(FAULT="install")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.reloads())

    def test_candidate_install_failure_removes_new_directory(self):
        self.drop.rmdir()
        result = self.run_transaction(FAULT="candidate")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.drop.exists())
        self.assertFalse(list(self.p.glob(".bootstrap-ssh.*")))
        self.assertFalse(self.reloads())

    def test_managed_and_directory_symlinks_refused(self):
        self.dest.symlink_to(self.base)
        self.assertNotEqual(self.run_transaction().returncode, 0)
        self.assertTrue(self.dest.is_symlink())
        self.assertFalse(self.reloads())
        self.dest.unlink()
        self.drop.rmdir()
        self.drop.symlink_to(self.home)
        self.assert_preflight_failure()

    def test_caught_interruption_rolls_back_activation(self):
        result = self.run_transaction(FAULT="signal")
        self.assertEqual(result.returncode, 143, result.stderr)
        self.assertFalse(self.dest.exists())
        self.assertEqual(len(self.reloads()), 2)
        self.assertFalse(list(self.p.glob(".bootstrap-ssh.*")))

    def test_failed_file_restoration_retains_original_snapshot(self):
        old = f"# {MARKER}\nPasswordAuthentication no\n"
        self.dest.write_text(old)
        result = self.run_transaction(FAULT="restore")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Recovery failed", result.stderr)
        snapshots = list(self.p.glob(".bootstrap-ssh.*"))
        self.assertEqual(len(snapshots), 1)
        self.assertEqual((snapshots[0] / "0").read_text(), old)
        self.assertEqual(len(self.reloads()), 1)

    def test_failed_atomic_rename_restores_directory_absence(self):
        self.drop.rmdir()
        result = self.run_transaction(FAULT="rename")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.drop.exists())
        self.assertFalse(list(self.p.glob(".bootstrap-ssh.*")))
        self.assertFalse(self.reloads())

    def test_uppercase_effective_log_level_and_ipv6_remote(self):
        result = self.run_transaction(
            OVERRIDE="loglevel=VERBOSE",
            SSH_CONNECTION="::1:2:3:4:5:6:7 2222 2001:db8::2 22",
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
