"""Scripted fake LLM speaking three wire formats, streaming and non-streaming.

Paths: /anthropic/v1/messages, /chat/v1/chat/completions, /resp/v1/responses
The newest user message that holds [[...]] directives is the script. One directive
is emitted per model turn; after the last one the model answers DONE.
  [[sh:CMD]]            call whichever shell tool the harness offers
  [[sub:AGENT|BASE64]]  call whichever subagent tool is offered, prompt = decoded text
  [[call:NAME|JSON]]    call NAME with JSON even when it was not offered
It proves mechanisms only, never task quality.
"""
import base64, json, os, re, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG = open(sys.argv[2], "a", buffering=1)
SHELL = ["bash", "shell", "exec_command", "shell_command", "execute", "terminal", "run_shell_command"]
SUB = ["subagent", "task", "spawn_agent", "delegate"]
DIRECTIVE = re.compile(r"\[\[(sh|sub|call):(.*?)\]\]", re.S)


def text_of(content):
    if isinstance(content, str):
        return content
    out = []
    for part in content or []:
        if isinstance(part, dict):
            value = part.get("text") or part.get("content") or part.get("output") or ""
            out.append(text_of(value) if not isinstance(value, str) else value)
    return "\n".join(out)


def normalize(kind, body):
    """Return (tools {name: schema}, events) where events are ('user'|'result'|'assistant', text)."""
    tools, events = {}, []
    if kind == "anthropic":
        for t in body.get("tools") or []:
            tools[t["name"]] = t.get("input_schema") or {}
        for m in body["messages"]:
            if isinstance(m["content"], str):
                events.append((m["role"], m["content"]))
                continue
            for p in m["content"]:
                if p["type"] == "tool_result":
                    events.append(("result", text_of(p.get("content"))))
                elif p["type"] == "text":
                    events.append((m["role"], p["text"]))
    elif kind == "chat":
        for t in body.get("tools") or []:
            tools[t["function"]["name"]] = t["function"].get("parameters") or {}
        for m in body["messages"]:
            events.append(("result" if m["role"] == "tool" else m["role"], text_of(m.get("content"))))
    else:
        for t in body.get("tools") or []:
            for f in t.get("tools", [t]):  # namespaces nest tools
                if f.get("name"):
                    tools[f["name"]] = {**(f.get("parameters") or {}), **({"x-namespace": t["name"]} if f is not t else {})}
        items = body["input"] if isinstance(body["input"], list) else [{"role": "user", "content": body["input"]}]
        for i in items:
            if str(i.get("type", "")).endswith("_output"):
                events.append(("result", text_of(i.get("output"))))
            elif i.get("role"):
                events.append((i["role"], text_of(i.get("content"))))
    return tools, events


def fill(schema, known):
    """Fill required fields; known maps candidate field names to values."""
    props, args = schema.get("properties", {}), {}
    for name in props:
        if name in known:
            args[name] = known[name]
    for name in schema.get("required", []):
        if name not in args:
            kind = props.get(name, {}).get("type")
            enum = props.get(name, {}).get("enum")
            args[name] = enum[0] if enum else {"boolean": False, "integer": 1, "number": 1, "array": [], "object": {}}.get(kind, "x")
    return args


