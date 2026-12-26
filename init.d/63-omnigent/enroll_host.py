"""Enroll the persistent worker inside the deploy-user boundary only."""

import argparse
import logging
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

import httpx

from render_config import check_target, parse_dotenv


class EnrollmentError(RuntimeError):
    """A screened operator-facing failure, without upstream diagnostics."""


def manager(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["systemctl", "--user", *args], capture_output=True, text=True, timeout=20,
    )


def enroll(server: str, dotenv: str, omni: str,
           worker_path: str | None = None) -> None:
    from omnigent import cli, cli_auth
    from omnigent.host.identity import load_host_identity_if_present
    from omnigent.host.service import _systemd_unit, _atomic_write

    native_keys = {"PATH", "HOME", "TMPDIR", "PYTHONPATH", "DBUS_SESSION_BUS_ADDRESS",
                   "LANG", "LOGNAME", "SHELL", "USER", "XDG_RUNTIME_DIR"}
    native_environment = {}
    unit = Path.home() / ".config/systemd/user/omnigent-host.service"
    check_target(str(unit))
    ancestor = unit
    while True:
        try:
            metadata = ancestor.lstat()
        except FileNotFoundError:
            pass
        else:
            if (metadata.st_uid != os.getuid() or ancestor.is_symlink()
                    or (ancestor != unit and not ancestor.is_dir())):
                raise EnrollmentError("Foreign worker unit ownership or ancestor; review manually.")
        if ancestor == Path.home():
            break
        ancestor = ancestor.parent
    fragment = manager("show", unit.name, "-p", "FragmentPath", "--value")
    dropins = manager("show", unit.name, "-p", "DropInPaths", "--value")
    if fragment.returncode or dropins.returncode:
        raise EnrollmentError("Cannot inspect worker service.")
    if fragment.stdout.strip() not in ("", str(unit)) or dropins.stdout.strip():
        raise EnrollmentError("Foreign worker service or drop-ins; review manually.")
    if unit.exists():
        lines = unit.read_text().splitlines()
        commands = [shlex.split(line[10:]) for line in lines
                    if line.startswith("ExecStart=")]
        expected = [sys.executable, "-P", "-m", "omnigent.host.service_entry",
                    "--server", server]
        if commands != [expected] or "Description=Omnigent host" not in lines:
            raise EnrollmentError("Foreign worker service or conflicting server; review manually.")
        allowed = {"[Unit]", "[Service]", "[Install]", "Description=Omnigent host",
                   "Wants=network-online.target", "After=network-online.target",
                   "Type=simple", "Restart=on-failure", "RestartPreventExitStatus=78 143",
                   "RestartSec=10s", "WantedBy=default.target",
                   "EnvironmentFile=-%h/.omnigent/env",
                   "# bootstrap-managed: init.d/63-omnigent worker"}
        for line in lines:
            if not line or line in allowed or line.startswith("ExecStart="):
                continue
            if line.startswith("Environment="):
                values = shlex.split(line[len("Environment="):])
                if values and all(v.split("=", 1)[0] in native_keys
                       and "=" in v for v in values):
                    native_environment.update(v.split("=", 1) for v in values)
                    continue
            raise EnrollmentError("Foreign worker unit directives; review manually.")
    elif manager("is-active", "--quiet", unit.name).returncode == 0:
        raise EnrollmentError("Active worker has no native unit; review manually.")
    for record in cli._list_daemon_records():
        if cli._daemon_owner_is_live(record) and (
            not unit.exists() or record.target != cli._normalize_daemon_target(server)
        ):
            raise EnrollmentError("Existing live worker daemon; review manually without replacement.")

    credentials = parse_dotenv(dotenv)
    username = credentials.get("OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME", "")
    password = credentials.get("OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD", "")
    if not username or not password:
        raise EnrollmentError("Adjacent pinned-config .env requires both existing admin credentials.")
    with httpx.Client(base_url=server, timeout=5, trust_env=False) as client:
        for attempt in range(40):
            try:
                response = client.get("/health")
                healthy = response.status_code == 200 and response.json().get("status") == "ok"
            except (httpx.HTTPError, ValueError):
                healthy = False
            if healthy:
                break
            if attempt == 39:
                raise EnrollmentError("Selected worker endpoint is not healthy; check HTTPS/DNS or server readiness.")
            time.sleep(0.5)

        token = cli_auth.load_token(server, min_remaining_seconds=60)
        if not token:
            token = cli_auth.refresh_stored_token(server, timeout=5)
        response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}) if token else None
        entry = cli_auth._load_entry(server) or {}
        if response is None or response.status_code == 401 or not entry.get("refresh_token"):
            response = client.post(
                "/auth/login", headers=cli._client_identity_headers(),
                json={"username": username, "password": password, "issue_refresh": True},
            )
            if response.status_code != 200:
                raise EnrollmentError("Admin login failed; seed credentials must match the live account.")
            body = response.json()
            if body["user"]["id"] != username.strip().lower() or not body.get("refresh_token"):
                raise EnrollmentError("Admin login identity or refresh grant is invalid.")
            token = body["token"]
            cli_auth.store_token(
                server_url=server, token=token, user_id=body["user"]["id"],
                expires_at=time.time() + float(body.get("expires_in", 8 * 3600)),
                refresh_token=body["refresh_token"],
            )
            response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        if response.status_code != 200:
            raise EnrollmentError("Cannot validate stored admin authentication.")
        account = response.json()
        if account.get("id") != username.strip().lower() or account.get("is_admin") is not True:
            raise EnrollmentError("Stored authentication is not the configured admin; review manually.")

        identity = load_host_identity_if_present()
        previous_id = identity.host_id if identity else None
        unit_changed = False
        if worker_path is not None:
            if any(c in worker_path for c in ('\n', '\r', '%', '"', '\\')):
                raise EnrollmentError("Unsafe worker PATH.")
            # Retain screened native session essentials, never ambient secrets.
            # The provider renderer remains the sole owner of credentials.
            content = _systemd_unit(
                command=[sys.executable, "-P", "-m", "omnigent.host.service_entry",
                         "--server", server],
                environment={**native_environment, "PATH": worker_path},
            ).replace(b"Type=simple\n", b"Type=simple\nEnvironmentFile=-%h/.omnigent/env\n")
            content = b"# bootstrap-managed: init.d/63-omnigent worker\n" + content
            unit_changed = not unit.exists() or unit.read_bytes() != content
            if unit_changed:
                with tempfile.TemporaryDirectory(dir=Path.home() / ".tmpdir") as scratch:
                    candidate = Path(scratch) / unit.name
                    candidate.write_bytes(content)
                    verified = subprocess.run(
                        ["systemd-analyze", "--user", "verify", str(candidate)],
                        capture_output=True, text=True, timeout=20,
                    )
                    if verified.returncode:
                        raise EnrollmentError("Rendered worker unit failed verification; retained existing unit.")
                _atomic_write(unit, content)
            # Retry may follow a failed reload after the file was committed.
            if manager("daemon-reload").returncode:
                raise EnrollmentError("Worker daemon reload failed.")
        if unit.exists():
            result = manager("enable", "--now", unit.name)
        else:
            result = subprocess.run(
                [omni, "host", "enable", "--server", server, "--non-interactive"],
                capture_output=True, text=True, timeout=60,
                env={**os.environ, "TMPDIR": str(Path.home() / ".tmpdir")},
            )
        if result.returncode:
            raise EnrollmentError("Worker service activation failed; inspect the deploy-user journal privately.")
        # Every successful enrollment repairs stale state after an earlier
        # failed health/auth/reconciliation run, without persistent bookkeeping.
        if manager("restart", unit.name).returncode:
            raise EnrollmentError("Worker restart failed; inspect the deploy-user journal privately.")
        for attempt in range(60):
            identity = load_host_identity_if_present()
            if identity:
                if previous_id and identity.host_id != previous_id:
                    raise EnrollmentError("Worker identity changed unexpectedly; review manually.")
                token = cli_auth.load_token(server) or cli_auth.refresh_stored_token(server, timeout=5)
                response = client.get(
                    f"/v1/hosts/{quote(identity.host_id, safe='')}",
                    headers={"Authorization": f"Bearer {token}"},
                )
                if response.status_code == 200 and response.json().get("status") == "online":
                    if manager("is-active", "--quiet", unit.name).returncode == 0:
                        print("Persistent worker authenticated and connected to selected server.")
                        return
            if attempt < 59:
                time.sleep(0.5)
        raise EnrollmentError("Worker did not connect; inspect the deploy-user journal privately.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True)
    parser.add_argument("--dotenv", required=True)
    parser.add_argument("--omni", required=True)
    parser.add_argument("--worker-path", required=True)
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.exit(1, "ERROR: Worker enrollment must run as the deploy user.\n")
    # Upstream diagnostics and response bodies may contain credential material.
    logging.disable(logging.CRITICAL)
    try:
        enroll(args.server, args.dotenv, args.omni, args.worker_path)
    except EnrollmentError as exc:
        parser.exit(1, f"ERROR: {exc}\n")
    except Exception:
        parser.exit(1, "ERROR: Worker enrollment failed; inspect authentication and user service privately.\n")


if __name__ == "__main__":
    main()
