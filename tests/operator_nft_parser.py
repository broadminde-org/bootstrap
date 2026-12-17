#!/usr/bin/env python3
"""Operator-only actual nft round-trip in an explicitly supplied empty namespace.

This mutates that namespace, not the host namespace. Never run through an agent.
It is a parser/object check, not Docker/UFW/NetBird packet-path acceptance.
"""

import argparse
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", required=True)
    args = parser.parse_args()
    if os.geteuid() != 0 or not re.fullmatch(r"bootstrap-fw-[a-z0-9-]+", args.namespace):
        parser.error("requires a root operator and a dedicated bootstrap-fw-* namespace")
    root = Path(__file__).resolve().parents[1]
    source = root / "init.d/62-firewall-rule/firewall-rule"
    loader = importlib.machinery.SourceFileLoader("firewall_parser_subject", str(source))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "LC_ALL": "C"}

    def nft(arguments: list[str], value: dict | None = None) -> dict:
        completed = subprocess.run(
            ["/usr/sbin/ip", "netns", "exec", args.namespace, "/usr/sbin/nft", *arguments],
            input=None if value is None else json.dumps(value).encode(),
            capture_output=True, timeout=30, check=True, env=env,
        )
        return json.loads(completed.stdout) if completed.stdout else {}

    initial = nft(["-j", "list", "ruleset"])
    if any("table" in obj for obj in initial.get("nftables", [])):
        parser.error("namespace is not empty; refusing to touch existing policy")
    state = json.loads((source.parent / "initial-state.example.json").read_text())
    example = json.loads((source.parent / "overlay.example.json").read_text())
    normalized = module.policy(example, example["app"], None)
    state["apps"] = {example["app"]: {"policy": normalized, "tombstone": False}}
    candidate = module.transaction(state, False)
    nft(["-j", "-c", "-f", "-"], candidate)
    nft(["-j", "-f", "-"], candidate)
    effective = nft(["-j", "list", "table", "inet", module.TABLE])
    if module.effective_objects(effective) != module.objects(state):
        raise RuntimeError("actual nft JSON differs from compiled objects; do not weaken drift checks")
    state["apps"][example["app"]]["tombstone"] = True
    replacement = module.transaction(state, True)
    nft(["-j", "-c", "-f", "-"], replacement)
    nft(["-j", "-f", "-"], replacement)
    effective = nft(["-j", "list", "table", "inet", module.TABLE])
    if module.effective_objects(effective) != module.objects(state):
        raise RuntimeError("tombstone round-trip mismatch")
    print("PASS: actual nft parser/object replacement in disposable namespace only")
    print("PENDING: remote packet paths, manager coexistence, lifecycle and deployment acceptance")


if __name__ == "__main__":
    main()
