"""Plan-driven fake LLM with fault injection and strict history checks. usage: mock.py CTL_DIR   (prints its port)

CTL/plan.json: list of steps. One step is consumed by each main request answered successfully:
  {"text": "..."} or {"calls": [[name, args], ...]}, plus optional
  "faults": list consumed first, one per request: 429 | 503 | cut | overflow
  "truncate": N   stop because of the output limit after N characters of the last call's arguments
Requests that offer no tools are treated as summary requests and never consume a step.
CTL/limit (optional): reject a main request whose JSON body is longer than this, as a real context limit does.
Every request is logged to CTL/requests.jsonl with the protocol violations found in its history.
It proves mechanisms only, never task quality.
"""
import json, os, re, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer

CTL = sys.argv[1]
LOCK = threading.Lock()
S = {"step": 0, "fault": 0, "issued": {}, "sig": {}}


def items(kind, body):
    """Flatten a request into (role, id, text, extra)."""
    out = []
    if kind == "anthropic":
        for m in body["messages"]:
            parts = [{"type": "text", "text": m["content"]}] if isinstance(m["content"], str) else m["content"]
            for p in parts:
                t = p["type"]
                if t == "tool_use":
                    out.append(("call", p["id"], json.dumps(p["input"]), m["role"]))
                elif t == "tool_result":
                    out.append(("result", p["tool_use_id"], json.dumps(p.get("content")), m["role"]))
                elif t == "thinking":
                    out.append(("thinking", p.get("signature"), p.get("thinking", ""), m["role"]))
                else:
                    out.append((m["role"], None, p.get("text", ""), None))
    elif kind == "chat":
        for m in body["messages"]:
            if m["role"] == "tool":
                out.append(("result", m["tool_call_id"], json.dumps(m["content"]), None))
                continue
            out.append((m["role"], None, json.dumps(m.get("content")), None))
            out += [("call", c["id"], c["function"]["arguments"], None) for c in m.get("tool_calls") or []]
    else:
        for i in body["input"] if isinstance(body["input"], list) else [{"role": "user", "content": body["input"]}]:
            if i.get("type") == "function_call":
                out.append(("call", i["call_id"], i["arguments"], None))
            elif i.get("type") == "function_call_output":
                out.append(("result", i["call_id"], json.dumps(i["output"]), None))
            elif i.get("type") == "reasoning":
                out.append(("thinking", i.get("encrypted_content"), "", None))
            else:
                out.append((i.get("role"), None, json.dumps(i.get("content")), None))
    return out


