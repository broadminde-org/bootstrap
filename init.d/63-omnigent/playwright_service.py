"""Explicit step-63 private MCP activation; imports never execute host commands.

The caller owns coordinator attachment. Native MCP is unprivileged; a separate
root oneshot restores only the dedicated endpoint guard before service startup.
"""

import argparse
import hashlib
import http.client
import ipaddress
import json
import os
import re
import stat
import subprocess
import tempfile
import time
from pathlib import Path

NETWORK = "bootstrap_playwright"
LABEL = "org.bootstrap.playwright.owner"
OWNER = "bootstrap-playwright-mcp-v1"
UNIT = "bootstrap-playwright-mcp.service"
GUARD = "bootstrap-playwright-mcp-guard.service"
TABLE = "bootstrap_playwright_mcp"
HERE = Path(__file__).resolve().parent


def checked(path: Path, mode: int | None = None) -> Path:
    """Admit canonical, root-owned, nonlinked paths without permission repair."""
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("noncanonical managed path")
    for entry in (path, *path.parents):
        info = entry.lstat()
        if (
            info.st_uid != 0
            or info.st_mode & 0o022
            or stat.S_ISLNK(info.st_mode)
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)
            or info.st_mode & 0o7000
        ):
            raise ValueError("foreign, linked or writable managed path")
    if mode is not None and stat.S_IMODE(path.lstat().st_mode) != mode:
        raise ValueError("unexpected managed path permissions")
    return path


def command(args: list[str], *, input: str | None = None) -> str:
    result = subprocess.run(
        args,
        input=input,
        text=True,
        capture_output=True,
        check=True,
        timeout=120,
        close_fds=True,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"},
    )
    return result.stdout


def network() -> dict | None:
    # Listing distinguishes absence from daemon/permission/inspection failures.
    names = command(["docker", "network", "ls", "--format", "{{.Name}}"])
    if NETWORK not in names.splitlines():
        return None
    records = json.loads(command(["docker", "network", "inspect", NETWORK]))
    if not isinstance(records, list) or len(records) != 1:
        raise ValueError("invalid network inspection")
    data = records[0]
    identity = data.get("Id", "")
    if (
        data.get("Name") != NETWORK
        or data.get("Driver") != "bridge"
        or data.get("Scope") != "local"
        or data.get("Internal") is not True
        or data.get("EnableIPv6") is not False
        or data.get("Ingress") is not False
        or data.get("Labels") != {LABEL: OWNER}
        or not re.fullmatch(r"[a-f0-9]{64}", identity)
        or data.get("IPAM", {}).get("Driver") != "default"
        or data.get("IPAM", {}).get("Options") not in (None, {})
    ):
        raise ValueError("foreign or unsupported dedicated network")
    options = data.get("Options", {})
    if not isinstance(options, dict) or set(options) - {
        "com.docker.network.bridge.name"
    }:
        raise ValueError("unsupported network options")
    bridge = options.get("com.docker.network.bridge.name", "br-" + identity[:12])
    if (
        not isinstance(bridge, str)
        or bridge == "lo"
        or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", bridge)
    ):
        raise ValueError("invalid dedicated bridge interface")
    configs = data.get("IPAM", {}).get("Config")
    if not isinstance(configs, list) or len(configs) != 1:
        raise ValueError("one IPv4 subnet/gateway required")
    config = configs[0]
    if set(config) != {"Subnet", "Gateway"}:
        raise ValueError("unsupported subnet configuration")
    subnet = ipaddress.IPv4Network(config["Subnet"], strict=True)
    gateway = ipaddress.IPv4Address(config["Gateway"])
    private = [
        ipaddress.IPv4Network(c)
        for c in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    ]
    if (
        not any(subnet.subnet_of(c) for c in private)
        or gateway not in subnet
        or gateway in (subnet.network_address, subnet.broadcast_address)
        or str(subnet) != config["Subnet"]
        or str(gateway) != config["Gateway"]
    ):
        raise ValueError("invalid private gateway/subnet")
    return {
        "id": identity,
        "bridge": bridge,
        "subnet": str(subnet),
        "gateway": str(gateway),
    }


