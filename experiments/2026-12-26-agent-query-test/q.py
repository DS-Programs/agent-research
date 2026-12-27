#!/usr/bin/env python3
"""The only door between an agent and its data. Runs one query and logs its size.

Called as SIZE-ARM/q RUN ARG...   MCP arm: TOOL JSON over a real stdio server. File arms: one shell command.
"""
import json, subprocess, sys, time
from pathlib import Path

cfg = json.loads(Path(sys.argv[1]).read_text())
run, args, start = sys.argv[2], sys.argv[3:], time.time()
if cfg["arm"] == "mcp":
    calls = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "q", "version": "1"}}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"}]
    if args == ["tools"]:
        calls.append({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    else:
        try:
            calls.append({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": args[0], "arguments": json.loads(args[1] if len(args) > 1 else "{}")}})
        except ValueError as e:
            sys.exit(f"arguments must be JSON: {e}")
    p = subprocess.run([sys.executable, *cfg["server"], "--corpus", cfg["corpus"], "--db", cfg["db"]],
                       input="".join(json.dumps(c) + "\n" for c in calls), capture_output=True, text=True)
    reply = next((json.loads(l) for l in p.stdout.splitlines() if json.loads(l).get("id") == 1), {"error": p.stderr[-300:]})
    r = reply.get("result", reply)
    # A client shows the model one copy of the payload, not both the text and the structured form.
    text = json.dumps(r["tools"], ensure_ascii=False) if "tools" in r else r["content"][0]["text"] if "content" in r else json.dumps(r, ensure_ascii=False)
else:
    p = subprocess.run(["bash", "-c", args[0]], cwd=cfg["data"], capture_output=True, text=True, timeout=60)
    text = p.stdout + p.stderr
limit = cfg["limit"]  # roughly what a client shows: 30,000 for a shell tool, more for MCP
cut = len(text) > limit
shown = text[:limit] + (f"\n[cut: {len(text)} characters in all]" if cut else "")
with open(cfg["log"] + f".{run}.jsonl", "a") as f:
    f.write(json.dumps({"q": args, "bytes": len(shown.encode()), "chars": len(shown), "cut": cut, "ms": round((time.time() - start) * 1000)}, ensure_ascii=False) + "\n")
print(shown)
