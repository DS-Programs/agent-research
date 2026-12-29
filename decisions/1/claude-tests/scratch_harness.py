"""From-scratch harness, stdlib only: 3 wire formats, policy gate, bwrap shell, cross-vendor subagent, crash-safe journal.

usage: scratch_harness.py VENDOR PROMPT    ("-" as PROMPT resumes)
No streaming, retries, caching, images, compaction, parallel tools or cancellation: those are the real cost.
"""
import json, os, sqlite3, subprocess, sys, urllib.request

BASE = "http://127.0.0.1:8099"
PROJECT = os.path.realpath(os.getcwd())
DENY = set(filter(None, os.environ.get("DENY", "").split(",")))
VENDORS = {"va": "anthropic", "vb": "chat", "vc": "responses"}
TOOLS = {
    "bash": ("Run a command", {"command": "string"}),
    "charge": ("Idempotent side effect", {"note": "string"}),
    "subagent": ("Delegate to another vendor", {"agent": "string", "task": "string"}),
}


def schema(fields):
    return {"type": "object", "properties": {k: {"type": v} for k, v in fields.items()}, "required": list(fields)}


def post(path, body):
    req = urllib.request.Request(BASE + path, json.dumps(body).encode(), {"content-type": "application/json", "authorization": "Bearer fake"})
    return json.load(urllib.request.urlopen(req, timeout=60))


# --- adapters: neutral history -> wire -> neutral reply {"text", "calls": [{id,name,args}]} ------------
def anthropic(history, tools):
    messages = []
    for e in history:
        if e["role"] == "user":
            messages.append({"role": "user", "content": e["text"]})
        elif e["role"] == "assistant":
            content = [{"type": "text", "text": e["text"]}] if e["text"] else []
            content += [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]} for c in e["calls"]]
            messages.append({"role": "assistant", "content": content})
        else:
            messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": e["id"], "content": e["text"]}]})
    r = post("/anthropic/v1/messages", {"model": "m1", "max_tokens": 1000, "messages": messages,
             "tools": [{"name": n, "description": TOOLS[n][0], "input_schema": schema(TOOLS[n][1])} for n in tools]})
    return {"text": "".join(p["text"] for p in r["content"] if p["type"] == "text"),
            "calls": [{"id": p["id"], "name": p["name"], "args": p["input"]} for p in r["content"] if p["type"] == "tool_use"]}


def chat(history, tools):
    messages = []
    for e in history:
        if e["role"] == "assistant":
            m = {"role": "assistant", "content": e["text"] or None}
            if e["calls"]:
                m["tool_calls"] = [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["args"])}} for c in e["calls"]]
            messages.append(m)
        elif e["role"] == "tool":
            messages.append({"role": "tool", "tool_call_id": e["id"], "content": e["text"]})
        else:
            messages.append({"role": "user", "content": e["text"]})
    m = post("/chat/v1/chat/completions", {"model": "m1", "messages": messages, "tools": [
        {"type": "function", "function": {"name": n, "description": TOOLS[n][0], "parameters": schema(TOOLS[n][1])}} for n in tools]})["choices"][0]["message"]
    return {"text": m.get("content") or "", "calls": [{"id": c["id"], "name": c["function"]["name"], "args": json.loads(c["function"]["arguments"])} for c in m.get("tool_calls") or []]}


def responses(history, tools):
    items = []
    for e in history:
        if e["role"] == "tool":
            items.append({"type": "function_call_output", "call_id": e["id"], "output": e["text"]})
            continue
        if e["text"]:
            items.append({"role": e["role"], "content": [{"type": "input_text" if e["role"] == "user" else "output_text", "text": e["text"]}]})
        items += [{"type": "function_call", "call_id": c["id"], "name": c["name"], "arguments": json.dumps(c["args"])} for c in e.get("calls", [])]
    out = post("/resp/v1/responses", {"model": "m1", "input": items, "store": False, "tools": [
        {"type": "function", "name": n, "description": TOOLS[n][0], "parameters": schema(TOOLS[n][1])} for n in tools]})["output"]
    return {"text": "".join(p["text"] for i in out if i["type"] == "message" for p in i["content"]),
            "calls": [{"id": i["call_id"], "name": i["name"], "args": json.loads(i["arguments"])} for i in out if i["type"] == "function_call"]}


