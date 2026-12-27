"""Create non-admin runner credentials and verify its persistent host."""

import argparse
import logging
import os
import secrets
import stat
import time
from pathlib import Path
from urllib.parse import quote

import httpx

RUNNER_USERNAME = "omnigent-runner"
INVITE_REQUIRED = 3


class EnrollmentError(RuntimeError):
    """A screened operator-facing failure, without upstream diagnostics."""


class InviteRequired(EnrollmentError):
    """No reusable runner grant exists and no protected invite was supplied."""


def wait_for_health(client: httpx.Client) -> None:
    for attempt in range(40):
        try:
            response = client.get("/health")
            healthy = (
                response.status_code == 200
                and response.json().get("status") == "ok"
            )
        except (httpx.HTTPError, ValueError):
            healthy = False
        if healthy:
            return
        if attempt < 39:
            time.sleep(0.5)
    raise EnrollmentError(
        "Selected runner endpoint is not healthy; check HTTPS/DNS or server readiness."
    )


def create_invite(server: str, server_input: str) -> None:
    """Authenticate the existing admin and emit one non-admin invite."""
    from project_inputs import load_service_input

    credentials = load_service_input(server_input, role="server")["environment"]

    username = credentials.get("OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME", "")
    password = credentials.get("OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD", "")
    if not username or not password:
        raise EnrollmentError(
            "Private server input requires both existing admin credentials."
        )
    username = username.strip().lower()

    from omnigent import cli, cli_auth

    with httpx.Client(base_url=server, timeout=5, trust_env=False) as client:
        wait_for_health(client)
        token = cli_auth.load_token(server, min_remaining_seconds=60)
        if not token:
            token = cli_auth.refresh_stored_token(server, timeout=5)
        response = (
            client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
            if token
            else None
        )
        if response is None or response.status_code == 401:
            response = client.post(
                "/auth/login",
                headers=cli._client_identity_headers(),
                json={
                    "username": username,
                    "password": password,
                    "issue_refresh": True,
                },
            )
            if response.status_code != 200:
                raise EnrollmentError(
                    "Admin login failed; seed credentials must match the live account."
                )
            body = response.json()
            if body["user"]["id"] != username or not body.get("refresh_token"):
                raise EnrollmentError("Admin login identity or refresh grant is invalid.")
            token = body["token"]
            cli_auth.store_token(
                server_url=server,
                token=token,
                user_id=body["user"]["id"],
                expires_at=time.time() + float(body.get("expires_in", 8 * 3600)),
                refresh_token=body["refresh_token"],
            )
            response = client.get(
                "/auth/me", headers={"Authorization": f"Bearer {token}"}
            )
        if response.status_code != 200:
            raise EnrollmentError("Cannot validate stored admin authentication.")
        account = response.json()
        if account.get("id") != username or account.get("is_admin") is not True:
            raise EnrollmentError(
                "Stored authentication is not the configured admin; review manually."
            )

        response = client.post(
            "/auth/invite",
            headers={"Authorization": f"Bearer {token}"},
            json={"is_admin": False},
        )
        if response.status_code not in (200, 201):
            raise EnrollmentError("Non-admin runner invite creation failed.")
        body = response.json()
        invite = body.get("token")
        if not valid_secret(invite) or body.get("is_admin") is not False:
            raise EnrollmentError("Server returned an invalid runner invite.")
        print(invite)


def valid_secret(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and not any(character.isspace() for character in value)
    )


def runner_token(client: httpx.Client, server: str, cli_auth: object) -> str | None:
    """Return a reusable ordinary runner grant, or None when enrollment is needed."""
    runner_token_path()
    token = cli_auth.load_token(server, min_remaining_seconds=60)
    if not token:
        token = cli_auth.refresh_stored_token(server, timeout=5)
    runner_token_path()
    if not token:
        return None
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    if response.status_code == 401:
        return None
    if response.status_code != 200:
        raise EnrollmentError("Cannot validate stored runner authentication.")
    account = response.json()
    if (
        account.get("id") != RUNNER_USERNAME
        or account.get("is_admin") is not False
    ):
        raise EnrollmentError(
            "Stored authentication is not the ordinary omnigent-runner account; review manually."
        )
    entry = cli_auth._load_entry(server) or {}
    if not entry.get("refresh_token"):
        return None
    return token


