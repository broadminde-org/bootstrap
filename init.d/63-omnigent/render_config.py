"""Render bootstrap-managed Omnigent providers and server sandbox policy.

Part of init.d/63-omnigent's deploy-user phase. Runs with the omnigent uv
tool's own interpreter (PyYAML and the omnigent package are guaranteed present
there).

Reads `omnigent.providers` and optional `omnigent.inference.harnesses` from the
resolved bootstrap conf
(which lib/conf.sh's flat awk reader cannot represent), deep-merges the owned
provider entries into ~/.omnigent/config.yaml (preserving all unrelated
content), renders the referenced secret environment into a 0600 env file for
the systemd unit's EnvironmentFile=, and validates the merged result with
omnigent's own parser before anything is written.

Ownership: the set of provider names managed here is recorded in the state
file. A provider dropped from the bootstrap conf is removed from config.yaml
on the next run; providers never managed by bootstrap are preserved. The env
file is wholly owned and fully re-rendered each run.
Harness binding ownership uses a sibling state file with the `.inference` suffix;
unmanaged bindings are preserved and dropped owned bindings are removed.

Secrets: values come from the process environment, the repo-root .env (parsed,
never shell-sourced), or a protected provider JSON handoff. Normal rendering
writes secrets only to the 0600 env file. --export-env emits provider-only JSON
on stdout for redirection to a protected handoff file, never operator logs.

Output: human-readable summary lines plus a final machine line for run.sh:
    RESULT: unchanged
    RESULT: changed config.yaml env .bootstrap-providers
Exit 0 on success, 1 on any validation/resolution failure (nothing written).
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import json
import os
import re
import stat
import sys
import tempfile

import yaml

VALID_KINDS = {"key", "gateway", "local"}
VALID_FAMILIES = {"anthropic", "openai", "gemini"}
VALID_WIRE_API = {"responses", "chat"}
FAMILY_FIELDS = {
    "base_url",
    "api_key",
    "api_key_ref",
    "auth_command",
    "wire_api",
    "models",
    "pricing",
    "context_window",
    "max_output_tokens",
}
PROVIDER_FIELDS = {"kind", "default"} | VALID_FAMILIES
NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")
ENV_REF_RE = re.compile(r"^env:([A-Za-z_][A-Za-z0-9_]*)$")
VAR_RE = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
SAFE_ENV_VALUE = re.compile(r"^[A-Za-z0-9._/:@%+=,^-]+$")
ADMIN_ENV_NAMES = (
    "OMNIGENT_ACCOUNTS_INIT_ADMIN_USERNAME",
    "OMNIGENT_ACCOUNTS_INIT_ADMIN_PASSWORD",
)
SANDBOX_POLICY_NAME = "admin__bootstrap_sandbox"


def die(message: str) -> SystemExit:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def load_yaml_file(path: str, what: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except OSError as exc:
        die(f"cannot read {what} {path}: {exc}")
    except yaml.YAMLError as exc:
        die(f"invalid YAML in {what} {path}: {exc}")
    if data is None:
        return {}
    if not isinstance(data, dict):
        die(f"{what} {path} must be a YAML mapping")
    return data


def load_server_policy() -> dict:
    fragment = load_yaml_file(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "server-config.yaml"),
        "server config fragment",
    )
    policies = fragment.get("policies")
    if (set(fragment) != {"policies", "tools"} or not isinstance(policies, dict)
            or set(policies) != {SANDBOX_POLICY_NAME}):
        die("server config fragment must contain tools and the owned sandbox policy")
    policy = policies[SANDBOX_POLICY_NAME]
    if (not isinstance(policy, dict) or set(policy) != {"type", "function"}
            or policy["type"] != "function"):
        die("server config fragment sandbox policy must be a function")
    function = policy["function"]
    if (not isinstance(function, dict) or set(function) != {"path", "arguments"}
            or function["path"] != "omnigent.policies.builtins.safety.enforce_sandbox"
            or not isinstance(function["arguments"], dict)
            or not function["arguments"]):
        die("server config fragment must configure the built-in sandbox function")
    arguments = function["arguments"]
    if (set(arguments) != {"sandbox_type", "allow_network", "write_paths",
                          "read_paths", "env_passthrough"}
            or not isinstance(arguments["sandbox_type"], str)
            or not arguments["sandbox_type"]
            or not isinstance(arguments["allow_network"], bool)
            or any(not isinstance(arguments[name], list)
                   or not all(isinstance(value, str) for value in arguments[name])
                   for name in ("write_paths", "read_paths", "env_passthrough"))):
        die("server config fragment must explicitly configure all sandbox grants")
    return policy


def parse_dotenv(path: str) -> dict:
    """Parse KEY=VALUE lines (optional 'export', quotes, # comments).

    Parsed, never shell-sourced. The first entry for a duplicate key wins.
    """
    values: dict = {}
    if not os.path.isfile(path):
        return values
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError as exc:
        die(f"cannot read .env {path}: {exc}")
    for lineno, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if not match:
            continue  # not a simple assignment; ignore like a parser would
        key, value = match.group(1), match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key not in values:
            values[key] = value
    return values


def load_provider_input(path: str) -> dict:
    """Read a lossless provider-only handoff from a protected private file."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, encoding="utf-8") as handle:
            metadata = os.fstat(handle.fileno())
            if (not stat.S_ISREG(metadata.st_mode)
                    or metadata.st_uid != os.getuid()
                    or stat.S_IMODE(metadata.st_mode) != 0o600
                    or metadata.st_nlink != 1):
                die("provider input must be a non-linked owner-private 0600 file")
            values = json.load(handle)
    except (OSError, ValueError):
        die("cannot read protected provider JSON input")
    if not isinstance(values, dict) or not all(
        isinstance(name, str) and ENV_REF_RE.fullmatch(f"env:{name}")
        and isinstance(value, str) for name, value in values.items()
    ):
        die("provider input must be a JSON mapping of environment names to strings")
    reject_admin_refs([f"env:{name}" for name in values])
    return values


def reject_admin_refs(value: object) -> None:
    """Reject seeds under either spelling accepted by resolve_env."""
    references = set()

    def collect_refs(item: object) -> None:
        if isinstance(item, dict):
            for child in item.values():
                collect_refs(child)
        elif isinstance(item, list):
            for child in item:
                collect_refs(child)
        elif isinstance(item, str):
            match = ENV_REF_RE.match(item)
            if match:
                references.add(match.group(1))
            references.update(v for ref in VAR_RE.findall(item) for v in ref if v)

    collect_refs(value)
    if any(candidate in ADMIN_ENV_NAMES for name in references
           for candidate in (name, f"OMNIGENT_{name}")):
        die("provider configuration references administrator seed credentials")


def validate_providers(providers: object) -> dict:
    if not isinstance(providers, dict):
        die("omnigent.providers must be a mapping of provider name to definition")
    needed_env: set = set()
    defaults_claimed: dict = {}
    for name, entry in providers.items():
        if not isinstance(name, str) or not NAME_RE.match(name):
            die(f"invalid provider name: {name!r}")
        if not isinstance(entry, dict):
            die(f"provider {name}: definition must be a mapping")
        unknown = set(entry) - PROVIDER_FIELDS
        if unknown:
            die(f"provider {name}: unsupported keys: {sorted(unknown)}")
        kind = entry.get("kind")
        if kind not in VALID_KINDS:
            die(f"provider {name}: kind must be one of {sorted(VALID_KINDS)} "
                "(subscription/databricks/cli-config/bedrock require interactive setup)")
        default = entry.get("default")
        if default is not None and not isinstance(default, (bool, str, list)):
            die(f"provider {name}: default must be true/false, a family name, or a list")
        if isinstance(default, list) and not all(isinstance(f, str) for f in default):
            die(f"provider {name}: default list entries must be family names")
        families = [f for f in entry if f in VALID_FAMILIES]
        if not families:
            die(f"provider {name}: needs at least one family block "
                f"({', '.join(sorted(VALID_FAMILIES))})")
        claimed = set()
        if default is True:
            claimed = set(families) - {"gemini"}
        elif isinstance(default, str):
            claimed = {default}
        elif isinstance(default, list):
            claimed = set(default)
        for family in claimed:
            if family in defaults_claimed:
                die(f"providers {defaults_claimed[family]} and {name} both claim "
                    f"default for family {family}")
            defaults_claimed[family] = name
        for family in families:
            block = entry[family]
            if not isinstance(block, dict):
                die(f"provider {name}: {family} block must be a mapping")
            unknown_fields = set(block) - FAMILY_FIELDS
            if unknown_fields:
                die(f"provider {name}.{family}: unsupported keys: {sorted(unknown_fields)}")
            base_url = block.get("base_url")
            if not isinstance(base_url, str) or not base_url.strip():
                die(f"provider {name}.{family}: base_url is required")
            needed_env.update(v for ref in VAR_RE.findall(base_url) for v in ref if v)
            creds = [k for k in ("api_key", "api_key_ref", "auth_command") if block.get(k)]
            if len(creds) != 1:
                die(f"provider {name}.{family}: exactly one of api_key, api_key_ref, "
                    "auth_command is required")
            api_key_ref = block.get("api_key_ref")
            if api_key_ref is not None:
                match = ENV_REF_RE.match(str(api_key_ref))
                if not match:
                    die(f"provider {name}.{family}: api_key_ref must be env:VAR "
                        "(keychain refs require interactive setup)")
                needed_env.add(match.group(1))
            api_key = block.get("api_key")
            if api_key is not None:
                if not isinstance(api_key, str):
                    die(f"provider {name}.{family}: api_key must be a string")
                if kind != "local" and not VAR_RE.search(api_key):
                    die(f"provider {name}.{family}: api_key must be an env variable "
                        "reference for key/gateway providers; use api_key_ref: env:VAR")
                needed_env.update(v for ref in VAR_RE.findall(api_key) for v in ref if v)
            wire_api = block.get("wire_api")
            if wire_api is not None and wire_api not in VALID_WIRE_API:
                die(f"provider {name}.{family}: wire_api must be one of {sorted(VALID_WIRE_API)}")
            models = block.get("models")
            if models is not None and (not isinstance(models, dict) or not all(
                    isinstance(k, str) and isinstance(v, str) for k, v in models.items()
                )):
                die(f"provider {name}.{family}: models must map tier names to model ids")
            for int_field in ("context_window", "max_output_tokens"):
                value = block.get(int_field)
                if value is not None and (not isinstance(value, int) or value <= 0):
                    die(f"provider {name}.{family}: {int_field} must be a positive integer")
            pricing = block.get("pricing")
            if pricing is not None and (not isinstance(pricing, dict) or not all(
                    isinstance(v, (int, float)) and v >= 0 for v in pricing.values()
                )):
                die(f"provider {name}.{family}: pricing values must be non-negative numbers")
    return needed_env


def resolve_env(names: set, dotenv: dict, *, allow_missing: bool = False,
                environment: dict | None = None) -> dict:
    environment = os.environ if environment is None else environment
    resolved = {}
    missing = []
    for name in sorted(names):
        for candidate in (name, f"OMNIGENT_{name}"):
            value = environment.get(candidate)
            if value is None:
                value = dotenv.get(candidate)
            if value and value.strip():
                resolved[name] = value
                break
        else:
            missing.append(name)
    if missing and not allow_missing:
        die("missing secret environment values: "
            + ", ".join(missing)
            + " (set them in the process environment or the pinned config's adjacent .env)")
    return resolved


def ready_providers(providers: object, dotenv: dict, *,
                    environment: dict | None = None) -> tuple[dict, dict]:
    """Strip bootstrap metadata and decide readiness once for rendering/install."""
    if not isinstance(providers, dict):
        die("omnigent.providers must be a mapping")
    ready, resolved = {}, {}
    for name, original in providers.items():
        entry = copy.deepcopy(original)
        if not isinstance(entry, dict):
            die("provider definition must be a mapping")
        optional = entry.pop("optional", False)
        if not isinstance(optional, bool):
            die("provider optional must be true/false")
        needed = validate_providers({name: entry})
        values = resolve_env(needed, dotenv, allow_missing=optional,
                             environment=environment)
        missing = needed - values.keys()
        # Present malformed values must not become a missing-input skip.
        for key, value in values.items():
            systemd_env_line(key, value)
        for family in VALID_FAMILIES.intersection(entry):
            base = entry[family]["base_url"]
            expanded = VAR_RE.sub(
                lambda m, values=values: values.get(m.group(1) or m.group(2), ""), base
            )
            if "$" in expanded:
                die(f"provider {name}.{family}: unsupported endpoint reference")
            endpoint_refs = {v for refs in VAR_RE.findall(base) for v in refs if v}
            if not (endpoint_refs & missing):
                from urllib.parse import urlsplit
                try:
                    url = urlsplit(expanded)
                    valid = url.scheme in {"http", "https"} and url.hostname
                    _ = url.port  # Access validates malformed and out-of-range ports.
                except ValueError:
                    valid = False
                if not valid or any(c.isspace() for c in expanded):
                    die(f"provider {name}.{family}: invalid endpoint")
        if missing:
            print(f"skipped optional provider: {name}; missing values: "
                  + ", ".join(sorted(missing)))
            continue
        ready[name] = entry
        resolved.update(values)
    validate_providers(ready)
    return ready, resolved


def resolve_admin_env(dotenv: dict) -> dict:
    resolved = {}
    for name in ADMIN_ENV_NAMES:
        value = os.environ.get(name)
        if value is None:
            value = dotenv.get(name)
        if value is not None:
            resolved[name] = value
    if resolved and len(resolved) != len(ADMIN_ENV_NAMES):
        die(" and ".join(ADMIN_ENV_NAMES) + " must be set together")
    return resolved


def systemd_env_line(name: str, value: str) -> str:
    if "\n" in value or "\r" in value:
        die(f"environment value for {name} contains a newline")
    if SAFE_ENV_VALUE.match(value):
        return f"{name}={value}"
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'{name}="{escaped}"'


def check_target(path: str) -> None:
    """Reject links and nonregular destinations, including linked parents."""
    target = os.path.abspath(path)
    current = target
    while current != "/":
        try:
            status = os.lstat(current)
        except FileNotFoundError:
            pass
        else:
            if stat.S_ISLNK(status.st_mode) or not (
                stat.S_ISREG(status.st_mode) if current == target
                else stat.S_ISDIR(status.st_mode)
            ):
                die(f"unsafe managed file path: {current}")
        current = os.path.dirname(current)


def write_if_changed(path: str, content: str, mode: int, changed: list) -> None:
    check_target(path)
    existing = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        pass
    else:
        with os.fdopen(fd, encoding="utf-8") as handle:
            status = os.fstat(handle.fileno())
            if not stat.S_ISREG(status.st_mode):
                die(f"unsafe managed file path: {path}")
            existing = handle.read()
            if existing == content:
                if stat.S_IMODE(status.st_mode) != mode:
                    os.fchmod(handle.fileno(), mode)
                    changed.append(os.path.basename(path))
                return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".render-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
    changed.append(os.path.basename(path))


def validate_with_omnigent(config_home: str, merged: dict) -> None:
    """Validate the merged config with omnigent's own parser."""
    scratch = tempfile.mkdtemp(prefix=".validate-", dir=config_home)
    previous_home = os.environ.get("OMNIGENT_CONFIG_HOME")
    try:
        with open(os.path.join(scratch, "config.yaml"), "w", encoding="utf-8") as handle:
            yaml.safe_dump(merged, handle)
        os.environ["OMNIGENT_CONFIG_HOME"] = scratch
        try:
            from omnigent.inference_config import parse_inference_config
            from omnigent.onboarding import provider_config
            from omnigent.policies.builtins.safety import enforce_sandbox
            from omnigent.spec import parse_default_policies
            loaded = provider_config.load_config()
            provider_config.load_providers(loaded)
            parse_inference_config(loaded)
            parse_default_policies(loaded.get("policies"))
            policy = merged.get("policies", {}).get(SANDBOX_POLICY_NAME)
            if policy is not None:
                enforce_sandbox(**policy["function"]["arguments"])
            for family in sorted(VALID_FAMILIES):
                provider_config.get_default_provider(loaded, family)
        # Fail closed on arbitrary upstream parser failures before publishing outputs.
        except Exception as exc:  # noqa: BLE001
            die(f"omnigent parser rejected the rendered config: {exc}")
    finally:
        if previous_home is None:
            os.environ.pop("OMNIGENT_CONFIG_HOME", None)
        else:
            os.environ["OMNIGENT_CONFIG_HOME"] = previous_home
        for root, dirs, files in os.walk(scratch, topdown=False):
            for filename in files:
                os.unlink(os.path.join(root, filename))
            for dirname in dirs:
                os.rmdir(os.path.join(root, dirname))
        os.rmdir(scratch)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap-conf")
    parser.add_argument("--config", required=True, help="~/.omnigent/config.yaml")
    parser.add_argument("--env-file", required=True, help="~/.omnigent/env")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--dotenv", help="repo-root .env")
    inputs.add_argument("--provider-input", help="protected provider JSON export")
    inputs.add_argument("--service-input", help="protected private service snapshot")
    parser.add_argument("--state", required=True, help="owned provider names state file")
    parser.add_argument("--export-env", action="store_true",
                         help="emit only provider environment JSON; do not mutate state")
    parser.add_argument("--no-admin-seed", action="store_true",
                        help="never resolve or render administrator seed credentials")
    args = parser.parse_args()
    if args.service_input:
        if args.bootstrap_conf or args.export_env:
            parser.error("--service-input cannot use --bootstrap-conf or --export-env")
    elif not args.bootstrap_conf:
        parser.error("--bootstrap-conf is required without --service-input")

    binding_state = args.state + ".inference"
    if not args.export_env:
        for path in (args.config, args.env_file, args.state, binding_state):
            check_target(path)

    snapshot = None
    if args.service_input:
        from project_inputs import load_service_input

        snapshot = load_service_input(args.service_input)
        bootstrap = snapshot["configuration"]
    else:
        bootstrap = load_yaml_file(args.bootstrap_conf, "bootstrap conf")
    omnigent_section = bootstrap.get("omnigent") or {}
    if not isinstance(omnigent_section, dict):
        die("omnigent section of the bootstrap conf must be a mapping")
    providers = omnigent_section.get("providers") or {}
    if snapshot or args.no_admin_seed or args.export_env or args.provider_input:
        reject_admin_refs(providers)
    if snapshot:
        dotenv = snapshot["environment"]
        admin_env = ({name: dotenv[name] for name in ADMIN_ENV_NAMES if name in dotenv}
                     if snapshot["role"] == "server" and not args.no_admin_seed else {})
    else:
        dotenv = (load_provider_input(args.provider_input) if args.provider_input
                  else parse_dotenv(args.dotenv))
        admin_env = ({} if args.no_admin_seed or args.export_env or args.provider_input
                     else resolve_admin_env(dotenv))
    # Export stdout is a machine-only channel, including when optional inputs skip.
    output = (contextlib.redirect_stdout(sys.stderr) if args.export_env
              else contextlib.nullcontext())
    with output:
        providers, resolved = ready_providers(
            providers, dotenv, environment={} if snapshot else None
        )
    if args.export_env:
        print(json.dumps(resolved, sort_keys=True))
        return
    inference = omnigent_section.get("inference", {})
    if not isinstance(inference, dict) or set(inference) - {"harnesses"}:
        die("omnigent.inference must contain only a harnesses mapping")
    bindings = inference.get("harnesses", {})
    if not isinstance(bindings, dict):
        die("omnigent.inference.harnesses must be a mapping")
    previously_owned_bindings = set()
    if os.path.isfile(binding_state):
        with open(binding_state, encoding="utf-8") as handle:
            previously_owned_bindings = {line.strip() for line in handle if line.strip()}
    harnesses = []
    if "Azure_Kimi" in providers:
        harnesses.append("pi")
    if "Azure_Claude" in providers:
        harnesses.append("claude-native")

    previously_owned: set = set()
    if os.path.isfile(args.state):
        with open(args.state, encoding="utf-8") as handle:
            previously_owned = {line.strip() for line in handle if line.strip()}

    config_home = os.path.dirname(args.config)
    os.makedirs(config_home, exist_ok=True)
    existing = {}
    if os.path.isfile(args.config):
        existing = load_yaml_file(args.config, "omnigent config")

    changed: list = []

    resolved.update(admin_env)

    providers = copy.deepcopy(providers)
    for name, entry in providers.items():
        for family in VALID_FAMILIES.intersection(entry):
            block = entry[family]
            # Native terminals may filter endpoint variables from their environment.
            block["base_url"] = VAR_RE.sub(
                lambda match: resolved[match.group(1) or match.group(2)],
                block["base_url"],
            )
            if "$" in block["base_url"]:
                die(f"provider {name}.{family}: base_url contains an unresolved "
                    "or unsupported environment reference")

    merged = dict(existing)
    enforce_server_sandbox = (
        snapshot["role"] == "server" if snapshot is not None
        else not args.no_admin_seed
    )
    if enforce_server_sandbox:
        policies = copy.deepcopy(existing.get("policies", {}))
        if not isinstance(policies, dict):
            die("existing policies must be a mapping")
        # Keep unrelated policies and put the owned transform last on every run.
        policies.pop(SANDBOX_POLICY_NAME, None)
        policies[SANDBOX_POLICY_NAME] = load_server_policy()
        merged["policies"] = policies
    current_providers = dict(existing.get("providers") or {})
    for name in sorted(previously_owned - set(providers)):
        current_providers.pop(name, None)
        print(f"removed unmanaged provider: {name}")
    for name, entry in providers.items():
        if current_providers.get(name) != entry:
            current_providers[name] = entry
    if current_providers:
        merged["providers"] = current_providers
    else:
        merged.pop("providers", None)

    current_inference = copy.deepcopy(existing.get("inference", {}))
    if not isinstance(current_inference, dict):
        die("existing inference must be a mapping")
    current_bindings = current_inference.get("harnesses", {})
    if not isinstance(current_bindings, dict):
        die("existing inference.harnesses must be a mapping")
    for name in previously_owned_bindings - set(bindings):
        current_bindings.pop(name, None)
    current_bindings.update(copy.deepcopy(bindings))
    # Even an unmanaged/stale provider cannot satisfy a skipped optional binding.
    skipped = set(omnigent_section.get("providers") or {}) - set(providers)
    for entry in current_bindings.values():
        if (isinstance(entry, dict) and isinstance(entry.get("provider"), str)
                and entry["provider"] in skipped):
            die("inference binding references a skipped optional provider")
    if current_bindings:
        current_inference["harnesses"] = current_bindings
    else:
        current_inference.pop("harnesses", None)
    if current_inference:
        merged["inference"] = current_inference
    else:
        merged.pop("inference", None)

    validate_with_omnigent(config_home, merged)

    rendered_config = yaml.safe_dump(merged, sort_keys=False)
    rendered_env = "".join(
        systemd_env_line(name, resolved[name]) + "\n" for name in sorted(resolved)
    )
    rendered_state = "".join(f"{name}\n" for name in sorted(providers))

    if (enforce_server_sandbox or providers or previously_owned
            or bindings or previously_owned_bindings):
        write_if_changed(args.config, rendered_config, 0o600, changed)
    for path, content in (
        (args.env_file, rendered_env), (args.state, rendered_state),
        (binding_state, "".join(f"{name}\n" for name in sorted(bindings))),
    ):
        if content:
            write_if_changed(path, content, 0o600, changed)
        elif os.path.isfile(path):
            os.unlink(path)
            changed.append(os.path.basename(path))

    print(f"providers: {', '.join(sorted(providers))}")
    print(f"environment variables: {', '.join(sorted(resolved))}")
    print("RESULT:" + (" changed " + " ".join(changed) if changed else " unchanged"))
    print("HARNESS_READY:" + "".join(" " + h for h in harnesses))


if __name__ == "__main__":
    main()