def guard_objects(endpoint: dict) -> list[dict]:
    base = {"family": "inet", "table": TABLE}
    objects = [
        {"table": {"family": "inet", "name": TABLE, "comment": OWNER}},
        {
            "chain": {
                **base,
                "name": "input",
                "type": "filter",
                "hook": "input",
                "prio": -10,
                "policy": "accept",
            }
        },
    ]
    matches = [
        {"match": {"op": "==", "left": {"meta": {"key": "nfproto"}}, "right": "ipv4"}},
        {"match": {"op": "==", "left": {"meta": {"key": "l4proto"}}, "right": "tcp"}},
        {
            "match": {
                "op": "==",
                "left": {"payload": {"protocol": "ip", "field": "daddr"}},
                "right": endpoint["gateway"],
            }
        },
        {
            "match": {
                "op": "==",
                "left": {"payload": {"protocol": "tcp", "field": "dport"}},
                "right": 8931,
            }
        },
    ]
    for interface in (endpoint["bridge"], "lo", None):
        expr = list(matches)
        if interface is not None:
            expr.append(
                {
                    "match": {
                        "op": "==",
                        "left": {"meta": {"key": "iifname"}},
                        "right": interface,
                    }
                }
            )
        expr.append({"accept" if interface is not None else "drop": None})
        objects.append(
            {"rule": {**base, "chain": "input", "expr": expr, "comment": OWNER}}
        )
    return objects


def guard(endpoint: dict, apply: bool) -> None:
    expected = guard_objects(endpoint)
    tables = json.loads(command(["nft", "-j", "list", "tables"]))["nftables"]
    exists = any(
        obj.get("table", {}).get("family") == "inet"
        and obj["table"].get("name") == TABLE
        for obj in tables
    )
    if exists:
        document = json.loads(command(["nft", "-j", "list", "table", "inet", TABLE]))
        actual = []
        for obj in document["nftables"]:
            if set(obj) == {"metainfo"}:
                continue
            if len(obj) != 1 or next(iter(obj)) not in {"table", "chain", "rule"}:
                raise ValueError("foreign dedicated nft objects")
            kind, value = next(iter(obj.items()))
            actual.append({kind: {k: v for k, v in value.items() if k != "handle"}})
        if actual != expected:
            raise ValueError("foreign or changed dedicated nft table")
    elif apply:
        # One atomic transaction, no flush/delete of this or any other table.
        payload = json.dumps({"nftables": [{"add": obj} for obj in expected]})
        command(["nft", "-j", "-f", "-"], input=payload)
        guard(endpoint, False)


def selection_digest(root: Path, path: Path) -> str:
    checked(path, 0o644)
    if path != root / "selection.json":
        raise ValueError("selection must be the shared canonical record")
    content = path.read_bytes()
    data = json.loads(content)
    if (
        set(data) != {"schema", "node", "platform", "cli", "mcp", "launcher"}
        or type(data["schema"]) is not int
        or data["schema"] != 1
    ):
        raise ValueError("invalid shared selection")
    launcher = data["launcher"]
    location = Path(launcher["root"])
    if (
        set(launcher) != {"root", "sha256"}
        or location.parent != root / "launchers"
        or not re.fullmatch(r"[a-f0-9]{64}", location.name)
        or set(launcher["sha256"]) != {"playwright.py", "runtime.py", "smoke.cjs"}
    ):
        raise ValueError("invalid selected launcher")
    for name, digest in launcher["sha256"].items():
        if hashlib.sha256(checked(location / name).read_bytes()).hexdigest() != digest:
            raise ValueError("selected launcher digest mismatch")
    release = Path(data["mcp"]["release"])
    if release.parent != root / "releases" or not re.fullmatch(
        r"[a-z0-9.+-]+", release.name
    ):
        raise ValueError("invalid selected MCP release")
    entry = Path(data["mcp"]["entrypoint"])
    if entry != release / "node_modules/@playwright/mcp/cli.js":
        raise ValueError("invalid selected MCP entrypoint")
    checked(entry)
    # Full package/runtime validation remains the installed non-root dispatcher's
    # responsibility. Never run that wrapper as root during provisioning.
    return hashlib.sha256(content).hexdigest()


