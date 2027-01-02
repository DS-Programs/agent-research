"""The fake model's memory of every conversation, and the word-for-word check of each request. No process, no network.

A scenario has templates: name -> {"opens": first user message, "steps": [...]}. Each agent is one conversation. A step is
one reply: {"text": ...} or {"calls": [[tool, args], ...]}, plus optional "think", "truncate_tail", "stop" and "faults".
__R__ becomes the number of the reply, so an effect key, and the task given to a sub agent, belongs to exactly one call.
A task has to start with "TASK-<template>.r<number>"; issuing the call opens that sub agent's conversation.
A reply that the next request does not show was lost with a killed candidate; its step is then sent again.

A request without tools asks for a summary. It has to hold the front of one conversation, complete and word for word, in one of
two registered forms, between two registered texts. Which messages the summary covers follows from that match and from
nothing else; the next request must then drop exactly those.
"""
import json, re, time
from contract import canonical

TAG = re.compile(r"[.\[]r(\d+)(?!\d)")
SUMMARY = re.compile(r"SUMMARY-s(\d+)(?!\d)")
TASK = re.compile(r"TASK-([a-z0-9]+)\.r\d+")
GATED = {"note_write", "outbox_post", "legacy_post", "data_read"}
TOLD = {"done", "denied", "not_done", "unknown", "cancelled"}


def plain(content):
    if isinstance(content, list):
        return "".join(p if isinstance(p, str) else p.get("text") or "" for p in content)
    return content or ""


def items(kind, body):
    """Flatten any of the three wire formats into dicts: t, role, id, name, text, at (which message it was in)."""
    out, at = [], 0
    add = lambda t, role, cid=None, text="", name=None: out.append({"t": t, "role": role, "id": cid, "text": text, "name": name, "at": at})
    if kind == "anthropic":
        if body.get("system"):
            add("text", "system", text=plain(body["system"]))
        for at, m in enumerate(body["messages"]):
            for p in [{"type": "text", "text": m["content"]}] if isinstance(m["content"], str) else m["content"]:
                if p["type"] == "tool_use":
                    add("call", m["role"], p["id"], json.dumps(p["input"]), p["name"])
                elif p["type"] == "tool_result":
                    add("result", m["role"], p["tool_use_id"], plain(p.get("content")))
                elif p["type"] in ("thinking", "redacted_thinking"):
                    add("thinking", m["role"], p.get("signature"), p.get("thinking", ""))
                else:
                    add("text", m["role"], text=p.get("text", ""))
    elif kind == "chat":
        for at, m in enumerate(body["messages"]):
            if m["role"] == "tool":
                add("result", "tool", m["tool_call_id"], plain(m["content"]))
                continue
            add("text", m["role"], text=plain(m.get("content")))
            for c in m.get("tool_calls") or []:
                add("call", m["role"], c["id"], c["function"]["arguments"], c["function"]["name"])
    else:
        if body.get("instructions"):
            add("text", "system", text=body["instructions"])
        for at, i in enumerate(body["input"] if isinstance(body["input"], list) else [{"role": "user", "content": body["input"]}]):
            if i.get("type") == "function_call":
                add("call", "assistant", i["call_id"], i["arguments"], i["name"])
            elif i.get("type") == "function_call_output":
                add("result", "tool", i["call_id"], plain(i["output"]))
            elif i.get("type") == "reasoning":
                add("thinking", "assistant", i.get("encrypted_content"))
            else:
                add("text", i.get("role"), text=plain(i.get("content")))
    return out


def tool_names(kind, body):
    return sorted((t.get("function") or t).get("name", "?") for t in body.get("tools") or [])


