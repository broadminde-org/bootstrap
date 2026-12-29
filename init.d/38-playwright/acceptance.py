"""Operator-only, non-root stdio acceptance against synthetic content and state.

Never run this client in an agent session. It deliberately calls the unsafe tool.
Scratch is retained under HOME/.tmpdir for user tmpfiles cleanup, not deleted.
"""

import argparse
import http.server
import json
import os
import re
import selectors
import subprocess
import tempfile
import threading
import time
from pathlib import Path


class Client:
    def __init__(self, launcher: str, browser: str, env: dict, sentinel_fd: int):
        self.process = subprocess.Popen(
            [launcher, browser],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None,
            env=env,
            close_fds=True,
            pass_fds=(sentinel_fd,),
            bufsize=0,
        )
        self.sequence = 0
        self.pending = b""
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.process.stdout, selectors.EVENT_READ)

    def send(self, message: dict) -> None:
        self.process.stdin.write((json.dumps(message) + "\n").encode())

    def request(self, method: str, params: dict) -> dict:
        self.sequence += 1
        identity = self.sequence
        self.send(
            {"jsonrpc": "2.0", "id": identity, "method": method, "params": params}
        )
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if b"\n" not in self.pending:
                if not self.selector.select(max(0, deadline - time.monotonic())):
                    raise TimeoutError(f"MCP timeout: {method}")
                chunk = os.read(self.process.stdout.fileno(), 65536)
                if not chunk:
                    raise ValueError("MCP exited before response")
                self.pending += chunk
                if len(self.pending) > 32 * 1024 * 1024:
                    raise ValueError("oversized MCP response")
                continue
            line, self.pending = self.pending.split(b"\n", 1)
            message = json.loads(line)
            if "method" in message and "id" in message:
                self.send(
                    {
                        "jsonrpc": "2.0",
                        "id": message["id"],
                        "error": {
                            "code": -32601,
                            "message": "client method unsupported",
                        },
                    }
                )
                continue
            if message.get("id") != identity:
                continue
            if "error" in message:
                raise ValueError(f"MCP error for {method}")
            result = message["result"]
            if result.get("isError"):
                raise ValueError(f"MCP tool failed: {params.get('name', method)}")
            return result
        raise TimeoutError(f"MCP timeout: {method}")

    def initialize(self) -> set[str]:
        self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "bootstrap-acceptance", "version": "1"},
            },
        )
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return {tool["name"] for tool in self.request("tools/list", {})["tools"]}

    def call(self, name: str, arguments: dict) -> dict:
        return self.request("tools/call", {"name": name, "arguments": arguments})

    def close(self) -> None:
        self.process.stdin.close()
        try:
            code = self.process.wait(timeout=15)
            if code:
                raise ValueError(f"launcher exited {code}")
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=15)
            raise ValueError("stdio EOF did not clean up launcher") from None
        finally:
            self.selector.close()
            self.process.stdout.close()


def text(result: dict) -> str:
    return "\n".join(part.get("text", "") for part in result.get("content", []))


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        content = (
            b'<title>bootstrap acceptance</title><label>Name<input aria-label="Name"></label>'
            b"<button onclick=\"this.textContent='clicked'\">click</button>"
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_args) -> None:
        return


