"""Authenticate the intended human account and verify its persistent local host."""

import argparse
import json
import logging
import os
import stat
import time
from pathlib import Path
from urllib.parse import quote

import httpx

LOGIN_REQUIRED = 3


class EnrollmentError(RuntimeError):
    """A screened operator-facing failure, without upstream diagnostics."""


class LoginRequired(EnrollmentError):
    """No reusable human grant exists; a protected login handoff is required."""


def wait_for_health(client: httpx.Client) -> None:
    for attempt in range(40):
        try:
            response = client.get("/health")
            healthy = (
                response.status_code == 200 and response.json().get("status") == "ok"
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


def runner_token(
    client: httpx.Client, server: str, cli_auth: object, username: str = ""
) -> str | None:
    """Return the configured human grant, refusing cross-account state."""
    runner_token_path()
    entry = cli_auth._load_entry(server) or {}
    if entry and entry.get("user_id") != username:
        raise EnrollmentError(
            "Stored authentication belongs to another account; reviewed operator migration required."
        )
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
    if account.get("id") != username or account.get("is_admin") is not True:
        raise EnrollmentError(
            "Stored authentication is not the configured human admin; reviewed operator migration required."
        )
    entry = cli_auth._load_entry(server) or {}
    if not entry.get("refresh_token"):
        return None
    check_existing_host(client, token)
    return token


def check_existing_host(client: httpx.Client, token: str) -> None:
    """Refuse cross-owner registration before host service activation."""
    from omnigent.host.identity import load_host_identity_if_present

    identity = load_host_identity_if_present()
    if identity is not None:
        response = client.get(
            f"/v1/hosts/{quote(identity.host_id, safe='')}",
            headers={"Authorization": f"Bearer {token}"},
        )
        if response.status_code != 200:
            raise EnrollmentError(
                f"Existing host lookup returned HTTP {response.status_code}; "
                "host is inaccessible or cross-owner; reviewed operator "
                "migration required; preserve host ID."
            )


def runner_token_path() -> Path:
    configured = os.environ.get("OMNIGENT_DATA_DIR", "")
    if (
        not configured
        or not os.path.isabs(configured)
        or os.path.normpath(configured) != configured
    ):
        raise EnrollmentError(
            "OMNIGENT_DATA_DIR must be an absolute private runner path."
        )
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
        if (
            not stat.S_ISDIR(metadata.st_mode)
            or metadata.st_uid not in (0, os.getuid())
            or metadata.st_mode & 0o022
        ):
            raise EnrollmentError("Runner data directory ancestor is unsafe.")
    target = data_dir / "auth_tokens.json"
    try:
        metadata = target.lstat()
    except FileNotFoundError:
        return target
    if (
        not stat.S_ISREG(metadata.st_mode)
        or metadata.st_uid != os.getuid()
        or stat.S_IMODE(metadata.st_mode) != 0o600
        or metadata.st_nlink != 1
    ):
        raise EnrollmentError("Runner token destination is unsafe; review manually.")
    return target


def enroll_runner(server: str, credentials_file: str, username: str) -> None:
    """Reuse human auth or log in to the existing account without registration."""
    from omnigent import cli, cli_auth

    token_path = runner_token_path()
    with httpx.Client(base_url=server, timeout=5, trust_env=False) as client:
        wait_for_health(client)
        if runner_token(client, server, cli_auth, username):
            print("Runner authentication reused.")
            return
        from project_inputs import open_private, unique_mapping

        with os.fdopen(open_private(credentials_file), encoding="utf-8") as handle:
            credentials = json.load(handle, object_pairs_hook=unique_mapping)
        if (
            not isinstance(credentials, dict)
            or set(credentials) != {"username", "password"}
            or credentials["username"] != username
            or not isinstance(credentials["password"], str)
            or not credentials["password"]
        ):
            raise EnrollmentError("Invalid protected human enrollment credentials.")
        response = client.post(
            "/auth/login",
            headers=cli._client_identity_headers(),
            json={
                "username": username,
                "password": credentials["password"],
                "issue_refresh": True,
            },
        )
        credentials.clear()
        if response.status_code != 200:
            raise EnrollmentError(
                "Existing human account login failed; seed credentials must match the live account."
            )
        body = response.json()
        if (
            body.get("user", {}).get("id") != username
            or body["user"].get("is_admin") is not True
            or not body.get("token")
            or not body.get("refresh_token")
        ):
            raise EnrollmentError("Runner login identity or refresh grant is invalid.")
        check_existing_host(client, body["token"])
        cli_auth.store_token(
            server_url=server,
            token=body["token"],
            user_id=username,
            expires_at=time.time() + float(body.get("expires_in", 8 * 3600)),
            refresh_token=body["refresh_token"],
        )
        descriptor = os.open(token_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != os.getuid()
                or metadata.st_nlink != 1
            ):
                raise EnrollmentError(
                    "Persisted runner token file is unsafe; review manually."
                )
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
        runner_token_path()
        response = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {body['token']}"}
        )
        if response.status_code != 200:
            raise EnrollmentError(
                "Cannot validate newly persisted runner authentication."
            )
        account = response.json()
        if account.get("id") != username or account.get("is_admin") is not True:
            raise EnrollmentError(
                "New authentication is not the configured human admin; review manually."
            )
        print("Runner authentication enrolled.")