def runner_token_path() -> Path:
    configured = os.environ.get("OMNIGENT_DATA_DIR", "")
    if (not configured or not os.path.isabs(configured)
            or os.path.normpath(configured) != configured):
        raise EnrollmentError("OMNIGENT_DATA_DIR must be an absolute private runner path.")
    data_dir = Path(configured)
    try:
        metadata = data_dir.lstat()
    except FileNotFoundError as exc:
        raise EnrollmentError("OMNIGENT_DATA_DIR does not exist.") from exc
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or data_dir.is_symlink()
        or metadata.st_uid != os.getuid()
        or stat.S_IMODE(metadata.st_mode) != 0o700
    ):
        raise EnrollmentError("Runner data directory ownership or type is unsafe.")
    for parent in data_dir.parents:
        metadata = parent.lstat()
        if (not stat.S_ISDIR(metadata.st_mode)
                or metadata.st_uid not in (0, os.getuid())
                or metadata.st_mode & 0o022):
            raise EnrollmentError("Runner data directory ancestor is unsafe.")
    target = data_dir / "auth_tokens.json"
    try:
        metadata = target.lstat()
    except FileNotFoundError:
        return target
    if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_nlink != 1):
        raise EnrollmentError("Runner token destination is unsafe; review manually.")
    return target


