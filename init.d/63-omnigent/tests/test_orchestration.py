"""Real copied orchestration with fail-closed offline OS/upstream boundaries."""

import contextlib
import importlib.util
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

STEP = Path(__file__).resolve().parents[1]
ROOT = STEP.parents[1]


def executable(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    path.chmod(0o755)


def fixture():
    return json.loads((Path(os.environ["TEST_BIN"]) / "fixture.json").read_text())


def log(event, args):
    with open(os.environ["TEST_LOG"], "a") as output:
        output.write(
            json.dumps({"event": event, "args": args, "role": os.environ.get("USER")})
            + "\n"
        )


def boundary(command, args):
    """Allow exact host operations only; never fall through to real services."""
    data = fixture()
    root = Path(data["scratch"])
    if command == "python3" and str(root / "runtimes/python") in sys.argv[0]:
        command = "python"
    log(command, args)
    if command == "id":
        if args == ["-u"] and os.environ.get("OMNIGENT_TEST_ROOT_ID") == "1":
            print(0)
        elif len(args) == 2 and args[1] in ("omnigent", "omnigent-runner"):
            assert args[0] in ("-u", "-gn", "-nG")
            print(900 if args[0] == "-u" else args[1])
        else:
            os.execv("/usr/bin/id", ["id", *args])
    elif command == "getent":
        assert len(args) == 2
        kind, account = args
        if account == data["operator"]:
            os.execv("/usr/bin/getent", ["getent", *args])
        assert account in ("omnigent", "omnigent-runner")
        if kind == "passwd":
            print(f"{account}:x:900:900::/var/lib/{account}:/usr/sbin/nologin")
        else:
            assert kind == "group"
            print(f"{account}:x:900:")
    elif command == "passwd":
        assert args in (["-S", "omnigent"], ["-S", "omnigent-runner"])
        print(f"{args[1]} L synthetic")
    elif command in ("useradd", "usermod", "bwrap", "loginctl"):
        raise AssertionError(f"unexpected account/system operation {command}")
    elif command == "apt-get":
        assert args == [
            "install",
            "-y",
            "-o",
            "Dpkg::Options::=--force-confdef",
            "-o",
            "Dpkg::Options::=--force-confold",
            "bubblewrap",
        ]
    elif command == "runuser":
        assert args[:1] == ["-u"] and args[2:5] == ["--", "env", "-i"]
        account = args[1]
        assert account in ("omnigent", "omnigent-runner")
        variables = {}
        index = 5
        while index < len(args) and "=" in args[index]:
            name, value = args[index].split("=", 1)
            variables[name] = value
            index += 1
        assert "BOOTSTRAP_CONFIG_FILE" not in variables
        home = root / account
        assert variables["HOME"] == str(home)
        assert variables["USER"] == variables["LOGNAME"] == account
        for name, path in (
            ("TMPDIR", ".tmpdir"),
            ("OMNIGENT_CONFIG_HOME", "config"),
            ("OMNIGENT_DATA_DIR", "data"),
        ):
            assert variables[name] == str(home / path)
        invocation = args[index:]
        assert not any(
            data["repo"] in arg or data["human_home"] + "/bootstrap" in arg
            for arg in invocation
        )
        assert not any(
            arg.startswith(data["human_home"] + "/")
            and not arg.startswith(str(root) + "/")
            for arg in invocation
        )
        assert not any(
            name in variables
            for name in (
                "UNRELATED_SECRET",
                "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME",
                "OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD",
            )
        )
        assert not any("/init.d/" in arg for arg in invocation)
        if invocation[0] == "bash":
            assert invocation == ["bash", str(root / "helpers/user-run.sh"), "install"]
            assert variables["OMNIGENT_SERVICE_ROLE"] == (
                "server" if account == "omnigent" else "runner"
            )
        else:
            assert invocation[0] == str(
                home
                / "tools"
                / f"python-{data['python_version']}"
                / "omnigent/bin/python"
            )
            assert invocation[1] == str(root / "helpers/enroll_host.py")
            assert invocation[2] in ("wait", "reuse", "enroll", "verify")
            mode = invocation[2]
            server = (
                "https://omni.example.invalid"
                if "topology" in data
                else "http://127.0.0.1:6767"
            )
            expected = [invocation[0], invocation[1], mode, "--server", server]
            if mode == "invite":
                assert account == "omnigent"
                expected += [
                    "--server-input",
                    str(home / "config/.bootstrap-input.json"),
                ]
            elif mode == "wait":
                assert account == "omnigent"
            else:
                assert account == "omnigent-runner"
                expected += ["--username", "test-admin"]
                if mode == "enroll":
                    expected += ["--credentials-file", str(home / "config/.runner-invite")]
                    if data.get("replace_invite"):
                        target = home / "config/.runner-invite"
                        target.unlink()
                        target.symlink_to(root / "foreign-invite-target")
                        log("replace-invite", [])
            assert invocation == expected
        os.execv(
            "/usr/bin/env",
            ["env", "-i", *[f"{k}={v}" for k, v in variables.items()], *invocation],
        )
    elif command == "systemctl":
        if args in (
            ["daemon-reload"],
            ["enable", "omnigent.service", "omnigent-host.service"],
        ):
            return
        if args[:2] == ["is-active", "--quiet"]:
            assert args[2] in ("omnigent.service", "omnigent-host.service")
            sys.exit(0 if (root / (args[2] + ".active")).exists() else 3)
        if args[0] == "show":
            assert len(args) == 5 and args[2] == "-p" and args[4] == "--value"
            assert args[1] in ("omnigent.service", "omnigent-host.service")
            assert args[3] in ("FragmentPath", "DropInPaths", "MainPID")
            print(
                123
                if args[3] == "MainPID"
                else os.environ.get(
                    "FRAGMENT" if args[3] == "FragmentPath" else "DROPINS", ""
                )
            )
            return
        assert args[0] in ("start", "restart") and len(args) == 2
        assert args[1] in ("omnigent.service", "omnigent-host.service")
        (root / (args[1] + ".active")).touch()
        if args[1] == "omnigent-host.service":
            identity = root / "omnigent-runner/data/host-id"
            if not identity.exists():
                identity.write_text("synthetic-host-id")
                identity.chmod(0o600)
    elif command == "ss":
        assert args == ["-H", "-ltnp", "sport = :6767"]
        if os.environ.get("LISTENER"):
            print(os.environ["LISTENER"])
        elif (root / "omnigent.service.active").exists():
            unit = (root / "units/omnigent.service").read_text()
            host = unit.split(" server --host ")[1].split()[0]
            print(f'LISTEN 0 128 {host}:6767 0.0.0.0:* users:(("omni",pid=123,fd=3))')
    elif command == "systemd-analyze":
        assert len(args) == 2 and args[0] == "verify" and args[1].endswith(".service")
        os.execv("/usr/bin/systemd-analyze", ["systemd-analyze", *args])
    elif command == "uv":
        if args == ["--version"]:
            print("uv 0.8.13")
            return
        home = Path.home()
        tool = home / "tools" / f"python-{os.environ['OMNIGENT_PYTHON_VERSION']}"
        expected = {
            "UV_TOOL_DIR": str(tool),
            "UV_TOOL_BIN_DIR": str(tool / "bin"),
            "UV_CACHE_DIR": str(home / ".cache/uv"),
            "UV_PYTHON_INSTALL_DIR": str(root / "runtimes/python"),
            "UV_PYTHON_DOWNLOADS": "never",
            "npm_config_prefix": str(
                home / "cli" / f"node-v{os.environ['OMNIGENT_NODE_VERSION']}"
            ),
            "npm_config_cache": str(home / ".cache/npm"),
        }
        for name, value in expected.items():
            assert os.environ[name] == value, name
        assert "BOOTSTRAP_CONFIG_FILE" not in os.environ
        if args == ["tool", "list", "--no-config"]:
            if (tool / "omnigent/uv-receipt.toml").exists():
                print("omnigent v0.27.0")
            return
        assert args == [
            "tool",
            "install",
            "--no-config",
            "--upgrade",
            "--link-mode",
            "copy",
            "--managed-python",
            "--no-python-downloads",
            "--python",
            os.environ["OMNIGENT_PYTHON"],
            "omnigent",
        ]
        (tool / "omnigent/bin").mkdir(parents=True, exist_ok=True)
        if os.environ.get("INSTALL_FAIL") == "1" or home.name == data.get(
            "install_fail_role"
        ):
            (tool / "omnigent/interrupted").touch()
            sys.exit(1)
        for target in (tool / "bin/omni", tool / "omnigent/bin/python"):
            if not target.exists():
                shutil.copyfile(Path(os.environ["TEST_BIN"]) / "python", target)
                target.chmod(0o755)
        receipt = tool / "omnigent/uv-receipt.toml"
        if not receipt.exists():
            receipt.write_text('version = "0.27.0"\n')
        if not (tool / "omnigent/vendor").exists():
            shutil.copytree(
                Path(os.environ["TEST_BIN"]) / "vendor", tool / "omnigent/vendor"
            )
    elif command in ("python", "python3", "node", "npm", "omni"):
        if command == "node":
            assert args == ["--version"]
            print("v" + data["node_version"])
        elif command == "npm":
            assert args == ["prefix", "--global"]
            print(os.environ["npm_config_prefix"])
        elif command == "python" and args == ["--version"]:
            print("Python " + data["python_version"])
        elif command == "python" and args == [
            "-c",
            'import sys; sys.exit(not (sys.implementation.name == "cpython" and sys.version_info >= (3, 12)))',
        ]:
            return
        elif command == "python" and args and args[0].endswith(".py"):
            os.execv(
                data["interpreter"],
                [
                    data["interpreter"],
                    "-B",
                    str(Path(os.environ["TEST_BIN"]) / "test_orchestration.py"),
                    "--helper",
                    *args,
                ],
            )
        elif command == "python3":
            os.execv("/usr/bin/python3", ["python3", *args])
        else:
            raise AssertionError(f"unexpected runtime invocation {command} {args}")
    elif command in ("caddy-route", "firewall-rule", "ufw"):
        infrastructure(command, args, root, data)
    else:
        raise AssertionError(f"unmocked host operation {command}")


def infrastructure(command, args, root, data):
    assert os.environ.get("OMNIGENT_TEST_ROOT_ID") == "1"
    if command == "caddy-route":
        if args == ["topology", "--json"]:
            print(json.dumps(data["topology"]))
        elif args == ["list", "--json"]:
            print(json.dumps(data["routes"]))
        else:
            assert args[0] in ("validate-private", "register-private")
            assert args[1] == "omnigent" and len(args) == 3
            policy = json.loads(Path(args[2]).read_text())
            assert policy["hostname"] == "omni.example.invalid"
            assert policy["allowed_sources"] == []
    elif command == "firewall-rule":
        if args == ["list"]:
            print(json.dumps(data["registry"]))
        elif args == ["inspect", "omnigent", "--json"]:
            import time

            report = data["firewall"]
            report["observed_at"] = int(time.time())
            print(json.dumps(report))
        else:
            assert args[0] in ("validate", "preview", "add")
            assert args[1] == "omnigent" and len(args) == 3
            policy = json.loads(Path(args[2]).read_text())
            assert policy["purpose"] == "caddy_host_backend"
            assert policy["allowed_sources"] == ["172.24.0.2/32"]
    else:
        if args == ["status", "numbered"]:
            print("Status: active")
            if (root / "ufw-registered").exists():
                print(
                    "[ 1] 172.17.0.1 6767/tcp on br-edge ALLOW IN 172.24.0.2 # bootstrap Omnigent Caddy backend omnigent"
                )
        else:
            assert args == [
                "allow",
                "in",
                "on",
                "br-edge",
                "from",
                "172.24.0.2",
                "to",
                "172.17.0.1",
                "port",
                "6767",
                "proto",
                "tcp",
                "comment",
                "bootstrap Omnigent Caddy backend omnigent",
            ]
            (root / "ufw-registered").touch()


def load_helper(filename):
    sys.path.insert(0, str(Path(filename).parent))
    spec = importlib.util.spec_from_file_location(Path(filename).stem, filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def helper_main(args):
    """Execute helpers with mocked upstream APIs rather than fabricated verdicts."""
    filename = Path(args[0])
    root = Path(fixture()["scratch"])
    assert filename.parent == root / "helpers"
    assert "BOOTSTRAP_CONFIG_FILE" not in os.environ
    home = Path.home()
    assert home in (root / "omnigent", root / "omnigent-runner")
    assert os.environ["OMNIGENT_CONFIG_HOME"] == str(home / "config")
    sys.path.insert(0, str(filename.parent))
    sys.argv = args
    module = load_helper(filename)
    log("helper", args)
    with contextlib.ExitStack() as stack:
        if filename.name == "provision_codex.py":
            assert args[1:] == [
                "--node-bin",
                os.environ["OMNIGENT_NODE_BIN"],
                "--cli-prefix",
                os.environ["npm_config_prefix"],
            ]
            stack.enter_context(
                patch.object(module, "RUNTIME_STORE", root / "runtimes")
            )
            source = inspect.getsource(module.immutable_tree)
            assert source.count("metadata.st_uid != 0") == 1
            source = source.replace(
                "metadata.st_uid != 0", "metadata.st_uid not in (0, os.getuid())"
            )
            exec(source, module.__dict__)  # noqa: S102 - UID-only fixture substitution
            from omnigent.onboarding import harness_install as api

            prefix = Path(os.environ["npm_config_prefix"])
            target = prefix / "bin/codex"

            def installed(harness):
                assert harness == "openai"
                return target.exists()

            def install(harness):
                assert harness == "openai"
                package = prefix / "lib/node_modules/@openai/codex"
                package.mkdir(parents=True, mode=0o700)
                executable(package / "codex", "#!/bin/sh\nexit 0\n")
                target.symlink_to(package / "codex")
                log("native-install", [harness, str(prefix)])
                return SimpleNamespace(installed=True)

            stack.enter_context(patch.object(api, "harness_cli_installed", installed))
            stack.enter_context(
                patch.object(
                    api,
                    "harness_cli_binary",
                    lambda name: str(target) if installed(name) else None,
                )
            )
            stack.enter_context(patch.object(api, "try_install_harness_cli", install))
        elif filename.name == "provision_picker.py":
            vendor = (
                home
                / "tools"
                / f"python-{os.environ['OMNIGENT_PYTHON_VERSION']}"
                / "omnigent/vendor"
            )
            stack.enter_context(patch.object(module.sys, "prefix", str(vendor.parent)))
            original_find = module.importlib.util.find_spec
            stack.enter_context(
                patch.object(
                    module.importlib.util,
                    "find_spec",
                    lambda name: (
                        SimpleNamespace(origin=str(vendor / "__init__.py"))
                        if name == "omnigent"
                        else original_find(name)
                    ),
                )
            )
            original_version = module.importlib.metadata.version
            stack.enter_context(
                patch.object(
                    module.importlib.metadata,
                    "version",
                    lambda name: (
                        "0.27.0" if name == "omnigent" else original_version(name)
                    ),
                )
            )
        elif filename.name == "render_config.py":
            expected = [
                "--config",
                str(home / "config/config.yaml"),
                "--env-file",
                str(home / "config/env"),
                "--state",
                str(home / "config/.bootstrap-providers"),
                "--service-input",
                str(home / "config/.bootstrap-input.json"),
            ]
            if home.name == "omnigent-runner":
                expected.append("--no-admin-seed")
            assert args[1:] == expected
        elif filename.name == "enroll_host.py":
            enrollment_fixtures(module, stack, home)
        else:
            raise AssertionError("unexpected helper")
        result = module.main()
        if result:
            sys.exit(result)


def enrollment_fixtures(module, stack, home):
    import httpx
    from omnigent.host import identity

    from omnigent import cli_auth

    token_path = home / "data/auth_tokens.json"

    def entry(*args, **kwargs):
        return json.loads(token_path.read_text()) if token_path.exists() else {}

    def store(**kwargs):
        token_path.write_text(json.dumps(kwargs))
        token_path.chmod(0o600)

    stack.enter_context(
        patch.object(cli_auth, "load_token", lambda *a, **k: entry().get("token"))
    )
    stack.enter_context(
        patch.object(cli_auth, "refresh_stored_token", lambda *a, **k: None)
    )
    stack.enter_context(patch.object(cli_auth, "_load_entry", entry))
    stack.enter_context(patch.object(cli_auth, "store_token", store))
    stack.enter_context(
        patch.object(
            identity,
            "load_host_identity_if_present",
            lambda: (
                SimpleNamespace(host_id=(home / "data/host-id").read_text())
                if (home / "data/host-id").exists()
                else None
            ),
        )
    )

    def response(request):
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        if path == "/health":
            result = {"status": "ok"}
        elif path == "/auth/me":
            result = {
                "id": "test-admin",
                "is_admin": True,
            }
        elif path == "/auth/login":
            assert body["issue_refresh"] is True
            expected = "test-admin"
            assert body["username"] == expected
            result = {
                "user": {"id": expected, "is_admin": True},
                "token": "synthetic-jwt",
                "refresh_token": "synthetic-refresh",
            }
            log("login", [])
        elif path == "/auth/invite":
            assert home.name == "omnigent" and body == {"is_admin": False}
            data = fixture()
            if data.get("replace_invite"):
                target = Path(data["scratch"]) / "omnigent-runner/config/.runner-invite"
                target.unlink()
                target.symlink_to(Path(data["scratch"]) / "foreign-invite-target")
                log("replace-invite", [])
            log("invite", [])
            result = {"token": "synthetic-invite", "is_admin": False}
        elif path == "/auth/register":
            assert (
                home.name == "omnigent-runner" and body["invite"] == "synthetic-invite"
            )
            assert body["username"] == "omnigent-runner"
            log("register", [])
            result = {}
        else:
            assert (
                path == "/v1/hosts/synthetic-host-id" and home.name == "omnigent-runner"
            )
            result = {"status": "online"}
        return httpx.Response(200, json=result)

    client = httpx.Client

    def offline_client(*args, **kwargs):
        assert kwargs["trust_env"] is False
        return client(*args, **kwargs, transport=httpx.MockTransport(response))

    stack.enter_context(patch.object(module.httpx, "Client", offline_client))


class OrchestrationTests(unittest.TestCase):
    def setUp(self):
        self.assertNotEqual(os.geteuid(), 0, "never run this harness as root")
        self.addCleanup(os.umask, os.umask(0o022))
        self.scratch = Path(
            tempfile.mkdtemp(
                prefix="omnigent-orchestration-", dir=Path.home() / ".tmpdir"
            )
        )
        self.scratch.chmod(0o755)
        self.repo = self.scratch / "repo"
        self.bin = self.scratch / "bin"
        self.bin.mkdir()
        (self.repo / "init.d").mkdir(parents=True)
        shutil.copytree(ROOT / "init.d/lib", self.repo / "init.d/lib")
        shutil.copytree(STEP, self.repo / "init.d/63-omnigent")
        shutil.copyfile(
            ROOT / "example.bootstrap.conf.yml",
            self.repo / "example.bootstrap.conf.yml",
        )
        runner = (ROOT / "init.sh").read_text()
        needle = "if [[ $EUID -ne 0 ]];"
        self.assertEqual(runner.count(needle), 1)
        (self.repo / "init.sh").write_text(
            runner.replace(needle, "if [[ ${OMNIGENT_TEST_ROOT_ID:-0} != 1 ]];")
        )
        runtime = self.repo / "init.d/lib/runtime.py"
        self.assertTrue(runtime.exists(), "shared runtime validator required")
        source = runtime.read_text()
        self.assertEqual(source.count("info.st_uid != uid"), 1)
        source = source.replace(
            "info.st_uid != uid", "info.st_uid not in (0, os.getuid())"
        )
        # Simulate /opt-style external ancestry without changing the private host
        # HOME. Selected fixture directories/artifacts keep real mode checks.
        ancestors = {str(Path.home()), str(Path.home() / ".tmpdir")}
        injection = f"""
_fixture_lstat = Path.lstat
def _fixture_ancestors(path, *args, **kwargs):
    metadata = _fixture_lstat(path, *args, **kwargs)
    if str(path) in {ancestors!r}:
        fields = list(metadata)
        fields[0] |= 0o005
        return os.stat_result(fields)
    return metadata
Path.lstat = _fixture_ancestors
"""
        self.assertEqual(source.count("from pathlib import Path"), 1)
        source = source.replace(
            "from pathlib import Path", "from pathlib import Path\n" + injection
        )
        runtime.write_text(source)
        shutil.copyfile(
            STEP / "tests/test_orchestration.py", self.bin / "test_orchestration.py"
        )
        for command in (
            "id",
            "getent",
            "passwd",
            "useradd",
            "usermod",
            "runuser",
            "apt-get",
            "systemctl",
            "ss",
            "systemd-analyze",
            "uv",
            "python",
            "python3",
            "node",
            "npm",
            "omni",
            "caddy-route",
            "firewall-rule",
            "ufw",
            "bwrap",
            "loginctl",
        ):
            shutil.copyfile(STEP / "tests/mock", self.bin / command)
            (self.bin / command).chmod(0o755)
        import omnigent

        picker = load_helper(STEP / "provision_picker.py")
        for relative in picker.HASHES:
            target = self.bin / "vendor" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(omnigent.__file__).parent / relative, target)
            content = target.read_bytes()
            if relative == picker.MAIN:
                for suffix in (picker.PATCH, picker.PATCH_V2, picker.LEGACY_PATCH):
                    if content.endswith(suffix):
                        target.write_bytes(content[: -len(suffix)])
                        break
            elif relative == picker.FALLBACK and content == picker.NEW_FALLBACK:
                target.write_bytes(picker.OLD_FALLBACK)
        (self.bin / "vendor/__init__.py").touch()
        self.config = self.repo / "bootstrap.conf.yml"
        self.config.write_text(
            'capabilities:\n  omnigent: true\nversions:\n  python: "3.13"\n  uv: "0.8.13"\n  node: "22"\n'
        )
        (self.repo / ".env").write_text(
            "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME=test-admin\nOMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD=synthetic-password\nUNRELATED_SECRET=must-not-project\n"
        )
        self.logfile = self.scratch / "events.jsonl"
        self.logfile.touch()
        self.data = {
            "scratch": str(self.scratch),
            "repo": str(self.repo),
            "human_home": str(Path.home()),
            "interpreter": sys.executable,
            "operator": subprocess.check_output(
                ["/usr/bin/id", "-un"], text=True
            ).strip(),
            "python_version": "3.13.18",
            "node_version": "22.1.0",
        }
        self.runtime("3.13.18", "22.1.0")
        inherited = {
            name: value
            for name, value in os.environ.items()
            if name
            not in (
                "EE_PYTHON_VERSION",
                "EE_UV_VERSION",
                "EE_NODE_VERSION",
                "_EE_BOOTSTRAP_ENV_LOADED",
                "EE_ROOT",
                "INIT_ROOT",
                "SCRIPT_ROOT",
            )
        }
        self.env = dict(
            inherited,
            PATH=f"{self.bin}:/usr/bin:/bin",
            HOME=str(self.scratch / "operator"),
            TEST_BIN=str(self.bin),
            TEST_LOG=str(self.logfile),
            BOOTSTRAP_CONFIG_FILE=str(self.config),
            BOOTSTRAP_USER=self.data["operator"],
            OMNIGENT_TEST_ROOT_ID="1",
            OMNIGENT_TEST_MODE="1",
            OMNIGENT_TEST_DEPLOY_HOME=str(self.scratch / "operator"),
            OMNIGENT_TEST_SERVER_HOME=str(self.scratch / "omnigent"),
            OMNIGENT_TEST_RUNNER_HOME=str(self.scratch / "omnigent-runner"),
            OMNIGENT_SYSTEM_UNIT_DIR=str(self.scratch / "units"),
            OMNIGENT_TEST_STATE_DIR=str(self.scratch / "state"),
            OMNIGENT_TEST_RUNTIME_ROOT=str(self.scratch / "runtimes"),
            OMNIGENT_TEST_HELPER_DIR=str(self.scratch / "helpers"),
            OMNIGENT_CENTRAL_JSON=str(self.scratch / "central.json"),
            OMNIGENT_CADDY_ROUTE=str(self.bin / "caddy-route"),
            OMNIGENT_FIREWALL_RULE=str(self.bin / "firewall-rule"),
            OMNIGENT_UFW=str(self.bin / "ufw"),
            OMNIGENT_ACME_CONFIG=str(self.scratch / "acmedns.json"),
            TMPDIR=str(self.scratch),
            PYTHONDONTWRITEBYTECODE="1",
        )
        self.save_fixture()

    def save_fixture(self):
        (self.bin / "fixture.json").write_text(json.dumps(self.data))

    def runtime(self, python_version, node_version):
        store = self.scratch / "runtimes"
        uv = store / "uv/0.8.13/bin/uv"
        python = (
            store
            / "python"
            / f"cpython-{python_version}-linux-x86_64-gnu/bin/python3.13"
        )
        node = store / "node" / f"v{node_version}/bin"
        for target, command in (
            (uv, "uv"),
            (python, "python"),
            (node / "node", "node"),
            (node / "npm", "npm"),
        ):
            target.parent.mkdir(parents=True, exist_ok=True)
            version = {
                "uv": "uv 0.8.13",
                "python": f"Python {python_version}",
                "node": f"v{node_version}",
            }.get(command)
            executable(
                target,
                f"""#!/usr/bin/python3
import os
import sys
sys.dont_write_bytecode = True
if sys.argv[1:] == ["--version"]:
    assert os.environ["PATH"] == "/usr/bin:/bin"
    assert os.environ["HOME"] == "/"
    assert "BOOTSTRAP_CONFIG_FILE" not in os.environ
    print({version!r})
else:
    os.environ.setdefault("TEST_BIN", {str(self.bin)!r})
    os.environ.setdefault("TEST_LOG", {str(self.logfile)!r})
    sys.path.insert(0, os.environ["TEST_BIN"])
    from test_orchestration import boundary
    boundary({command!r}, sys.argv[1:])
""",
            )
        (store / "python.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "request": "3.13",
                    "version": python_version,
                    "uv_version": "0.8.13",
                    "uv": str(uv),
                    "python": str(python),
                    "install_dir": str(store / "python"),
                }
            )
        )
        (store / "node.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "request": "22",
                    "version": node_version,
                    "node_bin": str(node),
                }
            )
        )
        self.data.update(python_version=python_version, node_version=node_version)

    def run_root(self, success=True):
        self.save_fixture()
        result = subprocess.run(
            ["bash", str(self.repo / "init.sh"), "63-omnigent"],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        (self.scratch / "output").write_text(result.stdout + result.stderr)
        self.assertEqual(
            result.returncode == 0,
            success,
            result.stdout + result.stderr + f"\nScratch: {self.scratch}",
        )
        self.assertNotIn("synthetic-password", result.stdout + result.stderr)
        self.assertNotIn("must-not-project", result.stdout + result.stderr)
        self.assertNotIn("synthetic-jwt", result.stdout + result.stderr)
        self.assertNotIn("synthetic-refresh", result.stdout + result.stderr)
        self.assertNotIn("synthetic-invite", result.stdout + result.stderr)
        return result

    def events(self, event=None):
        records = [json.loads(line) for line in self.logfile.read_text().splitlines()]
        return (
            records
            if event is None
            else [row for row in records if row["event"] == event]
        )

    def no_mutations(self):
        for event in ("apt-get", "runuser", "useradd", "usermod"):
            self.assertEqual(self.events(event), [])
        self.assertFalse(any(row["args"][0] == "tool" for row in self.events("uv")))
        self.assertFalse((self.scratch / "helpers").exists())

    def test_missing_runtimes_refuse_before_mutations(self):
        (self.scratch / "runtimes/python.json").rename(
            self.scratch / "saved-python.json"
        )
        result = self.run_root(False)
        self.assertIn("15-python-runtime", result.stdout + result.stderr)
        self.no_mutations()

    def test_missing_node_refuses_before_mutations(self):
        (self.scratch / "runtimes/node.json").rename(self.scratch / "saved-node.json")
        result = self.run_root(False)
        self.assertIn("25-node-runtime", result.stdout + result.stderr)
        self.no_mutations()

    def test_inaccessible_selected_runtime_refuses_before_mutations(self):
        runtime = self.scratch / "runtimes/node/v22.1.0/bin/node"
        runtime.chmod(0o700)
        result = self.run_root(False)
        self.assertIn(
            "runtime path is not service-readable", result.stdout + result.stderr
        )
        self.no_mutations()

    def test_disabled_or_omitted_capability_skips_orchestration(self):
        for contents in ("capabilities:\n  omnigent: false\n", "capabilities:\n"):
            with self.subTest(contents=contents):
                self.config.write_text(contents)
                result = self.run_root()
                self.assertIn("capability not enabled", result.stdout + result.stderr)
                self.no_mutations()

    def test_two_identities_real_helpers_units_and_unchanged_rerun(self):
        self.run_root()
        self.assertEqual(self.events("invite"), [])
        self.assertEqual(self.events("register"), [])
        self.assertEqual(len(self.events("login")), 1)
        self.assertEqual(
            {row["role"] for row in self.events("helper")},
            {"omnigent", "omnigent-runner"},
        )
        self.assertEqual(len(self.events("systemd-analyze")), 2)
        helpers = self.scratch / "helpers"
        fragment = helpers / "server-config.yaml"
        self.assertEqual(fragment.read_bytes(),
                         (self.repo / "init.d/63-omnigent/server-config.yaml").read_bytes())
        self.assertEqual(fragment.stat().st_mode & 0o777, 0o644)
        self.assertEqual(
            (helpers / "user-run.sh").read_bytes(),
            (self.repo / "init.d/63-omnigent/user-run.sh").read_bytes(),
        )
        self.assertFalse((helpers / "tests").exists())
        helper_inventory = {
            path.name: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in helpers.iterdir()
        }
        for name, account in (
            ("omnigent.service", "omnigent"),
            ("omnigent-host.service", "omnigent-runner"),
        ):
            text = (self.scratch / "units" / name).read_text()
            self.assertIn(f"User={account}\nGroup={account}", text)
            self.assertNotIn("@", text)
            self.assertNotIn(".nvm", text)
            self.assertNotIn(str(self.repo), text)
            self.assertNotIn("BOOTSTRAP_CONFIG_FILE", text)
            self.assertIn("UV_PYTHON_DOWNLOADS=never", text)
            self.assertIn("ProtectHome=true", text)
            if name == "omnigent.service":
                self.assertNotIn("ExecStartPre=", text)
        state = self.scratch / "omnigent-runner/data"
        self.assertEqual((state / "auth_tokens.json").stat().st_mode & 0o777, 0o600)
        runner_env = self.scratch / "omnigent-runner/config/env"
        if runner_env.exists():
            self.assertEqual(runner_env.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("OMNIGENT_ACCOUNTS_INIT_ADMIN", runner_env.read_text())
            self.assertNotIn("UNRELATED_SECRET", runner_env.read_text())
        before = {
            path.name: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in state.iterdir()
        }
        self.logfile.write_text("")
        self.run_root()
        self.assertEqual(self.events("invite"), [])
        self.assertEqual(self.events("register"), [])
        self.assertFalse(
            any(
                row["args"][0] in ("daemon-reload", "restart", "start")
                for row in self.events("systemctl")
            )
        )
        self.assertEqual(
            before,
            {
                path.name: (path.read_bytes(), path.stat().st_mtime_ns)
                for path in state.iterdir()
            },
        )
        self.assertEqual(
            helper_inventory,
            {
                path.name: (path.read_bytes(), path.stat().st_mtime_ns)
                for path in helpers.iterdir()
            },
        )
        for account in ("omnigent", "omnigent-runner"):
            self.assertFalse(
                (self.scratch / account / "config/.bootstrap-input.json").exists()
            )
        self.assertFalse(
            (self.scratch / "omnigent-runner/config/.runner-invite").exists()
        )

    def test_fragment_change_restarts_only_server_and_converges(self):
        self.run_root()
        fragment = self.repo / "init.d/63-omnigent/server-config.yaml"
        server = self.scratch / "omnigent/config/config.yaml"
        runner = self.scratch / "state/runner.applied.sha256"
        before = runner.read_bytes()
        for change in (lambda text: text.replace("write_paths: ['.']",
                                                "write_paths: ['.', 'workspace']"),
                       lambda text: text + "\n# fingerprint-only change\n"):
            fragment.write_text(change(fragment.read_text()))
            self.logfile.write_text("")
            self.run_root()
            self.assertIn("workspace", server.read_text())
            self.assertEqual(before, runner.read_bytes())
            self.assertEqual([row["args"] for row in self.events("systemctl")
                              if row["args"][0] in ("restart", "start", "daemon-reload")],
                             [["restart", "omnigent.service"]])
            self.logfile.write_text("")
            self.run_root()
            self.assertFalse(any(row["args"][0] in ("restart", "start", "daemon-reload")
                                 for row in self.events("systemctl")))

    def test_unsafe_installed_fragment_refuses(self):
        helpers = self.scratch / "helpers"
        helpers.mkdir()
        fragment = helpers / "server-config.yaml"
        fragment.symlink_to(self.scratch / "absent-fragment")
        result = self.run_root(success=False)
        self.assertIn("Unsafe installed helper", result.stderr)
        self.assertTrue(fragment.is_symlink())
        self.assertFalse(self.events("helper"))

    def test_runtime_switch_retains_old_trees_and_restarts_both(self):
        self.run_root()
        old = [
            self.scratch / account / "tools/python-3.13.18"
            for account in ("omnigent", "omnigent-runner")
        ]
        identity = self.scratch / "omnigent-runner/data/host-id"
        before = identity.read_bytes()
        self.runtime("3.13.19", "22.2.0")
        self.logfile.write_text("")
        self.run_root()
        self.assertTrue(all(path.is_dir() for path in old))
        self.assertEqual(identity.read_bytes(), before)
        self.assertEqual(self.events("invite"), [])
        restarts = [
            row["args"]
            for row in self.events("systemctl")
            if row["args"][0] == "restart"
        ]
        self.assertEqual(
            restarts,
            [["restart", "omnigent.service"], ["restart", "omnigent-host.service"]],
        )

    def test_interrupted_install_does_not_activate_then_recovers(self):
        self.env["INSTALL_FAIL"] = "1"
        self.run_root(False)
        self.assertFalse((self.scratch / "units/omnigent.service").exists())
        self.assertEqual(self.events("invite"), [])
        self.env.pop("INSTALL_FAIL")
        self.run_root()
        self.assertEqual(self.events("invite"), [])
        self.assertEqual(len(self.events("login")), 1)

    def test_interrupted_active_runtime_switch_retains_restart_intent(self):
        self.run_root()
        self.runtime("3.13.19", "22.2.0")
        self.data["install_fail_role"] = "omnigent-runner"
        self.logfile.write_text("")
        self.run_root(False)
        self.assertFalse(
            any(row["args"][0] == "restart" for row in self.events("systemctl"))
        )
        self.data.pop("install_fail_role")
        self.logfile.write_text("")
        self.run_root()
        self.assertEqual(
            [
                row["args"]
                for row in self.events("systemctl")
                if row["args"][0] == "restart"
            ],
            [["restart", "omnigent.service"], ["restart", "omnigent-host.service"]],
        )
        self.assertEqual(self.events("invite"), [])

    def test_foreign_listener_refuses_before_mutations(self):
        self.env["LISTENER"] = (
            'LISTEN 0 128 127.0.0.1:6767 0.0.0.0:* users:(("foreign",pid=42,fd=3))'
        )
        result = self.run_root(False)
        self.assertIn("occupied; review manually", result.stdout + result.stderr)
        self.no_mutations()

    def test_foreign_unit_refuses_before_mutations(self):
        units = self.scratch / "units"
        units.mkdir()
        (units / "omnigent.service").write_text("[Service]\nExecStart=/bin/false\n")
        result = self.run_root(False)
        self.assertIn("Foreign omnigent.service", result.stdout + result.stderr)
        self.no_mutations()

    def test_unknown_protected_handoff_is_not_removed(self):
        target = self.scratch / "omnigent-runner/config/.runner-invite"
        target.parent.mkdir(parents=True, mode=0o700)
        target.write_text("unknown-operator-state")
        target.chmod(0o600)
        result = self.run_root(False)
        self.assertIn("Unexpected private handoff", result.stdout + result.stderr)
        self.assertEqual(target.read_text(), "unknown-operator-state")
        self.assertEqual(self.events("invite"), [])

    def test_unknown_private_input_is_preserved_before_mutations(self):
        target = self.scratch / "omnigent/config/.bootstrap-input.json"
        target.parent.mkdir(parents=True, mode=0o700)
        target.write_text("unknown-private-input")
        target.chmod(0o600)
        result = self.run_root(False)
        self.assertIn("Unexpected private handoff", result.stdout + result.stderr)
        self.assertEqual(target.read_text(), "unknown-private-input")
        self.no_mutations()

    def test_foreign_state_directory_refuses_without_repair(self):
        target = self.scratch / "state"
        target.mkdir(mode=0o755)
        result = self.run_root(False)
        self.assertIn(
            "Foreign policy state owner or mode", result.stdout + result.stderr
        )
        self.assertEqual(target.stat().st_mode & 0o777, 0o755)
        self.no_mutations()

    def test_replaced_invite_cannot_write_foreign_target(self):
        victim = self.scratch / "foreign-invite-target"
        victim.write_text("preserve-foreign-content")
        victim.chmod(0o600)
        self.data["replace_invite"] = True
        self.run_root(False)
        self.assertEqual(len(self.events("replace-invite")), 1)
        self.assertEqual(victim.read_text(), "preserve-foreign-content")
        self.assertTrue(
            (self.scratch / "omnigent-runner/config/.runner-invite").is_symlink()
        )
        self.assertFalse((self.scratch / "omnigent-host.service.active").exists())

    def integrated(self):
        self.config.write_text(
            self.config.read_text()
            + "omnigent:\n  caddy:\n    mode: required\n    hostname: omni.example.invalid\n"
        )
        (self.scratch / "central.json").write_text(
            json.dumps(
                {
                    "version": 2,
                    "available": True,
                    "container": {"name": "caddy", "network": "edge"},
                    "registration": {"cli": "/usr/local/bin/caddy-route"},
                    "firewall": {"cli": "/usr/local/sbin/firewall-rule"},
                    "status": {"running": True},
                }
            )
        )
        (self.scratch / "acmedns.json").write_text(
            '{"fulldomain":"acme-account.example.invalid"}'
        )
        self.data["topology"] = {
            "version": 1,
            "default_bridge_gateway": "172.17.0.1",
            "default_bridge_interface": "docker0",
            "caddy_network": "edge",
            "caddy_address": "172.24.0.2",
            "caddy_interface": "br-edge",
            "host_gateway": "172.17.0.1",
        }
        policy = {
            "version": 1,
            "app": "omnigent",
            "owner": "bootstrap",
            "purpose": "caddy_host_backend",
            "protocol": "tcp",
            "port": 6767,
            "ingress_interface": "br-edge",
            "allowed_sources": ["172.24.0.2/32"],
        }
        self.data["firewall"] = {
            "version": 1,
            "app": "omnigent",
            "status": "protected",
            "authoritative": True,
            "observed_at": 0,
            "policy": policy,
            "tombstone": False,
            "caller_identity": {"address": "172.24.0.2", "interface": "br-edge"},
            "pending_journal": False,
        }
        self.data["registry"] = {
            "version": 1,
            "status": "converged",
            "authoritative": True,
            "pending_journal": False,
            "desired": {"apps": {"omnigent": {"policy": policy, "tombstone": False}}},
        }
        self.data["routes"] = {
            "status": "effective",
            "pending_recovery": False,
            "pending_provision": False,
            "routes": [
                {
                    "app": "omnigent",
                    "version": 1,
                    "intent": "private",
                    "hostname": "omni.example.invalid",
                    "allowed_sources": [],
                    "upstream": {
                        "transport": "host_tcp",
                        "host": "172.17.0.1",
                        "port": 6767,
                    },
                }
            ],
        }

    def test_integrated_order_real_gate_and_valid_units(self):
        self.integrated()
        self.run_root()
        rows = self.events()
        positions = [
            next(
                index
                for index, row in enumerate(rows)
                if row["event"] == event and row["args"][0] == action
            )
            for event, action in (
                ("firewall-rule", "add"),
                ("ufw", "allow"),
                ("caddy-route", "register-private"),
                ("uv", "tool"),
            )
        ]
        self.assertEqual(positions, sorted(positions))
        unit = (self.scratch / "units/omnigent.service").read_text()
        self.assertIn("ExecStartPre=+/usr/bin/python3", unit)
        self.assertIn(str(self.scratch / "helpers/caddy_preflight.py"), unit)
        self.assertIn("server --host 172.17.0.1 --port 6767", unit)
        self.assertIn("--config /var/lib/omnigent/config/config.yaml", unit)
        self.assertEqual(len(self.events("systemd-analyze")), 2)
        self.logfile.write_text("")
        self.run_root()
        self.assertFalse(
            any(
                row["args"][0] in ("daemon-reload", "restart", "start")
                for row in self.events("systemctl")
            )
        )
        self.assertFalse(any(row["args"][0] == "allow" for row in self.events("ufw")))
        self.assertEqual(self.events("invite"), [])

    def test_foreign_route_refuses_before_tool_mutations(self):
        self.integrated()
        self.data["routes"]["routes"][0]["intent"] = "deny"
        result = self.run_root(False)
        self.assertIn(
            "Existing registration or identity drift", result.stdout + result.stderr
        )
        self.assertFalse(any(row["args"][0] == "tool" for row in self.events("uv")))
        self.assertEqual(self.events("runuser"), [])
        self.assertFalse(
            any(row["args"][0] == "add" for row in self.events("firewall-rule"))
        )

    def test_service_environment_cannot_taint_root_gate_projection(self):
        self.integrated()
        self.run_root()
        paths = [
            self.scratch / "state" / f"{role}.environment"
            for role in ("server", "runner")
        ]
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
        for account in ("omnigent", "omnigent-runner"):
            environment = self.scratch / account / "config/env"
            with environment.open("a") as output:
                output.write(
                    "LD_PRELOAD=/synthetic/foreign.so\nPYTHONPATH=/synthetic/foreign\n"
                )
            environment.chmod(0o600)
        self.logfile.write_text("")
        self.run_root()
        self.assertEqual(
            before,
            {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths},
        )
        for path in paths:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("LD_PRELOAD", path.read_text())
            self.assertNotIn("PYTHONPATH", path.read_text())
        for unit, role in (
            ("omnigent.service", "server"),
            ("omnigent-host.service", "runner"),
        ):
            text = (self.scratch / "units" / unit).read_text()
            self.assertIn(
                f"EnvironmentFile={self.scratch}/state/{role}.environment", text
            )
            self.assertNotIn("EnvironmentFile=-/var/lib", text)
            if role == "server":
                self.assertIn("ExecStartPre=+/usr/bin/python3 -I", text)
        self.assertEqual(self.events("invite"), [])


if __name__ == "__main__":
    if sys.argv[1:2] == ["--helper"]:
        helper_main(sys.argv[2:])
    else:
        unittest.main()