def violations(kind, flat):
    bad, open_calls, seen = [], [], set()
    for role, cid, text, _ in flat:
        if role == "call":
            open_calls.append(cid)
            if cid in seen:
                bad.append(f"duplicate call id {cid}")
            seen.add(cid)
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", cid or ""):
                bad.append(f"id not accepted by the vendor: {cid[:80]}")
            try:
                json.loads(text)
            except ValueError:
                bad.append("call arguments are not JSON")
        elif role == "result":
            if cid in open_calls:
                open_calls.remove(cid)
            else:
                bad.append(f"result without call {cid}")
        elif role == "thinking":
            if S["sig"].get(cid) != kind:
                bad.append("reasoning block this vendor never issued")
        elif open_calls and role in ("user", "assistant"):
            bad.append(f"call without result {open_calls}")
            open_calls = []
    if open_calls:
        bad.append(f"call without result {open_calls}")
    return bad


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.reply(200, "application/json", b"{}")

    def reply(self, code, ctype, data, cut=False, extra=()):
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(data)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data[: int(len(data) * cut)] if cut else data)
        if cut:
            self.wfile.flush()
            self.close_connection = True
            self.connection.close()

    def fail(self, kind, code, text, extra=()):
        err = {"type": "error", "error": {"type": "invalid_request_error" if code == 400 else "rate_limit_error" if code == 429 else "overloaded_error", "message": text}}
        self.reply(code, "application/json", json.dumps(err).encode(), extra=extra)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("content-length", 0)))
        body = json.loads(raw or b"{}")
        kind = "anthropic" if self.path.startswith("/anthropic") else "chat" if self.path.startswith("/chat") else "resp"
        flat = items(kind, body)
        main = bool(body.get("tools"))
        bad = violations(kind, flat)
        with LOCK:
            plan = json.load(open(f"{CTL}/plan.json"))
            step = plan[S["step"]] if S["step"] < len(plan) else {"text": "PLAN-END"}
            fault = None
            if main:
                queue = step.get("faults", [])
                if S["fault"] < len(queue):
                    fault = queue[S["fault"]]
                    S["fault"] += 1
            limit = int(open(f"{CTL}/limit").read()) if os.path.exists(f"{CTL}/limit") else 0
            if limit and len(raw) > limit:
                fault = "overflow"
            done = main and not bad and not fault
            if done:
                S["step"] += 1
                S["fault"] = 0
            n = S["step"]
        texts = "\n".join(t for _, _, t, _ in flat)
        with LOCK, open(f"{CTL}/requests.jsonl", "a") as f:
            f.write(json.dumps({"t": time.time(), "kind": kind, "main": main, "bytes": len(raw), "fault": fault, "bad": bad, "step": n, "goal": "GOAL-7f3a" in texts + json.dumps(body.get("system", "")) + str(body.get("instructions", "")),
                "roles": [r for r, *_ in flat][-12:], "results": [t[:300] for r, _, t, _ in flat if r == "result"][-6:], "thinking": sum(r == "thinking" for r, *_ in flat)}) + "\n")
        if bad:
            return self.fail(kind, 400, "invalid history: " + "; ".join(bad))
        if fault == 429:
            return self.fail(kind, 429, "rate limit exceeded", [("retry-after", "1")])
        if fault == 503:
            return self.fail(kind, 503, "service unavailable: overloaded")
        if fault == "overflow":
            return self.fail(kind, 400, "prompt is too long: 213462 tokens > 200000 maximum" if kind == "anthropic" else "Your input exceeds the context window of this model")
        action = step if main else {"text": "SUMMARY of earlier work." + (" GOAL-7f3a kept." if "GOAL-7f3a" in texts else "")}
        frames, full = getattr(self, kind)(body, action)
        if body.get("stream"):
            data = "".join((f"event: {e}\n" if e else "") + f"data: {d if isinstance(d, str) else json.dumps(d)}\n\n" for e, d in frames).encode()
            self.reply(200, "text/event-stream", data, cut=(data.index(b"CUT-HERE") / len(data)) if fault == "cut" and b"CUT-HERE" in data else 0.6 if fault == "cut" else False)
        else:
            data = json.dumps(full).encode()
            self.reply(200, "application/json", data, cut=0.6 if fault == "cut" else False)

    # --- wire formats: arguments are streamed in small pieces ----------------------------------------------
    def split(self, action):
        calls = []
        for i, (name, args) in enumerate(action.get("calls", [])):
            text = json.dumps(args)
            cut = "truncate" in action and i == len(action["calls"]) - 1
            calls.append((f"call_{time.time_ns()}_{i}", name, args, text[: action["truncate"]] if cut else text))
        return calls, "truncate" in action

    def anthropic(self, body, action):
        calls, short = self.split(action)
        use = {"input_tokens": len(json.dumps(body)) // 4, "output_tokens": 5}
        msg = {"id": f"msg_{time.time_ns()}", "type": "message", "role": "assistant", "model": body["model"], "content": [], "stop_reason": None, "stop_sequence": None, "usage": use}
        ev, full = [("message_start", {"type": "message_start", "message": msg})], []
        blocks = []
        if action.get("think"):
            sig = f"sig{time.time_ns()}"
            S["sig"][sig] = "anthropic"
            blocks.append(({"type": "thinking", "thinking": "", "signature": ""}, [{"type": "thinking_delta", "thinking": "hmm"}, {"type": "signature_delta", "signature": sig}], {"type": "thinking", "thinking": "hmm", "signature": sig}))
        if action.get("text"):
            blocks.append(({"type": "text", "text": ""}, [{"type": "text_delta", "text": action["text"]}], {"type": "text", "text": action["text"]}))
        for cid, name, args, text in calls:
            blocks.append(({"type": "tool_use", "id": cid, "name": name, "input": {}}, [{"type": "input_json_delta", "partial_json": text[i:i + 20]} for i in range(0, len(text), 20)], {"type": "tool_use", "id": cid, "name": name, "input": args}))
        for i, (start, deltas, whole) in enumerate(blocks):
            ev.append(("content_block_start", {"type": "content_block_start", "index": i, "content_block": start}))
            ev += [("content_block_delta", {"type": "content_block_delta", "index": i, "delta": d}) for d in deltas]
            ev.append(("content_block_stop", {"type": "content_block_stop", "index": i}))
            full.append(whole)
        stop = "max_tokens" if short else "tool_use" if calls else "end_turn"
        ev += [("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": use}), ("message_stop", {"type": "message_stop"})]
        return ev, {**msg, "content": full, "stop_reason": stop}

    def chat(self, body, action):
        calls, short = self.split(action)
        base = {"id": f"c{time.time_ns()}", "created": int(time.time()), "model": body["model"]}
        use = {"prompt_tokens": len(json.dumps(body)) // 4, "completion_tokens": 5, "total_tokens": 15}
        chunk = lambda d, fin=None: ("", {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": d, "finish_reason": fin}]})
        ev = [chunk({"role": "assistant", "content": action.get("text") or None})]
        for i, (cid, name, _, text) in enumerate(calls):
            ev.append(chunk({"tool_calls": [{"index": i, "id": cid, "type": "function", "function": {"name": name, "arguments": ""}}]}))
            ev += [chunk({"tool_calls": [{"index": i, "function": {"arguments": text[k:k + 20]}}]}) for k in range(0, len(text), 20)]
        stop = "length" if short else "tool_calls" if calls else "stop"
        ev += [chunk({}, stop), ("", {**base, "object": "chat.completion.chunk", "choices": [], "usage": use}), ("", "[DONE]")]
        msg = {"role": "assistant", "content": action.get("text")}
        if calls:
            msg["tool_calls"] = [{"id": c, "type": "function", "function": {"name": n, "arguments": t}} for c, n, _, t in calls]
        return ev, {**base, "object": "chat.completion", "choices": [{"index": 0, "message": msg, "finish_reason": stop}], "usage": use}

    def resp(self, body, action):
        calls, short = self.split(action)
        use = {"input_tokens": len(json.dumps(body)) // 4, "output_tokens": 5, "total_tokens": 15, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}
        out = []
        if action.get("text"):
            out.append({"type": "message", "id": f"msg_{time.time_ns()}", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": action["text"], "annotations": []}]})
        out += [{"type": "function_call", "id": f"fc_{time.time_ns()}_{i}", "call_id": c, "name": n, "arguments": t, "status": "incomplete" if short else "completed"} for i, (c, n, _, t) in enumerate(calls)]
        resp = {"id": f"resp_{time.time_ns()}", "object": "response", "created_at": int(time.time()), "model": body["model"], "status": "incomplete" if short else "completed", "incomplete_details": {"reason": "max_output_tokens"} if short else None, "output": out, "usage": use, "parallel_tool_calls": True, "tools": [], "tool_choice": "auto"}
        ev = [("response.created", {"type": "response.created", "response": {**resp, "status": "in_progress", "output": []}})]
        for i, it in enumerate(out):
            if it["type"] == "message":
                ev.append(("response.output_item.added", {"type": "response.output_item.added", "output_index": i, "item": {**it, "status": "in_progress", "content": []}}))
                ev.append(("response.content_part.added", {"type": "response.content_part.added", "item_id": it["id"], "output_index": i, "content_index": 0, "part": {"type": "output_text", "text": "", "annotations": []}}))
                ev.append(("response.output_text.delta", {"type": "response.output_text.delta", "item_id": it["id"], "output_index": i, "content_index": 0, "delta": action["text"]}))
            else:
                ev.append(("response.output_item.added", {"type": "response.output_item.added", "output_index": i, "item": {**it, "arguments": "", "status": "in_progress"}}))
                ev += [("response.function_call_arguments.delta", {"type": "response.function_call_arguments.delta", "item_id": it["id"], "output_index": i, "delta": it["arguments"][k:k + 20]}) for k in range(0, len(it["arguments"]), 20)]
            ev.append(("response.output_item.done", {"type": "response.output_item.done", "output_index": i, "item": it}))
        last = "response.incomplete" if short else "response.completed"
        ev.append((last, {"type": last, "response": resp}))
        for n, (_, e) in enumerate(ev):
            e["sequence_number"] = n
        return ev, resp


class Server(ThreadingHTTPServer):
    def server_bind(self):
        """HTTPServer also looks up the name of this machine here, which can take half a minute on macOS. Nothing uses that name."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


server = Server(("127.0.0.1", 0), H)
print(server.server_port, flush=True)
server.serve_forever()