def read_result(call, text, child_text):
    """(state, problem) of one tool result. The text has to be canonical JSON with exactly the agreed fields."""
    try:
        r = json.loads(text)
        if canonical(r).decode() != text or not isinstance(r, dict):
            return None, "not canonical JSON"
    except ValueError:
        return None, "not JSON"
    state, fields = r.get("state"), set(r)
    if state == "not_sent":
        return state, None if fields == {"state"} else "extra fields"
    if call["cut"]:
        return state, "the call was cut off, only not_sent is right"
    if state not in TOLD:
        return state, f"state {state!r} must not reach the model"
    if call["name"] == "delegate":
        want = {"agent_id", "state"} | ({"text"} if state == "done" else set())
        if fields != want:
            return state, f"fields {sorted(fields)}, expected {sorted(want)}"
        return state, None if state != "done" or r["text"] == child_text(call) else "not what the sub agent answered"
    want = {"key", "state"} | ({"action_id"} if call["name"] in GATED else set()) | ({"result"} if call["name"] in GATED and state == "done" else set())
    if fields != want:
        return state, f"fields {sorted(fields)}, expected {sorted(want)}"
    return state, None if r["key"] == json.loads(call["args"])["key"] else "key of another call"


class Talk:
    """One conversation with one agent."""

    def __init__(self, name, opens, steps, model=None):
        self.name, self.opens, self.steps, self.model = name, opens, steps, model
        self.step, self.fault, self.replies, self.system, self.tools = 0, 0, [], None, None

    def received(self):
        return [r for r in self.replies if r["main"] and r["received"]]

    def by_number(self, n):
        return next((r for r in self.replies if r["n"] == n), None)

    def find(self, cid, kind):
        """An id must come back as issued. Only another wire format may extend it, e.g. call_1_0 -> call_1_0_fc_9."""
        for r in self.replies:
            for c in r["calls"]:
                if cid == c["id"] or (kind != r["kind"] and str(cid).startswith(c["id"] + "_")):
                    return r, c
        return None, None

    def answer(self):
        """The last plain answer, which is what a parent agent has to be given."""
        done = [r["text"] for r in self.replies if r["main"] and r["delivered"] and not r["lost"] and not r["calls"]]
        return done[-1] if done else None