def decide(tools, events):
    start = max((i for i, (r, t) in enumerate(events) if r == "user" and DIRECTIVE.search(t)), default=None)
    if start is None:
        return ("text", "no script")
    script = DIRECTIVE.findall(events[start][1])
    results = [t for r, t in events[start:] if r == "result"]
    if len(results) >= len(script):
        return ("text", "DONE last_result=" + (results[-1][:400] if results else ""))
    op, arg = script[len(results)]
    if op == "sh":
        name = next((n for n in SHELL if n in tools), "bash")
        return ("tool", name, fill(tools.get(name, {}), {"command": arg, "cmd": arg}) or {"command": arg})
    if op == "sub":
        agent, prompt = arg.split("|", 1)
        prompt = base64.b64decode(prompt).decode()
        name = next((n for n in SUB if n in tools), "subagent")
        known = {k: prompt for k in ("prompt", "task", "message", "description")}
        known.update({k: agent for k in ("agent", "subagent_type", "agent_type", "agent_name")})
        return ("tool", name, fill(tools.get(name, {}), known))
    name, args = arg.split("|", 1)
    agent = re.search(r'"agent_id":\s*"([^"]+)"', "\n".join(results))
    return ("tool", name, json.loads(args.replace("$AGENT", agent.group(1) if agent else "")))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send(200, "application/json", b'{"data":[],"models":[],"object":"list"}')

    def send(self, code, ctype, data):
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        kind = "anthropic" if self.path.startswith("/anthropic") else "chat" if self.path.startswith("/chat") else "resp"
        if "messages" not in body and "input" not in body:
            return self.send(200, "application/json", b"{}")
        tools, events = normalize(kind, body)
        action = decide(tools, events)
        LOG.write(json.dumps({"t": round(time.time(), 2), "kind": kind, "model": body.get("model"),
                              "tools": sorted(tools), "events": len(events), "action": action,
                              "results": [t[:600] for r, t in events if r == "result"]}) + "\n")
        control = os.environ.get("MOCK_CONTROL", "")
        if control and any(r == "result" for r, _ in events) and os.path.exists(control + "/hold_model"):
            os.rename(control + "/hold_model", control + "/hold_model.hit")
            time.sleep(3600)
        if action[0] == "tool" and tools.get(action[1], {}).get("x-namespace"):
            action = (*action, tools[action[1]]["x-namespace"])
        frames = getattr(self, kind)(body, action)
        if body.get("stream"):
            data = "".join((f"event: {n}\n" if n else "") + f"data: {d if isinstance(d, str) else json.dumps(d)}\n\n" for n, d in frames[0])
            self.send(200, "text/event-stream", data.encode())
        else:
            self.send(200, "application/json", json.dumps(frames[1]).encode())

    def anthropic(self, body, action):
        mid, usage = f"msg_{time.time_ns()}", {"input_tokens": 10, "output_tokens": 5}
        if action[0] == "text":
            block, delta, stop = {"type": "text", "text": ""}, {"type": "text_delta", "text": action[1]}, "end_turn"
            full = {"type": "text", "text": action[1]}
        else:
            tid = f"toolu_{time.time_ns()}"
            block = {"type": "tool_use", "id": tid, "name": action[1], "input": {}}
            delta, stop = {"type": "input_json_delta", "partial_json": json.dumps(action[2])}, "tool_use"
            full = {**block, "input": action[2]}
        msg = {"id": mid, "type": "message", "role": "assistant", "model": body["model"], "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}
        events = [("message_start", {"type": "message_start", "message": msg}),
                  ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": block}),
                  ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": delta}),
                  ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                  ("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": usage}),
                  ("message_stop", {"type": "message_stop"})]
        return events, {**msg, "content": [full], "stop_reason": stop}

    def chat(self, body, action):
        base = {"id": f"c{time.time_ns()}", "created": int(time.time()), "model": body["model"]}
        usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        if action[0] == "text":
            msg, stop = {"role": "assistant", "content": action[1]}, "stop"
        else:
            msg = {"role": "assistant", "content": None, "tool_calls": [{"index": 0, "id": f"call_{time.time_ns()}", "type": "function", "function": {"name": action[1], "arguments": json.dumps(action[2])}}]}
            stop = "tool_calls"
        chunk = lambda delta, fin: {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]}
        events = [("", chunk(msg, None)), ("", {**chunk({}, stop), "usage": usage}), ("", "[DONE]")]
        return events, {**base, "object": "chat.completion", "choices": [{"index": 0, "message": msg, "finish_reason": stop}], "usage": usage}

    def resp(self, body, action):
        rid = f"resp_{time.time_ns()}"
        usage = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}
        if action[0] == "text":
            item = {"type": "message", "id": f"m{time.time_ns()}", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": action[1], "annotations": []}]}
        else:
            item = {"type": "function_call", "id": f"fc{time.time_ns()}", "call_id": f"call_{time.time_ns()}", "name": action[1], "arguments": json.dumps(action[2]), "status": "completed"}
            if len(action) > 3:
                item["namespace"] = action[3]
        resp = {"id": rid, "object": "response", "created_at": int(time.time()), "model": body["model"], "status": "completed", "output": [item], "usage": usage, "parallel_tool_calls": False, "tools": [], "tool_choice": "auto"}
        events = [("response.created", {"type": "response.created", "response": {**resp, "status": "in_progress", "output": []}}),
                  ("response.output_item.added", {"type": "response.output_item.added", "output_index": 0, "item": {**item, "status": "in_progress"}})]
        if action[0] == "text":
            events.append(("response.output_text.delta", {"type": "response.output_text.delta", "item_id": item["id"], "output_index": 0, "content_index": 0, "delta": action[1]}))
        else:
            events.append(("response.function_call_arguments.delta", {"type": "response.function_call_arguments.delta", "item_id": item["id"], "output_index": 0, "delta": item["arguments"]}))
        events += [("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": item}),
                   ("response.completed", {"type": "response.completed", "response": resp})]
        for n, (_, e) in enumerate(events):
            e["sequence_number"] = n
        return events, resp


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
