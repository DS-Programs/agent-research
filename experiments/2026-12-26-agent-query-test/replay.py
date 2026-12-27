#!/usr/bin/env python3
"""replay.py OUT   Runs every logged query again and compares its size with the log. Needs no model.

The file arms run the shell commands that the agents wrote, so read OUT/logs first and use a machine without credentials or network.
"""
import json, subprocess, sys, tempfile
from pathlib import Path

out, bad, ran = Path(sys.argv[1]).resolve(), 0, 0
with tempfile.TemporaryDirectory() as tmp:
    for log in sorted((out / "logs").glob("*.jsonl")):
        cond, run = log.stem.split(".")
        cfg = json.loads((out / cond / "cfg.json").read_text())
        cfg["log"] = str(Path(tmp) / cond)
        if cond.endswith("-mcp") and run == "r1":
            cfg["limit"] = 30000  # the first round used the shell limit for MCP too
        c = Path(tmp) / "cfg.json"
        c.write_text(json.dumps(cfg))
        rows = [json.loads(l) for l in log.read_text().splitlines()]
        same = shown = plain = 0
        for x in rows:
            # stdin must not be a pipe: rg without a path would read it instead of the folder
            text = subprocess.run([sys.executable, Path(__file__).with_name("q.py"), c, run, *x["q"]], capture_output=True, stdin=subprocess.DEVNULL).stdout[:-1]
            same += len(text) == x["bytes"]
            shown += len(text)
            try:  # the server escapes non-ASCII text; this is the size without that
                plain += len(json.dumps(json.loads(text), ensure_ascii=False, separators=(",", ":")).encode())
            except ValueError:
                plain += len(text)
        ran, bad = ran + len(rows), bad + len(rows) - same
        print(json.dumps({"run": log.stem, "queries": len(rows), "same_size": same, "KiB_shown": round(shown / 1024, 1), "KiB_without_escapes": round(plain / 1024, 1)}))
print(f"{ran} queries, {bad} with a different size")
sys.exit(bool(bad or not ran))
