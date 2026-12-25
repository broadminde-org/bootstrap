#!/usr/bin/env python3
import os
import json
from pathlib import Path
import sys

root = Path(os.environ["FIREWALL_RULE_TEST_ROOT"])
with Path(os.environ["TEST_LOG"]).open("a") as log:
    log.write("firewall-rule " + " ".join(sys.argv[1:]) + "\n")
command = sys.argv[1]
if command == "initialize":
    if os.environ.get("INITIALIZE_FAIL") == "1":
        raise SystemExit(1)
    state = root / "var/lib/bootstrap-firewall-rule"
    (state / "state.json").write_text("initialized\n")
    (state / "lock").touch()
elif command == "adopt-operator":
    if os.environ.get("ADOPT_FAIL") == "1":
        raise SystemExit(1)
elif command == "list":
    if os.environ.get("LIST_FAIL") == "1":
        raise SystemExit(1)
    report = json.loads(os.environ.get("REGISTRY_JSON", os.environ["DEFAULT_REGISTRY_JSON"]))
    if os.environ.get("LARGE_REPORT") == "1":
        report["padding"] = "x" * 140000
    print(json.dumps(report))
else:
    raise SystemExit(1)