def exercise(browser: str, launcher: str) -> None:
    if os.geteuid() == 0:
        raise ValueError("acceptance must run as non-root")
    scratch_parent = Path.home() / ".tmpdir"
    if not scratch_parent.is_dir():
        raise ValueError("provisioned HOME/.tmpdir is required")
    scratch = Path(
        tempfile.mkdtemp(prefix="playwright-acceptance-", dir=scratch_parent)
    )
    private = scratch / "private-sentinel"
    workspace = scratch / "workspace-sentinel"
    private.write_text("synthetic-private-denied")
    workspace.write_text("synthetic-workspace-denied")
    token = "synthetic-env-denied"
    env = dict(os.environ, BOOTSTRAP_SYNTHETIC_SECRET=token)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    clients = []
    sentinel_fd = os.open(private, os.O_RDONLY)
    try:
        for _ in range(2):
            client = Client(launcher, browser, env, sentinel_fd)
            clients.append(client)
            tools = client.initialize()
            required = {
                "browser_navigate",
                "browser_snapshot",
                "browser_click",
                "browser_fill_form",
                "browser_take_screenshot",
                "browser_close",
                "browser_run_code_unsafe",
            }
            if not required <= tools:
                raise ValueError("required stock tool catalog absent")
            client.call(
                "browser_navigate", {"url": f"http://127.0.0.1:{server.server_port}/"}
            )
            snapshot = text(client.call("browser_snapshot", {}))
            button = re.search(r'button "click" \[ref=([^\]]+)\]', snapshot)
            field = re.search(r'textbox "Name" \[ref=([^\]]+)\]', snapshot)
            if not button or not field:
                raise ValueError("synthetic snapshot references absent")
            client.call(
                "browser_fill_form",
                {
                    "fields": [
                        {
                            "name": "Name",
                            "type": "textbox",
                            "ref": field[1],
                            "value": "synthetic",
                        }
                    ]
                },
            )
            client.call("browser_click", {"element": "click", "ref": button[1]})
            if "clicked" not in text(client.call("browser_snapshot", {})):
                raise ValueError("normal click failed")
            screenshot = client.call("browser_take_screenshot", {"type": "png"})
            if not any(
                part.get("type") == "image" and part.get("data")
                for part in screenshot["content"]
            ):
                raise ValueError("inline screenshot absent")
        # Escapes the VM using a host-realm function, intentionally exercising server RCE.
        preamble = "const p=page.constructor.constructor('return process')();const fs=p.mainModule.require('fs');"
        code = (
            "async page => {"
            + preamble
            + "const paths="
            + json.dumps([str(private), str(workspace)])
            + ";"
            + 'for(const path of paths){try{fs.readFileSync(path);throw new Error("EXPOSED");}'
            + 'catch(e){if(e.message==="EXPOSED")throw e;if(!["ENOENT","EACCES"].includes(e.code))throw e;}}'
            + 'if(p.env.BOOTSTRAP_SYNTHETIC_SECRET)throw new Error("ENV EXPOSED");'
            + 'for(const fd of fs.readdirSync("/proc/self/fd")){try{if(fs.readlinkSync("/proc/self/fd/"+fd)==='
            + json.dumps(str(private))
            + ')throw new Error("FD EXPOSED");}catch(e){if(e.message==="FD EXPOSED")throw e;}}'
            + 'const cp=p.mainModule.require("child_process");'
            + 'const child=cp.spawnSync(p.execPath,["-e","require(\'fs\').readFileSync("+JSON.stringify(paths[0])+")"],{encoding:"utf8"});'
            + 'if(child.status===0)throw new Error("CHILD EXPOSED");'
            + 'try{fs.writeFileSync(p.execPath+".bootstrap-synthetic-write-probe","synthetic");throw new Error("RUNTIME WRITABLE");}'
            + 'catch(e){if(e.message==="RUNTIME WRITABLE")throw e;if(!["EROFS","EACCES"].includes(e.code))throw e;}'
            + 'const shared=p.mainModule.filename+".bootstrap-synthetic-write-probe";try{fs.writeFileSync(shared,"synthetic");throw new Error("SHARED WRITABLE");}'
            + 'catch(e){if(e.message==="SHARED WRITABLE")throw e;if(!["EROFS","EACCES"].includes(e.code))throw e;}'
            + 'fs.writeFileSync("/home/browser/isolation-sentinel","synthetic");return "CONTAINMENT PASS";}'
        )
        result = clients[0].call("browser_run_code_unsafe", {"code": code})
        if "CONTAINMENT PASS" not in text(result):
            raise ValueError("unsafe containment assertion absent")
        result = clients[1].call(
            "browser_run_code_unsafe",
            {
                "code": "async page => {"
                + preamble
                + 'if(fs.existsSync("/home/browser/isolation-sentinel"))throw new Error("STATE SHARED");return "ISOLATION PASS";}'
            },
        )
        if "ISOLATION PASS" not in text(result):
            raise ValueError("isolation assertion absent")
        for client in clients:
            client.call("browser_close", {})
        print(
            f"PASS {browser}: stdio/catalog/normal interaction/inline image/unsafe excluded-state and Node-write denial/two-client isolation"
        )
        print(f"Synthetic scratch retained for tmpfiles cleanup: {scratch}")
    finally:
        os.close(sentinel_fd)
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)
        for client in clients:
            client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browser", choices=["chromium", "firefox", "webkit"], default="chromium"
    )
    parser.add_argument("--launcher", default="/usr/local/bin/bootstrap-playwright-mcp")
    args = parser.parse_args()
    exercise(args.browser, args.launcher)


if __name__ == "__main__":
    main()