def read_invite(filename: str) -> str:
    """Read a single-use invite only from a protected owner-private file."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        descriptor = os.open(filename, flags)
    except OSError as exc:
        raise EnrollmentError("Cannot open the protected runner invite file.") from exc
    with os.fdopen(descriptor, "r", encoding="utf-8") as source:
        metadata = os.fstat(source.fileno())
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600
            or metadata.st_nlink != 1
        ):
            raise EnrollmentError(
                "Runner invite must be a non-linked 0600 file owned by omnigent-runner."
            )
        content = source.read(4097)
    if len(content) > 4096:
        raise EnrollmentError("Protected runner invite file is too large.")
    invite = content.strip()
    if not valid_secret(invite):
        raise EnrollmentError("Protected runner invite file is invalid.")
    return invite


def enroll_runner(server: str, invite_file: str | None = None) -> None:
    """Reuse runner auth or register and persist a fresh ordinary grant."""
    from omnigent import cli, cli_auth

    token_path = runner_token_path()
    with httpx.Client(base_url=server, timeout=5, trust_env=False) as client:
        wait_for_health(client)
        if runner_token(client, server, cli_auth):
            print("Runner authentication reused.")
            return
        if invite_file is None:
            raise InviteRequired(
                "No reusable runner authentication; create a protected non-admin invite."
            )

        invite = read_invite(invite_file)
        password = secrets.token_urlsafe(48)
        response = client.post(
            "/auth/register",
            headers=cli._client_identity_headers(),
            json={
                "username": RUNNER_USERNAME,
                "password": password,
                "invite": invite,
            },
        )
        if response.status_code not in (200, 201):
            raise EnrollmentError(
                "Runner registration failed; review an existing account or invite privately."
            )
        response = client.post(
            "/auth/login",
            headers=cli._client_identity_headers(),
            json={
                "username": RUNNER_USERNAME,
                "password": password,
                "issue_refresh": True,
            },
        )
        password = ""
        if response.status_code != 200:
            raise EnrollmentError(
                "Runner account was created but login failed; operator review is required."
            )
        body = response.json()
        if (
            body.get("user", {}).get("id") != RUNNER_USERNAME
            or body["user"].get("is_admin") is not False
            or not body.get("token")
            or not body.get("refresh_token")
        ):
            raise EnrollmentError("Runner login identity or refresh grant is invalid.")
        cli_auth.store_token(
            server_url=server,
            token=body["token"],
            user_id=RUNNER_USERNAME,
            expires_at=time.time() + float(body.get("expires_in", 8 * 3600)),
            refresh_token=body["refresh_token"],
        )
        descriptor = os.open(token_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            metadata = os.fstat(descriptor)
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
                    or metadata.st_nlink != 1):
                raise EnrollmentError("Persisted runner token file is unsafe; review manually.")
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
        runner_token_path()
        response = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {body['token']}"}
        )
        if response.status_code != 200:
            raise EnrollmentError("Cannot validate newly persisted runner authentication.")
        account = response.json()
        if (
            account.get("id") != RUNNER_USERNAME
            or account.get("is_admin") is not False
        ):
            raise EnrollmentError("New runner authentication is not non-admin; review manually.")
        print("Runner authentication enrolled.")


def verify_runner(server: str) -> None:
    """Poll the existing runner-owned host using only runner credentials."""
    from omnigent.host.identity import load_host_identity_if_present

    from omnigent import cli_auth

    identity = load_host_identity_if_present()
    host_id = identity.host_id if identity is not None else None
    with httpx.Client(base_url=server, timeout=5, trust_env=False) as client:
        wait_for_health(client)
        if not runner_token(client, server, cli_auth):
            raise EnrollmentError("Usable ordinary runner authentication is missing.")
        for attempt in range(60):
            identity = load_host_identity_if_present()
            if host_id is None and identity is None:
                if attempt < 59:
                    time.sleep(0.5)
                continue
            if host_id is None:
                host_id = identity.host_id
            if identity is None or identity.host_id != host_id:
                raise EnrollmentError("Runner host identity changed unexpectedly; review manually.")
            token = cli_auth.load_token(server) or cli_auth.refresh_stored_token(
                server, timeout=5
            )
            if not token:
                raise EnrollmentError("Runner authentication expired during verification.")
            response = client.get(
                f"/v1/hosts/{quote(host_id, safe='')}",
                headers={"Authorization": f"Bearer {token}"},
            )
            if response.status_code == 200 and response.json().get("status") == "online":
                print("Persistent runner host authenticated and connected.")
                return
            if attempt < 59:
                time.sleep(0.5)
    raise EnrollmentError("Runner host did not connect; inspect its private service journal.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="mode", required=True)

    invite_parser = subparsers.add_parser(
        "invite", help="as omnigent, print one non-admin invite"
    )
    invite_parser.add_argument("--server", required=True)
    invite_parser.add_argument("--server-input", required=True)

    enroll_parser = subparsers.add_parser(
        "enroll", help="as omnigent-runner, reuse or create runner credentials"
    )
    enroll_parser.add_argument("--server", required=True)
    enroll_parser.add_argument("--invite-file")

    wait_parser = subparsers.add_parser("wait", help="wait for the selected server health")
    wait_parser.add_argument("--server", required=True)

    reuse_parser = subparsers.add_parser(
        "reuse", help="validate existing ordinary runner authentication"
    )
    reuse_parser.add_argument("--server", required=True)

    verify_parser = subparsers.add_parser(
        "verify", help="as omnigent-runner, verify the existing host"
    )
    verify_parser.add_argument("--server", required=True)

    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.exit(1, "ERROR: Enrollment phases must run as their service accounts.\n")
    logging.disable(logging.CRITICAL)
    try:
        if args.mode == "invite":
            create_invite(args.server, args.server_input)
        elif args.mode == "wait":
            with httpx.Client(base_url=args.server, timeout=5, trust_env=False) as client:
                wait_for_health(client)
        elif args.mode == "reuse":
            from omnigent import cli_auth
            with httpx.Client(base_url=args.server, timeout=5, trust_env=False) as client:
                wait_for_health(client)
                if not runner_token(client, args.server, cli_auth):
                    raise InviteRequired("No reusable runner authentication.")
                print("Runner authentication reused.")
        elif args.mode == "enroll":
            enroll_runner(args.server, args.invite_file)
        else:
            verify_runner(args.server)
    except InviteRequired as exc:
        parser.exit(INVITE_REQUIRED, f"NOTICE: {exc}\n")
    except EnrollmentError as exc:
        parser.exit(1, f"ERROR: {exc}\n")
    except Exception:  # noqa: BLE001 -- upstream diagnostics may contain secrets.
        parser.exit(
            1,
            "ERROR: Omnigent enrollment phase failed; inspect private service state.\n",
        )


if __name__ == "__main__":
    main()
