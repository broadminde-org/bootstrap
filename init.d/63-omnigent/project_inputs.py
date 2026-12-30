"""Project pinned host inputs into private snapshots and root-owned environments.

Root runs this with trusted system Python/PyYAML and immutable helper code.
Importing this module or render_config never imports the service's Omnigent.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import os
import secrets
import stat

import render_config as renderer


class InputError(ValueError):
    """A screened private-input validation failure."""


def safe_input_reason(error: BaseException) -> str:
    """Report fixed remediation without exposing private values or parser text."""
    if isinstance(error, OSError):
        return "PRIVATE_IO: check file existence, no-follow access, ownership and permissions"
    if isinstance(error, json.JSONDecodeError):
        return "PRIVATE_JSON: repair malformed private JSON using protected projection"
    if type(error) is InputError:
        return {
            "Existing human account credentials are required.": "PRIVATE_ENROLLMENT: supply both existing human account credentials",
            "Enrollment handoff inode changed.": "PRIVATE_HANDOFF: stop and review changed enrollment handoff inode",
            "Invalid private inference binding.": "PRIVATE_INFERENCE: use only provider, default_model and model_allowlist bindings",
            "Invalid private inference model allowlist.": "PRIVATE_INFERENCE: default model must belong to a nonempty-string model allowlist",
            "Private input must be service-owned non-linked 0600.": "PRIVATE_OWNERSHIP: require service-owned single-link regular file mode 0600",
            "Private input directory must be service-owned 0700.": "PRIVATE_OWNERSHIP: require service-owned directory mode 0700",
        }.get(
            str(error),
            "PRIVATE_SCHEMA: check private envelope, role, provider and inference schema",
        )
    return "PRIVATE_VALIDATION: check provider references, paired credentials and selected configuration schema"


def configuration_section(configuration: object) -> dict:
    if not isinstance(configuration, dict) or set(configuration) != {"omnigent"}:
        raise InputError("Invalid private configuration envelope.")
    section = configuration["omnigent"]
    if not isinstance(section, dict) or set(section) != {"providers", "inference"}:
        raise InputError("Invalid private Omnigent configuration.")
    inference = section["inference"]
    if (
        not isinstance(inference, dict)
        or set(inference) - {"harnesses"}
        or not isinstance(inference.get("harnesses", {}), dict)
    ):
        raise InputError("Invalid private inference configuration.")
    for name, binding in inference.get("harnesses", {}).items():
        if (
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(binding, dict)
            or set(binding) - {"provider", "default_model", "model_allowlist"}
        ):
            raise InputError("Invalid private inference binding.")
        if not isinstance(binding.get("provider"), str):
            raise InputError("Private inference must select a provider.")
        default = binding.get("default_model")
        allowed = binding.get("model_allowlist")
        if default is not None and (
            not isinstance(default, str) or not default.strip()
        ):
            raise InputError("Invalid private inference default model.")
        if allowed is not None and (
            not isinstance(allowed, list)
            or any(not isinstance(model, str) or not model.strip() for model in allowed)
            or (default is not None and default not in allowed)
        ):
            raise InputError("Invalid private inference model allowlist.")
    renderer.reject_admin_refs(section)
    return section


def validate_snapshot(snapshot: object, role: str | None = None) -> dict:
    """Reject extra fields, unrelated environment and direct/aliased admin refs."""
    if (
        not isinstance(snapshot, dict)
        or set(snapshot) != {"schema", "role", "configuration", "environment"}
        or type(snapshot["schema"]) is not int
        or snapshot["schema"] != 1
        or snapshot["role"] not in ("server", "runner")
        or (role is not None and snapshot["role"] != role)
    ):
        raise InputError("Invalid private service input schema or role.")
    section = configuration_section(snapshot["configuration"])
    values = snapshot["environment"]
    if not isinstance(values, dict) or not all(
        isinstance(name, str)
        and renderer.ENV_REF_RE.fullmatch(f"env:{name}")
        and isinstance(value, str)
        for name, value in values.items()
    ):
        raise InputError("Invalid private environment mapping.")
    providers, resolved = renderer.ready_providers(
        section["providers"], values, environment={}
    )
    allowed = set(resolved)
    if snapshot["role"] == "server":
        seeds = set(values).intersection(renderer.ADMIN_ENV_NAMES)
        if seeds and seeds != set(renderer.ADMIN_ENV_NAMES):
            raise InputError("Private server seeds must be supplied together.")
        allowed.update(seeds)
    if set(values) - allowed:
        raise InputError("Private environment contains non-provider inputs.")
    for name, value in values.items():
        renderer.systemd_env_line(name, value)
        if "\x00" in value:
            raise InputError("Invalid private environment value.")
    skipped = set(section["providers"]) - set(providers)
    for binding in section["inference"].get("harnesses", {}).values():
        if (
            isinstance(binding, dict)
            and isinstance(binding.get("provider"), str)
            and binding["provider"] in skipped
        ):
            raise InputError("Inference references a skipped optional provider.")
    return snapshot


def open_private(path: str, *, write: bool = False) -> int:
    """Traverse without links and validate the opened inode, including as root.

    Root accepts only a non-root destination owner and root/that-owner ancestors.
    Service consumers require their own UID. Neither path may have writable
    foreign ancestors; files must already exist and have no other hard links.
    """
    if not os.path.isabs(path) or os.path.normpath(path) != path:
        raise InputError("Private input path must be absolute and normalized.")
    descriptor = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    ancestors = [os.fstat(descriptor)]
    try:
        components = path.split("/")[1:]
        for component in components[:-1]:
            child = os.open(
                component,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=descriptor,
            )
            os.close(descriptor)
            descriptor = child
            ancestors.append(os.fstat(descriptor))
        target = os.open(
            components[-1],
            (os.O_RDWR if write else os.O_RDONLY) | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=descriptor,
        )
        try:
            metadata = os.fstat(target)
            root_writer = write and os.geteuid() == 0
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_nlink != 1
                or stat.S_IMODE(metadata.st_mode) != 0o600
                or (
                    metadata.st_uid == 0
                    if root_writer
                    else metadata.st_uid != os.getuid()
                )
            ):
                raise InputError("Private input must be service-owned non-linked 0600.")
            for parent in ancestors:
                if (
                    parent.st_uid not in (0, metadata.st_uid)
                    or stat.S_IMODE(parent.st_mode) & 0o022
                ):
                    raise InputError("Unsafe private input ancestor ownership or mode.")
            if (
                ancestors[-1].st_uid != metadata.st_uid
                or stat.S_IMODE(ancestors[-1].st_mode) != 0o700
            ):
                raise InputError("Private input directory must be service-owned 0700.")
            return target
        except BaseException:
            os.close(target)
            raise
    finally:
        os.close(descriptor)


def unique_mapping(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError("Duplicate private JSON field.")
        result[key] = value
    return result


def load_service_input(path: str, *, role: str | None = None) -> dict:
    """Read the protected snapshot once; diagnostics never include its content."""
    try:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            descriptor = open_private(path)
            with os.fdopen(descriptor, encoding="utf-8") as handle:
                snapshot = json.load(handle, object_pairs_hook=unique_mapping)
            return validate_snapshot(snapshot, role)
    except (OSError, ValueError, TypeError, SystemExit) as exc:
        raise InputError(safe_input_reason(exc)) from exc


def project(bootstrap_conf: str) -> tuple[dict, dict]:
    """Resolve only selected-conf-adjacent dotenv and existing ambient precedence."""
    bootstrap = renderer.load_yaml_file(bootstrap_conf, "bootstrap conf")
    section = bootstrap.get("omnigent")
    if section is None:
        section = {}
    if not isinstance(section, dict):
        raise InputError("Omnigent configuration must be a mapping.")
    configuration = {
        "omnigent": {
            "providers": copy.deepcopy(
                {} if section.get("providers") is None else section["providers"]
            ),
            "inference": copy.deepcopy(section.get("inference", {})),
        }
    }
    configuration_section(configuration)
    dotenv = renderer.parse_dotenv(
        os.path.join(os.path.dirname(os.path.abspath(bootstrap_conf)), ".env")
    )
    _, values = renderer.ready_providers(configuration["omnigent"]["providers"], dotenv)
    runner = {
        "schema": 1,
        "role": "runner",
        "configuration": configuration,
        "environment": values,
    }
    server = copy.deepcopy(runner)
    server["role"] = "server"
    server["environment"].update(renderer.resolve_admin_env(dotenv))
    validate_snapshot(server, "server")
    validate_snapshot(runner, "runner")
    return server, runner


def write_snapshots(
    server: dict,
    runner: dict,
    server_output: str,
    runner_output: str,
    server_env_output: str | None = None,
    runner_env_output: str | None = None,
) -> None:
    """Publish trusted projection outputs, validating every destination first.

    Environment contents come only from the in-process trusted projection,
    never by reading the service-owned snapshot or renderer output files.
    """
    if bool(server_env_output) != bool(runner_env_output):
        raise InputError("Both root environment destinations are required together.")
    descriptors = []
    environments = []
    try:
        for path in (server_output, runner_output):
            descriptors.append(open_private(path, write=True))
        if server_env_output:
            for path in (server_env_output, runner_env_output):
                environments.append(open_root_environment(path))
        first, second = [os.fstat(fd) for fd in descriptors]
        if (first.st_dev, first.st_ino) == (second.st_dev, second.st_ino) or (
            os.geteuid() == 0 and first.st_uid == second.st_uid
        ):
            raise InputError("Service input destinations must be separate identities.")
        metadata = [os.fstat(fd) for fd in descriptors]
        metadata.extend(os.fstat(fd) for fd, _, _ in environments)
        if len({(item.st_dev, item.st_ino) for item in metadata}) != len(metadata):
            raise InputError("Projection destinations must not alias one another.")
        contents = [
            json.dumps(
                value, ensure_ascii=True, sort_keys=True, allow_nan=False
            ).encode("utf-8")
            + b"\n"
            for value in (server, runner)
        ]
        environment_contents = (
            [
                "".join(
                    renderer.systemd_env_line(name, snapshot["environment"][name])
                    + "\n"
                    for name in sorted(snapshot["environment"])
                ).encode("utf-8")
                for snapshot in (server, runner)
            ]
            if environments
            else []
        )
        for descriptor, content in zip(descriptors, contents):
            os.lseek(descriptor, 0, os.SEEK_SET)
            with os.fdopen(os.dup(descriptor), "rb") as handle:
                if handle.read() == content:
                    continue
            os.lseek(descriptor, 0, os.SEEK_SET)
            with os.fdopen(os.dup(descriptor), "wb") as handle:
                handle.write(content)
                handle.flush()
                os.ftruncate(descriptor, len(content))
                os.fsync(descriptor)
        for destination, content in zip(environments, environment_contents):
            publish_environment(destination, content)
    finally:
        for descriptor in descriptors:
            os.close(descriptor)
        for descriptor, parent, _ in environments:
            os.close(descriptor)
            os.close(parent)


def write_runner(runner: dict, output: str, environment_output: str | None) -> None:
    """Project only the native runner; no coordinator provider snapshot exists."""
    validate_snapshot(runner, "runner")
    descriptor = open_private(output, write=True)
    environment = None
    try:
        if environment_output:
            environment = open_root_environment(environment_output)
            first, second = os.fstat(descriptor), os.fstat(environment[0])
            if (first.st_dev, first.st_ino) == (second.st_dev, second.st_ino):
                raise InputError("Projection destinations must not alias.")
        content = json.dumps(runner, sort_keys=True, allow_nan=False).encode() + b"\n"
        os.lseek(descriptor, 0, os.SEEK_SET)
        with os.fdopen(os.dup(descriptor), "wb") as handle:
            handle.write(content)
            handle.flush()
            os.ftruncate(descriptor, len(content))
            os.fsync(descriptor)
        if environment:
            content = "".join(
                renderer.systemd_env_line(name, value) + "\n"
                for name, value in sorted(runner["environment"].items())
            ).encode()
            publish_environment(environment, content)
    finally:
        os.close(descriptor)
        if environment:
            os.close(environment[0])
            os.close(environment[1])


def open_root_environment(path: str) -> tuple[int, int, str]:
    """Pin a precreated root-private file and its safe publication directory.

    Real root requires UID 0 throughout. Non-root offline callers may use their
    own private directories beneath root/own-UID ancestors, without an override.
    """
    if not os.path.isabs(path) or os.path.normpath(path) != path:
        raise InputError("Root environment path must be absolute and normalized.")
    owner = os.geteuid()
    parent = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    target = None
    try:
        components = path.split("/")[1:]
        for component in components[:-1]:
            metadata = os.fstat(parent)
            if metadata.st_uid not in (0, owner) or metadata.st_mode & 0o022:
                raise InputError("Unsafe root environment ancestor.")
            child = os.open(
                component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
            )
            os.close(parent)
            parent = child
        metadata = os.fstat(parent)
        if metadata.st_uid != owner or stat.S_IMODE(metadata.st_mode) != 0o700:
            raise InputError("Root environment directory must be owner-private 0700.")
        target = os.open(
            components[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
        )
        metadata = os.fstat(target)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != owner
            or stat.S_IMODE(metadata.st_mode) != 0o600
            or metadata.st_nlink != 1
        ):
            raise InputError("Root environment must be owner-private non-linked 0600.")
        return target, parent, components[-1]
    except BaseException:
        if target is not None:
            os.close(target)
        os.close(parent)
        raise


def publish_environment(
    destination: tuple[int, int, str],
    content: bytes,
    *,
    mode: int = 0o600,
    group: int | None = None,
) -> None:
    """Compare before atomically replacing an exact-whitelist environment file."""
    descriptor, parent, name = destination
    if group is not None:
        expected = os.fstat(descriptor)
        actual = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if (actual.st_dev, actual.st_ino, actual.st_nlink) != (
            expected.st_dev,
            expected.st_ino,
            1,
        ):
            raise InputError("Coordinator publication inode changed.")
    with os.fdopen(os.dup(descriptor), "rb") as handle:
        if handle.read() == content and (
            group is None or stat.S_IMODE(os.fstat(descriptor).st_mode) == mode
        ):
            return
    candidate = ".environment-" + secrets.token_hex(16)
    temporary = os.open(
        candidate,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
        dir_fd=parent,
    )
    try:
        with os.fdopen(temporary, "wb") as handle:
            if group is not None:
                os.fchown(handle.fileno(), -1, group)
            os.fchmod(handle.fileno(), mode)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if group is not None:
            expected = os.fstat(descriptor)
            actual = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if (actual.st_dev, actual.st_ino, actual.st_nlink) != (
                expected.st_dev,
                expected.st_ino,
                1,
            ):
                raise InputError("Coordinator publication inode changed.")
        os.replace(candidate, name, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)
    finally:
        try:
            os.unlink(candidate, dir_fd=parent)
        except FileNotFoundError:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap-conf", required=True)
    parser.add_argument("--server-output")
    parser.add_argument("--runner-output")
    parser.add_argument("--server-env-output")
    parser.add_argument("--runner-env-output")
    parser.add_argument("--enrollment-output")
    parser.add_argument("--enrollment-inode")
    parser.add_argument("--enrollment-username", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        if (
            args.server_output
            or args.runner_output
            or args.server_env_output
            or args.runner_env_output
        ):
            parser.error("--check does not accept output paths")
    elif not args.runner_output:
        parser.error("--runner-output is required")
    if args.server_env_output and not args.server_output:
        parser.error("--server-env-output requires --server-output")
    if args.server_output and bool(args.server_env_output) != bool(
        args.runner_env_output
    ):
        parser.error("server and runner environment outputs must be paired")
    try:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            server, runner = project(args.bootstrap_conf)
            credentials = server["environment"]
            username = (
                credentials.get("OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME", "")
                .strip()
                .lower()
            )
            password = credentials.get("OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD", "")
            if (args.enrollment_output or args.enrollment_username) and (
                not username or not password
            ):
                raise InputError("Existing human account credentials are required.")
            if args.enrollment_output:
                descriptor = open_private(args.enrollment_output, write=True)
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    metadata = os.fstat(handle.fileno())
                    if args.enrollment_inode != f"{metadata.st_dev}:{metadata.st_ino}":
                        raise InputError("Enrollment handoff inode changed.")
                    json.dump({"username": username, "password": password}, handle)
            if not args.check:
                if args.server_output:
                    write_snapshots(
                        server,
                        runner,
                        args.server_output,
                        args.runner_output,
                        args.server_env_output,
                        args.runner_env_output,
                    )
                else:
                    write_runner(runner, args.runner_output, args.runner_env_output)
    except (Exception, SystemExit) as error:  # noqa: BLE001 -- private CLI boundary.
        parser.exit(
            1,
            "ERROR: Private service input projection failed validation. "
            + safe_input_reason(error)
            + ".\n",
        )
    if args.enrollment_username:
        print(username)


if __name__ == "__main__":
    main()
