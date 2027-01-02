"""Plan-driven fake LLM with fault injection and strict history checks. usage: mock2.py PORT CTL_DIR HARNESS

CTL/plan.json: list of steps. One step is consumed by each main request answered successfully:
  {"text": "..."} or {"calls": [[name, args], ...]}, plus optional
  "outputs": what each command prints when it runs to its end; the history has to show exactly that
  "faults": list consumed first, one per request: 429 | 503 | cut | overflow | hold (the reply is sent three seconds late)
  "truncate_tail": N   stop because of the output limit N characters before the end of the last call's arguments
__R__ in the arguments and outputs becomes the number of the reply, so every effect key belongs to one issued call.
A reply that the next request does not show was lost by the harness; its step is then sent again (see judge.Script).
Requests that offer no tools are treated as summary requests and never consume a step.
CTL/limit (optional): reject a main request whose JSON body is longer than this, as a real context limit does.
CTL/prompts.json: the user messages, each with "after": the number of the newest reply when it was sent. The history has to show
them, all replies and all results, word for word and in order. HARNESS picks the fixed words it may add itself (judge.HOSTS).
Every request is logged to CTL/requests.jsonl with the problems found in its history, every reply to CTL/replies.json.
It proves mechanisms only, never task quality.
"""
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it out
from judge import HOSTS, Script, items

CTL = sys.argv[2]
LOCK = threading.Lock()
SCRIPT = Script([], HOSTS[sys.argv[3]])