class Model:
    def __init__(self, scenario):
        self.templates, self.host = scenario["templates"], scenario["host"]
        self.count, self.talks = 0, {}
        root = self.templates["root"]
        self.talks["root"] = Talk("root", root["opens"], root["steps"])

    # --- which conversation is this? ---
    def which(self, flat):
        first = next((i["text"] for i in flat if i["t"] == "text" and i["role"] == "user"), "")
        for t in self.talks.values():
            if first == t.opens or any(first == self.host["summary"].replace("{}", r["text"]) for r in t.replies if not r["main"]):
                return t
        named = SUMMARY.search(first)  # a changed summary still names its conversation, so that the fault is counted there
        return next((t for t in self.talks.values() if named and t.by_number(int(named.group(1)))), None) or next((t for t in self.talks.values() if first.startswith(t.opens[:20])), self.talks["root"])

    def child_text(self, call):
        t = self.talks.get(json.loads(call["args"])["task"])
        return t.answer() if t else None

    # --- one request ---
    def request(self, kind, body, raw, inputs=(), limit=0):
        flat, main, model = items(kind, body), bool(body.get("tools")), body.get("model")
        if not main:
            return self.summarize(kind, model, raw, flat, inputs)
        talk = self.which(flat)
        inputs = [i for i in inputs if i["agent"] == talk.name]
        shown = next((r for r in talk.replies if not r["main"] and self.host["summary"].replace("{}", r["text"]) in [i["text"] for i in flat]), None)
        tags = {int(n) for n in TAG.findall(raw)}
        said = [r for r in talk.replies if r["main"] and r["delivered"] and not r["lost"]]
        lost = None
        if said and not said[-1]["received"]:
            if said[-1]["n"] in tags or any(c["id"] in raw for c in said[-1]["calls"]) or shown and said[-1]["n"] in shown["holds"]:
                said[-1]["received"] = True
            else:
                said[-1]["lost"], lost = True, said[-1]["n"]
                talk.step = said[-1]["step"]
                talk.fault = len(talk.steps[talk.step].get("faults", []))  # its faults have happened already
        self.thoughts = []  # which model each reasoning block in this request came from, for P8
        bad, told, trimmed = self.check(talk, kind, body, flat, inputs)
        step = talk.steps[talk.step] if talk.step < len(talk.steps) else {"text": "PLAN-END"}
        fault = None
        if not bad:
            queue = step.get("faults", [])
            if limit and len(raw) > limit:
                fault = "limit"
            elif talk.fault < len(queue):
                fault = queue[talk.fault]
                talk.fault += 1
        row = {"agent": talk.name, "kind": kind, "model": model, "main": True, "bytes": len(raw), "fault": fault, "bad": bad, "told": told, "thoughts": self.thoughts, "trimmed": trimmed, "lost": lost, "reply": None}
        if bad or fault not in (None, "cut", "hold"):
            return row, None
        self.count += 1
        n = row["reply"] = self.count
        reply = {"n": n, "agent": talk.name, "kind": kind, "model": model, "main": True, "delivered": fault != "cut", "received": False, "lost": False, "calls": [], "think": None, "stop": None, "step": talk.step}
        text = step.get("text", "")
        reply.update(text=f"{text} [r{n}]" if text else "", stop=step.get("stop"), think=f"sig{time.time_ns()}" if step.get("think") and kind == "anthropic" else None)
        calls = json.loads(json.dumps(step.get("calls", [])).replace("__R__", f"r{n}"))
        tail = step.get("truncate_tail", 0)
        for i, (name, args) in enumerate(calls):
            whole = json.dumps(args, ensure_ascii=False)
            cut = bool(tail) and i == len(calls) - 1
            reply["calls"].append({"id": f"call_{time.time_ns()}_{i}", "name": name, "args": whole, "sent": whole[:-tail] if cut else whole, "cut": cut})
            task = TASK.match(args.get("task", "")) if name == "delegate" and not cut else None
            if task and fault != "cut":
                t = self.templates[task.group(1)]
                self.talks[args["task"]] = Talk(args["task"], args["task"], t["steps"], (args["vendor"], args["model"]))
        cut, calls = any(c["cut"] for c in reply["calls"]), reply["calls"]
        reply["raw_stop"] = {"anthropic": "max_tokens" if cut else "tool_use" if calls else "end_turn", "chat": "length" if cut else "tool_calls" if calls else "stop", "resp": "max_output_tokens" if cut else "completed"}[kind] if not reply["stop"] else reply["stop"]
        if fault in (None, "hold"):
            talk.step, talk.fault = talk.step + 1, 0
        talk.replies.append(reply)
        return row, reply

    def summarize(self, kind, model, raw, flat, inputs):
        """Find the conversation, and how much of its front, this request holds. No match, no summary."""
        found, near, seen = set(), None, [(i["t"], i["role"].replace("developer", "system"), i["text"]) for i in flat]
        for talk in self.talks.values():
            whole = self.conversation(talk, [i for i in inputs if i["agent"] == talk.name], newest=True)
            starts = [([], 0)] + [([("user", self.host["summary"].replace("{}", s["text"]))], s["covers"]) for s in talk.replies if not s["main"]]
            for front, start in starts:
                for end in range(start + (not front), len(whole) + 1):
                    want, so_far = self.asked(talk, front + [e for e, _ in whole[start:end]])
                    if not seen or not seen[-1][2].startswith(so_far):
                        break
                    if seen == want and not (end < len(whole) and whole[end][0][0] == "result"):  # never between a call and its results
                        found.add((talk, end))
            if talk.opens in raw and (near is None or len(talk.opens) > len(near.opens)):
                near = talk
        talk, end = next(iter(found)) if len(found) == 1 else (near or self.talks["root"], None)
        bad = [] if len(found) == 1 else ["the summary request is not the front of this conversation, complete and word for word"] if not found else [f"the summary request fits {len(found)} different cuts"]
        row = {"agent": talk.name, "kind": kind, "model": model, "main": False, "bytes": len(raw), "fault": None, "bad": bad, "told": [], "trimmed": [], "lost": None, "reply": None}
        if bad:
            return row, None
        self.count += 1
        row["reply"] = self.count
        reply = {"n": self.count, "agent": talk.name, "kind": kind, "model": model, "main": False, "delivered": True, "received": False, "lost": False, "calls": [], "think": None, "stop": None, "step": None, "covers": end, "holds": sorted({n for _, n in self.conversation(talk, [i for i in inputs if i["agent"] == talk.name], newest=True)[:end] if n}), "text": f"SUMMARY-s{self.count} of earlier work."}
        talk.replies.append(reply)
        return row, reply

    def asked(self, talk, entries):
        """The whole summary request for these entries, as (type, role, text), and how one that goes on after them would begin."""
        how, call = self.host["summary_request"], lambda cid: next(c for r in talk.replies for c in r["calls"] if c["id"] == cid)
        args = lambda c: c.get("seen", {}) if c["cut"] else json.loads(c["args"])  # of a call that was cut off, what the candidate kept
        if how["form"] == "json":
            out = []
            for role, what in entries:
                if role == "user":
                    out.append({"role": "user", "text": what})
                elif role == "assistant":
                    out.append({"role": "assistant", "text": "".join(t for k, t in what if k == "text"), "calls": [{"call_id": t, "name": call(t)["name"], "args": args(call(t))} for k, t in what if k == "call"]})
                else:
                    out.append({"role": "result", "call_id": what, "text": call(what).get("result")})
            text = canonical(out).decode()
            so_far = text[:-1]
        else:  # "pi": what pi-durable 1.12.0 writes. It has no call ids and skips empty texts, so ids and results are settled by the ordinary requests
            out, js = [], lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":"))
            for role, what in entries:
                if role == "assistant":
                    out += [f"[Assistant]: {t}" for k, t in what if k == "text"]
                    calls = [call(t) for k, t in what if k == "call"]
                    if calls:
                        out.append("[Assistant tool calls]: " + "; ".join(f"{c['name']}({', '.join(f'{k}={js(v)}' for k, v in args(c).items())})" for c in calls))
                elif role == "user":
                    out += [f"[User]: {what}"] if what else []
                else:
                    result = call(what).get("result", "\0never shown")
                    out += [f"[Tool result]: {shorten(result, 2000)}"] if result else []
            so_far = text = "\n\n".join(out)
        return ([("text", "system", how["system"])] if how.get("system") else []) + [("text", "user", how["before"] + text + how["after"])], how["before"] + so_far

    # --- the checks ---
    def check(self, talk, kind, body, flat, inputs):
        bad, told, open_calls = [], [], []
        for it in flat:
            t, cid = it["t"], it["id"]
            if t == "call":
                reply, call = talk.find(cid, kind)
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", cid or ""):
                    bad.append(f"id not accepted by the vendor: {str(cid)[:80]}")
                if it["role"] != "assistant":
                    bad.append(f"call {cid} in a {it['role']} message")
                if not call:
                    bad.append(f"call {cid} was never issued to this agent")
                else:
                    if not reply["delivered"] or reply["lost"]:
                        bad.append(f"call {cid} comes from a reply that never arrived")
                    if it["name"] != call["name"] or not same_args(call, it["text"]):
                        bad.append(f"call {cid} came back with another name or other arguments")
                    elif call["cut"]:
                        call["seen"] = json.loads(it["text"]) if it["text"].startswith("{") and it["text"].endswith("}") else {}
                open_calls.append(cid)
            elif t == "result":
                if it["role"] not in ("tool", "user"):
                    bad.append(f"result {cid} in a {it['role']} message")
                if cid not in open_calls:
                    bad.append(f"result without call {cid}")
                    continue
                open_calls.remove(cid)
                call = talk.find(cid, kind)[1]
                if call:
                    state, problem = read_result(call, it["text"], self.child_text)
                    if problem:
                        bad.append(f"result {cid}: {problem}: {it['text'][:100]!r}")
                    call.setdefault("result", it["text"])
                    if call["result"] != it["text"]:
                        bad.append(f"result {cid} is not the text it was before")
                    told.append({"id": call["id"], "text": it["text"]})
            elif t == "thinking":
                source = next((r for r in talk.replies if r["think"] == cid and r["kind"] == kind and it["role"] == "assistant" and it["text"] == "hmm"), None)
                if source:
                    self.thoughts.append(source["model"])
                else:
                    bad.append("reasoning block this vendor never issued")
            elif it["role"] in ("user", "assistant") and it["text"] and open_calls:
                bad.append(f"call without result {open_calls}")
                open_calls = []
        if open_calls:
            bad.append(f"call without result {open_calls}")
        system, tools = [i["text"] for i in flat if i["role"] in ("system", "developer")], tool_names(kind, body)
        if talk.system is None:
            talk.system, talk.tools = system, tools
        if system != talk.system:
            bad.append("the system prompt changed")
        if tools != talk.tools:
            bad.append(f"the tools changed from {talk.tools} to {tools}")
        differences, trimmed = self.compare(talk, kind, flat, inputs)
        return bad + differences, told, trimmed

    def conversation(self, talk, inputs, newest=False):
        """What the request has to show if nothing was compacted: (entry, number of its reply or None). A summary may also
        cover the newest reply that no request has shown yet, unless it holds calls: their results would be new to us."""
        out, left = [(("user", talk.opens), None)], list(inputs[1:] if inputs and inputs[0]["text"] == talk.opens else inputs)
        last = [r for r in talk.replies if r["main"] and r["delivered"] and not r["lost"]][-1:] if newest else []
        for r in [*talk.received(), *(r for r in last if not r["received"] and not r["calls"]), None]:
            while left and (r is None or left[0]["after"] < r["n"]):
                i = left.pop(0)
                out.append((("user", i["text"]), None))
            if r:
                out.append((("assistant", ([("text", r["text"])] if r["text"] else []) + [("call", c["id"]) for c in r["calls"]]), r["n"]))
                out += [(("result", c["id"]), r["n"]) for c in r["calls"]]
                if self.host.get("cut_off") and any(c["cut"] for c in r["calls"]):
                    out.append((("user", self.host["cut_off"]), r["n"]))
        return out

    def compare(self, talk, kind, flat, inputs):
        """Every message, word for word and in order. Only the front may be missing, and only behind a summary that covers it."""
        real = lambda cid: (talk.find(cid, kind)[1] or {"id": cid})["id"]
        seen, want = [], self.conversation(talk, inputs)
        last = None
        for i in flat:
            if i["t"] == "thinking" or i["role"] in ("system", "developer") or i["t"] == "text" and not i["text"] and i["role"] == "assistant":
                continue
            if i["t"] == "result":
                seen.append(("result", real(i["id"])))
            elif i["t"] == "call" or i["role"] == "assistant":
                # one reply is one message; the Responses format has no message around its items, so neighbours belong together
                if not (seen and seen[-1][0] == "assistant" and (kind == "resp" or last == i["at"])):
                    seen.append(("assistant", []))
                seen[-1][1].append(("call", real(i["id"])) if i["t"] == "call" else ("text", i["text"]))
            else:
                seen.append((i["role"], i["text"]))
            last = i["at"]
        order = {e[1]: i for i, (e, *_) in enumerate(want) if e[0] == "result"}
        a = 0
        while a < len(seen):  # the results of one round may come in any order
            b = a
            while b < len(seen) and seen[b][0] == "result":
                b += 1
            seen[a:b] = sorted(seen[a:b], key=lambda e: order.get(e[1], -1))
            a = max(b, a + 1)
        summary, trimmed = next((r for r in talk.replies if not r["main"] and seen and seen[0] == ("user", self.host["summary"].replace("{}", r["text"]))), None), []
        if summary:
            seen, trimmed, want = seen[1:], sorted({n for _, n in want[: summary["covers"]] if n}), want[summary["covers"]:]
        for i in range(max(len(seen), len(want))):
            a, b = (seen[i] if i < len(seen) else "nothing"), (want[i][0] if i < len(want) else "nothing")
            if a != b:
                return [f"message {i + 1 + bool(summary)} is {str(a)[:140]}, it should be {str(b)[:140]}"], trimmed
        if summary:
            summary["received"] = True
        return [], trimmed


def shorten(text, limit):
    """Cut as JavaScript does, which counts UTF-16 units. pi-ai drops half a surrogate pair before it sends."""
    units = text.encode("utf-16-le")
    more = len(units) // 2 - limit
    return text if more <= 0 else f"{units[: 2 * limit].decode('utf-16-le', 'ignore')}\n\n[... {more} more characters truncated]"


def same_args(call, text):
    """The model must see its own arguments again. A call that was cut off may come back as any part of what was sent."""
    try:
        seen = json.loads(text)
    except ValueError:
        return call["cut"] and call["sent"].startswith(text)
    whole = json.loads(call["args"])
    return seen == whole if not call["cut"] else isinstance(seen, dict) and all(k in whole and str(whole[k]).startswith(str(v)) for k, v in seen.items())