ADAPTERS = {"anthropic": anthropic, "chat": chat, "responses": responses}

# --- journal: every event is committed before anything that depends on it ----------------------------
db = sqlite3.connect(os.environ.get("DB", "../scratch.sqlite"), isolation_level=None)
db.execute("pragma journal_mode=wal")
db.execute("create table if not exists log(seq integer primary key, conv text, event text)")


def append(conv, event):
    db.execute("insert into log(conv, event) values(?,?)", (conv, json.dumps(event)))


def history(conv):
    return [json.loads(e) for (e,) in db.execute("select event from log where conv=? order by seq", (conv,))]


# --- tools ---------------------------------------------------------------------------------------------
def bash(args, call, depth):
    box = [os.environ["BWRAP"], "--unshare-all", "--die-with-parent", "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
           "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
           "--bind", PROJECT, PROJECT, "--chdir", PROJECT, "--clearenv", "--setenv", "PATH", "/usr/bin:/bin", "--"]
    if os.environ.get("NOBOX"):
        box = []
    r = subprocess.run([*box, "bash", "-c", args["command"]], capture_output=True, text=True, timeout=600)
    return (r.stdout + r.stderr)[-50000:] + (f"\n[exit {r.returncode}]" if r.returncode else "")


def charge(args, call, depth):
    return subprocess.run(["curl", "-s", "--unix-socket", "./fx.sock", f"http://fx/charge?key={call['id']}"], capture_output=True, text=True).stdout


def subagent(args, call, depth):
    if depth >= 1:
        return "[error] subagents cannot delegate"
    return f"[child {args['agent']}] " + run(call["id"], args["agent"], args["task"], depth + 1)


REPLAY_SAFE = {"subagent", "charge"}  # child conversation is keyed by call id, so a rerun continues it


def execute(conv, call, depth):
    done = [e for e in history(conv) if e["role"] == "started" and e["id"] == call["id"]]
    if call["name"] not in TOOLS or call["name"] in DENY:
        text = f"[blocked] policy: {call['name']} is denied"
    elif done and call["name"] not in REPLAY_SAFE:
        text = "[interrupted] the process died during this call; it was not run again"
    else:
        append(conv, {"role": "started", "id": call["id"], "name": call["name"], "args": call["args"]})
        try:
            text = globals()[call["name"]](call["args"], call, depth)
        except Exception as error:  # a tool failure is a result, not a crash
            text = f"[error] {error}"
    append(conv, {"role": "tool", "id": call["id"], "text": text})


def run(conv, vendor, prompt, depth=0):
    if prompt and not (depth and history(conv)):
        append(conv, {"role": "user", "text": prompt})
    for _ in range(50):
        events = [e for e in history(conv) if e["role"] != "started"]
        last = next((e for e in reversed(events) if e["role"] == "assistant"), None)
        answered = {e["id"] for e in events if e["role"] == "tool"}
        for call in (last or {}).get("calls", []):
            if call["id"] not in answered:
                execute(conv, call, depth)
        events = [e for e in history(conv) if e["role"] != "started"]
        if events[-1]["role"] == "assistant" and not events[-1]["calls"]:
            return events[-1]["text"]
        tools = [n for n in TOOLS if n not in DENY and not (depth and n == "subagent")]
        append(conv, {"role": "assistant", **ADAPTERS[VENDORS[vendor]](events, tools)})
    return "[error] turn limit"


print(run("root", sys.argv[1], "" if sys.argv[2] == "-" else sys.argv[2]))