def verify_runner(server: str, username: str = "") -> None:
    """Poll the existing human-owned host without changing its local identity."""
    from omnigent.host.identity import load_host_identity_if_present

    from omnigent import cli_auth

    identity = load_host_identity_if_present()
    host_id = identity.host_id if identity is not None else None
    with httpx.Client(base_url=server, timeout=5, trust_env=False) as client:
        wait_for_health(client)
        if not runner_token(client, server, cli_auth, username):
            raise EnrollmentError("Usable configured human authentication is missing.")
        for attempt in range(60):
            identity = load_host_identity_if_present()
            if host_id is None and identity is None:
                if attempt < 59:
                    time.sleep(0.5)
                continue
            if host_id is None:
                host_id = identity.host_id
            if identity is None or identity.host_id != host_id:
                raise EnrollmentError(
                    "Runner host identity changed unexpectedly; review manually."
                )
            token = cli_auth.load_token(server) or cli_auth.refresh_stored_token(
                server, timeout=5
            )
            if not token:
                raise EnrollmentError(
                    "Runner authentication expired during verification."
                )
            response = client.get(
                f"/v1/hosts/{quote(host_id, safe='')}",
                headers={"Authorization": f"Bearer {token}"},
            )
            if response.status_code in (403, 404, 409):
                raise EnrollmentError(
                    f"Existing host lookup returned HTTP {response.status_code}; "
                    "host is inaccessible or cross-owner; reviewed operator "
                    "migration required; preserve host ID."
                )
            if (
                response.status_code == 200
                and response.json().get("status") == "online"
            ):
                print("Persistent runner host authenticated and connected.")
                return
            if attempt < 59:
                time.sleep(0.5)
    raise EnrollmentError(
        "Runner host did not connect; inspect its private service journal."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="mode", required=True)

    enroll_parser = subparsers.add_parser(
        "enroll",
        help="as omnigent-runner, reuse or log in to the existing human account",
    )
    enroll_parser.add_argument("--server", required=True)
    enroll_parser.add_argument("--credentials-file", required=True)
    enroll_parser.add_argument("--username", required=True)

    wait_parser = subparsers.add_parser(
        "wait", help="wait for the selected server health"
    )
    wait_parser.add_argument("--server", required=True)

    reuse_parser = subparsers.add_parser(
        "reuse", help="validate existing configured human authentication"
    )
    reuse_parser.add_argument("--server", required=True)
    reuse_parser.add_argument("--username", required=True)

    verify_parser = subparsers.add_parser(
        "verify", help="as omnigent-runner, verify the existing host"
    )
    verify_parser.add_argument("--server", required=True)
    verify_parser.add_argument("--username", required=True)

    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.exit(1, "ERROR: Enrollment phases must run as their service accounts.\n")
    logging.disable(logging.CRITICAL)
    try:
        if args.mode == "wait":
            with httpx.Client(
                base_url=args.server, timeout=5, trust_env=False
            ) as client:
                wait_for_health(client)
        elif args.mode == "reuse":
            from omnigent import cli_auth

            with httpx.Client(
                base_url=args.server, timeout=5, trust_env=False
            ) as client:
                wait_for_health(client)
                if not runner_token(client, args.server, cli_auth, args.username):
                    raise LoginRequired("No reusable human authentication.")
                print("Runner authentication reused.")
        elif args.mode == "enroll":
            enroll_runner(args.server, args.credentials_file, args.username)
        else:
            verify_runner(args.server, args.username)
    except LoginRequired as exc:
        parser.exit(LOGIN_REQUIRED, f"NOTICE: {exc}\n")
    except EnrollmentError as exc:
        parser.exit(1, f"ERROR: {exc}\n")
    except Exception:  # noqa: BLE001 -- upstream diagnostics may contain secrets.
        parser.exit(
            1,
            "ERROR: Omnigent enrollment phase failed; inspect private service state.\n",
        )


if __name__ == "__main__":
    main()