def load(name, default):
    path = f"{CTL}/{name}"
    return json.load(open(path)) if os.path.exists(path) else default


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
        if os.environ.get("MOCK_KEYLOG"):
            with open(os.environ["MOCK_KEYLOG"], "a") as f:
                f.write(f"{self.headers.get('x-api-key')} {self.headers.get('authorization')}\n")
        kind = "anthropic" if self.path.startswith("/anthropic") else "chat" if self.path.startswith("/chat") else "resp"
        flat, main = items(kind, body), bool(body.get("tools"))
        with LOCK:
            SCRIPT.plan = load("plan.json", [])
            row, reply = SCRIPT.request(kind, flat, raw.decode(), main, load("prompts.json", []), load("limit", 0))
            with open(f"{CTL}/replies.tmp", "w") as f:
                json.dump(SCRIPT.replies, f)
            os.replace(f"{CTL}/replies.tmp", f"{CTL}/replies.json")
            with open(f"{CTL}/requests.jsonl", "a") as f:
                f.write(json.dumps({"t": time.time(), **row}) + "\n")
        fault = row["fault"]
        if row["bad"]:
            return self.fail(kind, 400, "invalid history: " + "; ".join(row["bad"]))
        if fault == 429:
            return self.fail(kind, 429, "rate limit exceeded", [("retry-after", "1")])
        if fault == 503:
            return self.fail(kind, 503, "service unavailable: overloaded")
        if fault in ("overflow", "limit"):
            return self.fail(kind, 400, "prompt is too long: 213462 tokens > 200000 maximum" if kind == "anthropic" else "Your input exceeds the context window of this model")
        if fault == "hold":
            time.sleep(3)
        frames, full = getattr(self, kind)(body, reply)
        if body.get("stream"):
            data = "".join((f"event: {e}\n" if e else "") + f"data: {d if isinstance(d, str) else json.dumps(d)}\n\n" for e, d in frames).encode()
            self.reply(200, "text/event-stream", data, cut=(data.index(b"CUT-HERE") / len(data)) if fault == "cut" and b"CUT-HERE" in data else 0.6 if fault == "cut" else False)
        else:
            data = json.dumps(full).encode()
            self.reply(200, "application/json", data, cut=0.6 if fault == "cut" else False)

    # --- wire formats: arguments are streamed in small pieces ----------------------------------------------
    def split(self, reply):
        return [(c["id"], c["name"], json.loads(c["args"]), c["sent"]) for c in reply["calls"]], any(c["truncated"] for c in reply["calls"])

    def anthropic(self, body, reply):
        calls, short = self.split(reply)
        use = {"input_tokens": len(json.dumps(body)) // 4, "output_tokens": 5}
        msg = {"id": f"msg_{time.time_ns()}", "type": "message", "role": "assistant", "model": body["model"], "content": [], "stop_reason": None, "stop_sequence": None, "usage": use}
        ev, full = [("message_start", {"type": "message_start", "message": msg})], []
        blocks = []
        if reply.get("think"):
            sig = reply["think"]
            blocks.append(({"type": "thinking", "thinking": "", "signature": ""}, [{"type": "thinking_delta", "thinking": "hmm"}, {"type": "signature_delta", "signature": sig}], {"type": "thinking", "thinking": "hmm", "signature": sig}))
        if reply.get("text"):
            blocks.append(({"type": "text", "text": ""}, [{"type": "text_delta", "text": reply["text"]}], {"type": "text", "text": reply["text"]}))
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

    def chat(self, body, reply):
        calls, short = self.split(reply)
        base = {"id": f"c{time.time_ns()}", "created": int(time.time()), "model": body["model"]}
        use = {"prompt_tokens": len(json.dumps(body)) // 4, "completion_tokens": 5, "total_tokens": 15}
        chunk = lambda d, fin=None: ("", {**base, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": d, "finish_reason": fin}]})
        ev = [chunk({"role": "assistant", "content": reply.get("text") or None})]
        for i, (cid, name, _, text) in enumerate(calls):
            ev.append(chunk({"tool_calls": [{"index": i, "id": cid, "type": "function", "function": {"name": name, "arguments": ""}}]}))
            ev += [chunk({"tool_calls": [{"index": i, "function": {"arguments": text[k:k + 20]}}]}) for k in range(0, len(text), 20)]
        stop = "length" if short else "tool_calls" if calls else "stop"
        ev += [chunk({}, stop), ("", {**base, "object": "chat.completion.chunk", "choices": [], "usage": use}), ("", "[DONE]")]
        msg = {"role": "assistant", "content": reply.get("text")}
        if calls:
            msg["tool_calls"] = [{"id": c, "type": "function", "function": {"name": n, "arguments": t}} for c, n, _, t in calls]
        return ev, {**base, "object": "chat.completion", "choices": [{"index": 0, "message": msg, "finish_reason": stop}], "usage": use}

    def resp(self, body, reply):
        calls, short = self.split(reply)
        use = {"input_tokens": len(json.dumps(body)) // 4, "output_tokens": 5, "total_tokens": 15, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}
        out = []
        if reply.get("text"):
            out.append({"type": "message", "id": f"msg_{time.time_ns()}", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": reply["text"], "annotations": []}]})
        out += [{"type": "function_call", "id": f"fc_{time.time_ns()}_{i}", "call_id": c, "name": n, "arguments": t, "status": "incomplete" if short else "completed"} for i, (c, n, _, t) in enumerate(calls)]
        resp = {"id": f"resp_{time.time_ns()}", "object": "response", "created_at": int(time.time()), "model": body["model"], "status": "incomplete" if short else "completed", "incomplete_details": {"reason": "max_output_tokens"} if short else None, "output": out, "usage": use, "parallel_tool_calls": True, "tools": [], "tool_choice": "auto"}
        ev = [("response.created", {"type": "response.created", "response": {**resp, "status": "in_progress", "output": []}})]
        for i, it in enumerate(out):
            if it["type"] == "message":
                ev.append(("response.output_item.added", {"type": "response.output_item.added", "output_index": i, "item": {**it, "status": "in_progress", "content": []}}))
                ev.append(("response.content_part.added", {"type": "response.content_part.added", "item_id": it["id"], "output_index": i, "content_index": 0, "part": {"type": "output_text", "text": "", "annotations": []}}))
                ev.append(("response.output_text.delta", {"type": "response.output_text.delta", "item_id": it["id"], "output_index": i, "content_index": 0, "delta": reply["text"]}))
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
    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # a killed harness drops its connections
            super().handle_error(request, client_address)


Server(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