def readiness(gateway: str) -> None:
    """Bounded, proxy-free MCP handshake and catalog check; never launch a browser."""
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        session = None

        def request(
            method: str, message: dict | None = None, session: str | None = None
        ) -> dict:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("MCP readiness deadline")
            connection = http.client.HTTPConnection(
                gateway, 8931, timeout=min(3, remaining)
            )
            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2024-11-05",
            }
            if session is not None:
                headers["Mcp-Session-Id"] = session
            try:
                connection.request(
                    method, "/mcp", json.dumps(message) if message else None, headers
                )
                response = connection.getresponse()
                if not 200 <= response.status < 300:
                    raise ValueError("MCP readiness HTTP failure")
                if message is None or "id" not in message:
                    return {}
                sse = response.getheader("Content-Type", "").split(";", 1)[0] == (
                    "text/event-stream"
                )
                body = b""
                data = []
                size = 0
                result = None
                # read1 performs one buffered/raw read, so trickled bodies cannot
                # hide indefinitely inside read(n) or readline(n).
                while time.monotonic() < deadline:
                    chunk = response.read1(65536)
                    size += len(chunk)
                    if size > 1048576:
                        raise ValueError("MCP readiness oversized response")
                    if not chunk:
                        if sse:
                            raise ValueError("MCP readiness incomplete event stream")
                        result = json.loads(body)
                        break
                    body += chunk
                    if sse:
                        while b"\n" in body:
                            line, _, body = body.partition(b"\n")
                            if line.startswith(b"data:"):
                                data.append(line[5:].strip())
                            elif not line.strip() and data:
                                event = json.loads(b"\n".join(data))
                                data = []
                                if (
                                    isinstance(event, dict)
                                    and event.get("id") == message["id"]
                                ):
                                    result = event
                                    break
                        if result is not None:
                            break
                else:
                    raise TimeoutError("MCP readiness deadline")
                if (
                    not isinstance(result, dict)
                    or result.get("jsonrpc") != "2.0"
                    or result.get("id") != message["id"]
                    or "error" in result
                    or not isinstance(result.get("result"), dict)
                ):
                    raise ValueError("MCP readiness invalid response")
                if time.monotonic() >= deadline:
                    raise TimeoutError("MCP readiness deadline")
                return {
                    "result": result["result"],
                    "session": response.getheader("Mcp-Session-Id"),
                }
            finally:
                connection.close()

        try:
            initialized = request(
                "POST",
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "bootstrap-readiness", "version": "1"},
                    },
                },
            )
            session = initialized["session"]
            if initialized["result"].get("protocolVersion") != "2024-11-05":
                raise ValueError("MCP readiness unsupported protocol")
            request(
                "POST",
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                session,
            )
            catalog = request(
                "POST", {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, session
            )
            names = {tool["name"] for tool in catalog["result"]["tools"]}
            if not {"browser_navigate", "browser_snapshot"} <= names:
                raise ValueError("MCP readiness missing browser catalog")
            return
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(min(0.5, remaining))
        finally:
            if session is not None and time.monotonic() < deadline:
                try:
                    request("DELETE", session=session)
                except (OSError, http.client.HTTPException, ValueError):
                    pass  # Readiness never depends on optional session termination.
    raise ValueError("MCP HTTP readiness did not succeed within 30 seconds")


def publish(path: Path, content: bytes, mode: int, previous: str | None) -> bool:
    digest = hashlib.sha256(content).hexdigest()
    if path.exists() or path.is_symlink():
        checked(path, mode)
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual not in {digest, previous}:
            raise ValueError("foreign managed file content")
        if actual == digest:
            return False
    fd, temporary = tempfile.mkstemp(prefix=".publish-", dir=path.parent)
    with os.fdopen(fd, "wb") as stream:
        os.fchmod(stream.fileno(), mode)
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return True


def admit_unit(name: str, unit_dir: Path) -> None:
    for directory in {
        unit_dir,
        Path("/run/systemd/system"),
        Path("/usr/lib/systemd/system"),
        Path("/lib/systemd/system"),
    }:
        dropins = directory / (name + ".d")
        if dropins.exists() or dropins.is_symlink():
            raise ValueError("foreign service dropins")
        unit = directory / name
        if directory != unit_dir and (unit.exists() or unit.is_symlink()):
            raise ValueError("foreign service unit")
    result = command(
        ["systemctl", "show", name, "--property=FragmentPath", "--property=DropInPaths"]
    )
    values = dict(line.split("=", 1) for line in result.splitlines() if "=" in line)
    if values.get("DropInPaths") or values.get("FragmentPath", "") not in {
        "",
        str(unit_dir / name),
    }:
        raise ValueError("foreign loaded service unit/dropins")


def prepare(
    configured: bool,
    apply: bool,
    shared_root: Path = Path("/opt/bootstrap/playwright"),
    state_root: Path = Path("/var/lib/bootstrap-playwright-mcp"),
    unit_dir: Path = Path("/etc/systemd/system"),
    selection_path: Path | None = None,
) -> str | None:
    """Return validated gateway, or None when disabled/pending absent network.

    Preflight never mutates. Only an explicit root step-63 apply can provision.
    A disabled selection never removes existing services, networks or rules.
    """
    if type(configured) is not bool or type(apply) is not bool:
        raise ValueError("boolean selection/apply required")
    if not configured:
        return None
    if apply and os.geteuid() != 0:
        raise ValueError("explicit root step-63 apply required")
    selected = selection_digest(
        shared_root, selection_path or shared_root / "selection.json"
    )
    checked(unit_dir)
    checked(state_root if state_root.exists() else state_root.parent)
    if state_root.exists():
        checked(state_root, 0o700)
    for name in (UNIT, GUARD):
        admit_unit(name, unit_dir)
    receipt_path = state_root / "receipt.json"
    receipt = {}
    if receipt_path.exists() or receipt_path.is_symlink():
        receipt = json.loads(checked(receipt_path, 0o600).read_text())
        if (
            set(receipt) != {"owner", "fingerprint", "files"}
            or receipt["owner"] != OWNER
        ):
            raise ValueError("foreign service receipt")
    endpoint = network()
    if endpoint is None:
        # Still reject foreign existing units before reporting pending.
        pending_paths = [unit_dir / name for name in (UNIT, GUARD)] + [
            state_root / "playwright_service.py",
            state_root / "endpoint.json",
        ]
        for path in pending_paths:
            if path.exists() or path.is_symlink():
                checked(path, 0o644 if path.parent == unit_dir else 0o600)
                if hashlib.sha256(path.read_bytes()).hexdigest() != receipt.get(
                    "files", {}
                ).get(str(path)):
                    raise ValueError("foreign pending service unit")
        tables = json.loads(command(["nft", "-j", "list", "tables"]))["nftables"]
        if any(
            obj.get("table", {}).get("family") == "inet"
            and obj["table"].get("name") == TABLE
            for obj in tables
        ):
            raise ValueError("orphan dedicated nft table without network")
        if not apply:
            return None
    if endpoint is None:
        command(
            [
                "docker",
                "network",
                "create",
                "--driver",
                "bridge",
                "--internal",
                "--label",
                f"{LABEL}={OWNER}",
                NETWORK,
            ]
        )
        endpoint = network()
        if endpoint is None:
            raise ValueError("created dedicated network missing")
    guard(endpoint, False)
    gateway = endpoint["gateway"]
    native = (HERE / UNIT).read_text().replace("@GATEWAY@", gateway).encode()
    helper = state_root / "playwright_service.py"
    endpoint_path = state_root / "endpoint.json"
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(state_root)):
        raise ValueError("unsafe state root for unit")
    guard_unit = f"""# bootstrap-owned: private Playwright MCP guard
[Unit]
Description=Private Playwright MCP endpoint guard
Requires=docker.service
After=docker.service
Before={UNIT}

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I {helper} --guard {endpoint_path}
ProtectHome=true
ProtectSystem=strict
NoNewPrivileges=true
PrivateTmp=true
StandardInput=null
StandardOutput=journal
StandardError=journal
""".encode()
    files = {
        unit_dir / UNIT: (native, 0o644),
        unit_dir / GUARD: (guard_unit, 0o644),
        helper: (Path(__file__).read_bytes(), 0o600),
        endpoint_path: (
            json.dumps({"owner": OWNER, "network": endpoint}, sort_keys=True).encode(),
            0o600,
        ),
    }
    hashes = {str(p): hashlib.sha256(c).hexdigest() for p, (c, _) in files.items()}
    pending_path = state_root / "pending.json"
    pending = {}
    pending_previous = None
    if pending_path.exists() or pending_path.is_symlink():
        raw = checked(pending_path, 0o600).read_bytes()
        pending_previous = hashlib.sha256(raw).hexdigest()
        record = json.loads(raw)
        if (
            not isinstance(record, dict)
            or set(record) != {"owner", "files"}
            or record["owner"] != OWNER
            or not isinstance(record["files"], dict)
            or set(record["files"]) != set(hashes)
            or any(
                not isinstance(values, list)
                or not values
                or any(
                    not isinstance(value, str)
                    or not re.fullmatch(r"[a-f0-9]{64}", value)
                    for value in values
                )
                for values in record["files"].values()
            )
        ):
            raise ValueError("foreign pending service hashes")
        pending = record["files"]
    admitted = {
        name: {digest, *pending.get(name, [])}
        | ({receipt["files"][name]} if name in receipt.get("files", {}) else set())
        for name, digest in hashes.items()
    }
    fingerprint = hashlib.sha256(
        json.dumps(
            {"selection": selected, "network": endpoint, "files": hashes},
            sort_keys=True,
        ).encode()
    ).hexdigest()
    for path, (content, mode) in files.items():
        if path.exists() or path.is_symlink():
            checked(path, mode)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest not in admitted[str(path)]:
                raise ValueError("foreign managed file content")
    if not apply:
        return gateway
    state_root.mkdir(mode=0o700, exist_ok=True)
    checked(state_root, 0o700)
    guard(endpoint, True)
    command(
        [
            "ufw",
            "allow",
            "in",
            "on",
            endpoint["bridge"],
            "from",
            endpoint["subnet"],
            "to",
            gateway,
            "port",
            "8931",
            "proto",
            "tcp",
            "comment",
            "bootstrap Playwright MCP",
        ]
    )
    # Journal admission before the first replacement, including superseded targets.
    pending_content = json.dumps(
        {
            "owner": OWNER,
            "files": {name: sorted(values) for name, values in admitted.items()},
        },
        sort_keys=True,
    ).encode()
    publish(pending_path, pending_content, 0o600, pending_previous)
    for path, (content, mode) in files.items():
        previous = (
            hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        )
        if previous is not None and previous not in admitted[str(path)]:
            raise ValueError("managed file changed during publication")
        publish(path, content, mode, previous)
    # Always reload on explicit apply: a crash between publication and reload
    # cannot lose reload intent, and an unchanged MCP needs no restart.
    command(["systemctl", "daemon-reload"])
    command(["systemctl", "enable", UNIT])
    active = (
        command(
            ["systemctl", "show", UNIT, "--property=ActiveState", "--value"]
        ).strip()
        == "active"
    )
    if receipt.get("fingerprint") != fingerprint or not active:
        command(["systemctl", "restart", UNIT])
        if (
            command(
                ["systemctl", "show", UNIT, "--property=ActiveState", "--value"]
            ).strip()
            != "active"
        ):
            raise ValueError("MCP service did not become active")
    readiness(gateway)
    result = json.dumps(
        {"owner": OWNER, "fingerprint": fingerprint, "files": hashes}, sort_keys=True
    ).encode()
    previous = (
        hashlib.sha256(receipt_path.read_bytes()).hexdigest() if receipt else None
    )
    publish(receipt_path, result, 0o600, previous)
    # Keep the protected journal, but retire obsolete hash admission on success.
    settled = json.dumps(
        {"owner": OWNER, "files": {name: [digest] for name, digest in hashes.items()}},
        sort_keys=True,
    ).encode()
    publish(pending_path, settled, 0o600, hashlib.sha256(pending_content).hexdigest())
    return gateway


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--guard", type=Path, required=True)
    args = parser.parse_args()
    record = json.loads(checked(args.guard, 0o600).read_text())
    if set(record) != {"owner", "network"} or record["owner"] != OWNER:
        raise ValueError("foreign endpoint record")
    current = network()
    if current is None or current != record["network"]:
        raise ValueError("dedicated network identity changed")
    guard(current, True)


if __name__ == "__main__":
    main()
