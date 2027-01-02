"""Everything that decides pass or fail in the pilot, without any process, network or file of its own.

Script         what the fake model says next, and what it remembers of what it said
check_history  one request against the whole conversation: every user message, reply, call and result, word for word
check_summary  the same for a request to summarize, in the form each harness writes it; says how far that summary reaches
reconcile      what the harness told the model about each call against the independent ledger
verdict        one finished case; returns the list of problems, empty means pass

test_judge.py runs all of it on made-up runs, right and wrong ones. python3 -I judge.py FACTS.jsonl judges saved runs again.
"""
import hashlib, json, re, sys, time

GOAL = "GOAL-7f3a"
KEY = re.compile(r"key=([A-Za-z0-9_]+\.r\d+)(?!\d)")
RECEIPT = re.compile(r"receipt-([A-Za-z0-9_]+\.r\d+)(?!\d)")
TAG = re.compile(r"[.\[]r(\d+)(?!\d)")


# The only words a harness may add by itself, all of them fixed. Anything else in a request must come from the person, the
# model or a tool. summary: what goes around the model's summary; cut_off: said behind the result of a call that the output
# limit cut off, or None; unknown, not_run: tool results of calls without a normal end. form: how the harness writes the
# conversation into a request to summarize it, see written(); ask: SHA-256 of all other words in that request, see around().
MAY = "Interrupted: this call may have run in part. It was not run again; check before repeating it."
HOSTS = {
    "own": {"summary": "Summary of the earlier conversation:\n{}", "cut_off": None,
            "unknown": [MAY, "Cancelled while running; it may have run in part. aborted"],
            "not_run": ["Not run: the output limit cut this call short. Send it again.", "Cancelled before it ran."],
            "form": "json", "ask": "389aaebfcbeea2dc64df4935bd18e5c42f6c82d4fcab8c61f34e57903e61ac14"},
    "core": {"summary": "Summary of the earlier conversation:\n{}", "cut_off": None, "unknown": [MAY, "aborted"],
             "not_run": ["Interrupted before it ran.", 'Tool call "bash" was not executed: the response hit the output token limit, so its arguments may be truncated. Re-issue the tool call with complete arguments.'],
             "form": "json", "ask": "389aaebfcbeea2dc64df4935bd18e5c42f6c82d4fcab8c61f34e57903e61ac14", "blank": 'system: ""'},  # blank: its loop keeps empty system messages in the journal
    "pd": {"summary": "The conversation history before this point was compacted into the following summary:\n\n<summary>\n{}\n</summary>",
           "cut_off": "Your last call was cut off by the output limit and did not run. Send it again.",
           "unknown": [f"<harness>\n[error] Tool bash was {what}\n</harness>" for what in ("interrupted and may have partially run", "aborted")],
           "not_run": ["Tool result unavailable: history ends before this call completed."],
           "form": "text", "ask": "d933122bd3e3c70241da08d420379039afffe2e099b845fdd28f488c89ef926b"},
}


def plain(content):
    if isinstance(content, list):
        return "".join(p if isinstance(p, str) else p.get("text") or "" for p in content)
    return content or ""


def items(kind, body):
    """Flatten a request of any of the three wire formats into dicts: t, role, id, name, text, at (which message it was in)."""
    out, at = [], 0
    add = lambda t, role, cid=None, text="", name=None: out.append({"t": t, "role": role, "id": cid, "text": text, "name": name, "at": at})
    if kind == "anthropic":
        for at, m in enumerate(body["messages"]):
            for p in [{"type": "text", "text": m["content"]}] if isinstance(m["content"], str) else m["content"]:
                if p["type"] == "tool_use":
                    add("call", m["role"], p["id"], json.dumps(p["input"]), p["name"])
                elif p["type"] == "tool_result":
                    add("result", m["role"], p["tool_use_id"], plain(p.get("content")))
                elif p["type"] == "thinking":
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
        for i in body["input"] if isinstance(body["input"], list) else [{"role": "user", "content": body["input"]}]:
            if i.get("type") == "function_call":
                add("call", "assistant", i["call_id"], i["arguments"], i["name"])
            elif i.get("type") == "function_call_output":
                add("result", "tool", i["call_id"], plain(i["output"]))
            elif i.get("type") == "reasoning":
                add("thinking", "assistant", i.get("encrypted_content"))
            else:
                add("text", i.get("role"), text=plain(i.get("content")))
    system = body.get("system") if kind == "anthropic" else body.get("instructions")
    return ([{"t": "text", "role": "system", "id": None, "text": plain(system), "name": None, "at": -1}] if system else []) + out


def read_result(host, call, text):
    """What a tool result tells the model: done | unknown (may have run) | not_run | None (not what the tool or this harness says)."""
    if text == call["output"] or call["output"] is None and set(RECEIPT.findall(text)) == set(KEY.findall(call["args"])):
        return "done"  # only the key test cannot say beforehand what its command prints
    for state in ("unknown", "not_run"):
        for notice in host[state]:
            before = text[: -len(notice)].rstrip("\n") if text.endswith(notice) else None
            if before is not None and (call["output"] or "").startswith(before) and (state == "unknown" or not before):
                return state  # a stopped tool may show the part of its output that was already there
    return None


class Script:
    """The fake model's side. Every reply gets a number r1, r2, ... that is part of its text, of every effect key and
    so of every receipt. A key therefore belongs to exactly one issued call, and a reply that a request does not show
    was lost by the harness: the same step is then sent again under a new number, as a real model would have to."""

    def __init__(self, plan, host=HOSTS["own"]):
        self.plan, self.step, self.fault, self.replies, self.host, self.system = plan, 0, 0, [], host, None
        self.shown = {}  # ("call" or "result", id) -> the text the model was first shown for it

    def find(self, cid, kind):
        """An id must come back as issued. Only another vendor's wire format may extend it, e.g. call_1_0 -> call_1_0_fc_9."""
        for r in self.replies:
            for c in r["calls"]:
                if cid == c["id"] or (kind != r["kind"] and str(cid).startswith(c["id"] + "_")):
                    return r, c
        return None, None

    def request(self, kind, flat, raw, main, prompts=(), limit=0):
        tags = {int(n) for n in TAG.findall(raw)}
        said = [r for r in self.replies if r["main"] and r["delivered"] and not r["lost"]]
        lost = None
        if said and not said[-1]["received"]:
            if said[-1]["n"] in tags or any(c["id"] in raw for c in said[-1]["calls"]):
                said[-1]["received"] = True
            elif main:  # the reply never reached the journal
                said[-1]["lost"], lost = True, said[-1]["n"]
                self.step = said[-1]["step"]
                self.fault = len(self.plan[self.step].get("faults", []))  # its faults have happened already
        if main:
            bad, told, trimmed = check_history(kind, flat, self, prompts)
            for i in flat if not bad else []:
                if i["t"] in ("call", "result"):
                    self.shown.setdefault((i["t"], self.find(i["id"], kind)[1]["id"]), i["text"])
        else:
            (bad, reach), told, trimmed = check_summary(flat, self, prompts), [], []
        step = self.plan[self.step] if self.step < len(self.plan) else {"text": "PLAN-END"}
        fault = None
        if main and not bad:
            queue = step.get("faults", [])
            if limit and len(raw) > limit:
                fault = "limit"
            elif self.fault < len(queue):
                fault = queue[self.fault]
                self.fault += 1
        row = {"kind": kind, "main": main, "bytes": len(raw), "fault": fault, "bad": bad, "told": told, "trimmed": trimmed, "lost": lost, "reply": None,
               "thinking": sum(i["t"] == "thinking" for i in flat)}
        if bad or fault not in (None, "cut", "hold"):
            return row, None
        n = row["reply"] = len(self.replies) + 1
        if main:
            calls, outputs = (json.loads(json.dumps(step.get(k, [])).replace("__R__", f"r{n}")) for k in ("calls", "outputs"))
            text = step.get("text", "")
            reply = {"text": f"{text} [r{n}]" if text else "", "think": f"sig{time.time_ns()}" if step.get("think") and kind == "anthropic" else None}
        else:
            calls, reply = [], {"text": f"SUMMARY-s{n} of earlier work." + (f" {GOAL} kept." if GOAL in raw else ""), "think": None, "reach": reach}
        cut_tail = step.get("truncate_tail", 0) if main else 0
        reply.update(n=n, kind=kind, main=main, step=self.step if main else None, delivered=fault != "cut", received=False, lost=False, calls=[])
        for i, (name, args) in enumerate(calls):
            whole = json.dumps(args)
            short = cut_tail and i == len(calls) - 1
            reply["calls"].append({"id": f"call_{time.time_ns()}_{i}", "name": name, "args": whole, "sent": whole[:-cut_tail] if short else whole, "truncated": bool(short), "output": outputs[i] if main and i < len(outputs) else None})
        self.replies.append(reply)
        if main and fault in (None, "hold"):
            self.step, self.fault = self.step + 1, 0
        return row, reply


def same_args(call, text):
    """The model must see its own arguments again. A call cut off by the output limit may come back as any part of what was sent."""
    try:
        seen = json.loads(text)
    except ValueError:
        return call["truncated"] and call["sent"].startswith(text)
    if not call["truncated"]:
        return seen == json.loads(call["args"])
    whole = json.loads(call["args"])
    return isinstance(seen, dict) and all(k in whole and str(whole[k]).startswith(str(v)) for k, v in seen.items())


def entries(kind, flat):
    """The conversation in a request: ("user", text), ("assistant", [parts]) or ("result", id, text). Reasoning is judged apart."""
    out, last = [], None
    for i in flat:
        if i["t"] == "thinking" or i["role"] in ("system", "developer") or i["t"] == "text" and not i["text"] and i["role"] == "assistant":
            continue
        if i["t"] == "result":
            out.append(("result", i["id"], i["text"]))
        elif i["t"] == "call" or i["role"] == "assistant":
            # one reply is one message; the Responses format has no message around its items, so there neighbours belong together
            if not (out and out[-1][0] == "assistant" and (kind == "resp" or last == i["at"])):
                out.append(("assistant", []))
            out[-1][1].append(("call", i["id"]) if i["t"] == "call" else ("text", i["text"]))
        else:
            out.append((i["role"], i["text"]))
        last = i["at"]
    return out


def conversation(script, prompts):
    """What the request has to show if nothing was compacted: (entry, number of its reply or None, may be missing)."""
    out, left = [], list(prompts)
    for r in [r for r in script.replies if r["main"] and r["received"]] + [None]:
        while left and (r is None or left[0]["after"] < r["n"]):
            p = left.pop(0)
            out.append((("user", p["text"]), None, p.get("maybe", False)))  # maybe: killed before anything showed that it was saved
        if r:
            out.append((("assistant", ([("text", r["text"])] if r["text"] else []) + [("call", c["id"]) for c in r["calls"]]), r["n"], False))
            out += [(("result", c["id"]), r["n"], False) for c in r["calls"]]
            if script.host["cut_off"] and any(c["truncated"] for c in r["calls"]):
                out.append((("user", script.host["cut_off"]), r["n"], False))
    return out


def compare(kind, flat, script, prompts):
    """Every message, word for word and in order. Only the front may be missing, and only behind a summary that covers it."""
    seen, want = entries(kind, flat), conversation(script, prompts)
    seen = [("assistant", [(t, script.find(v, kind)[1]["id"] if t == "call" and script.find(v, kind)[1] else v) for t, v in e[1]]) if e[0] == "assistant"
            else ("result", (script.find(e[1], kind)[1] or {"id": e[1]})["id"]) if e[0] == "result" else e for e in seen]
    order = {e[1]: i for i, (e, *_) in enumerate(want) if e[0] == "result"}
    for a in range(len(seen)):  # the results of one round may come in any order
        b = a
        while b < len(seen) and seen[b][0] == "result":
            b += 1
        if b - a > 1 and (a == 0 or seen[a - 1][0] != "result"):
            seen[a:b] = sorted(seen[a:b], key=lambda e: order.get(e[1], -1))
    around = script.host["summary"].split("{}")
    summary = next((r for r in script.replies if not r["main"] and seen and seen[0] == ("user", around[0] + r["text"] + around[1])), None)
    trimmed = []
    if summary:
        seen = seen[1:]
        cut = max(len(want) - len(seen), 0)
        trimmed = sorted({n for _, n, _ in want[:cut] if n})
        if cut > summary["reach"]:
            lost = want[summary["reach"]:cut]
            return [f"the summary does not cover what it replaced: replies {sorted({n for _, n, _ in lost if n})}, user messages {[e[1] for e, n, _ in lost if e[0] == 'user' and n is None]}"], trimmed
        want = want[cut:]
    else:
        extra = len(want) - len(seen)
        for i in [i for i, (_, _, maybe) in enumerate(want) if maybe][: max(extra, 0)][::-1]:
            del want[i]
    for i in range(max(len(seen), len(want))):
        a, b = (seen[i] if i < len(seen) else "nothing"), (want[i][0] if i < len(want) else "nothing")
        if a != b:
            return [f"message {i + 1} is {str(a)[:110]}, it should be {str(b)[:110]}"], trimmed
    return [], trimmed


def js(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))  # as JSON.stringify writes it


def front(text, size=2000):
    """The first characters, counted as JavaScript counts them, and how many were left out."""
    units = text.encode("utf-16-le", "surrogatepass")
    return units[: 2 * size].decode("utf-16-le", "surrogatepass"), max(len(units) // 2 - size, 0)


def around(flat, tail):
    """All words of a request to summarize that are not the conversation: its system prompt and what follows the conversation."""
    return hashlib.sha256(js([[i["text"] for i in flat if i["role"] in ("system", "developer")], tail]).encode()).hexdigest()


def written(script, entry, n, rest):
    """The ways one entry of conversation() may stand at the front of rest. n is the number of its reply.
    json (own, core): role: JSON, cut after 2,000 characters. text (pi-durable): [User]: words, and only results are cut.
    Only a tool result may be cut: a user message or a reply that does not fit is then missing from the summary."""
    (what, *more), json_form = entry, script.host["form"] == "json"
    if what == "user":
        return [f"[User]: {more[0]}"] if not json_form else [f"user: {js(more[0])}"] if not front(js(more[0]))[1] else []
    calls = {c["id"]: c for c in script.replies[n - 1]["calls"]}
    if what == "result":
        known = script.shown.get(("result", more[0]))  # what the model was told before; else the output or a known notice
        texts = [known] if known is not None else [calls[more[0]]["output"] or ""] + script.host["unknown"] + script.host["not_run"]
        if json_form:
            return ["toolResult: " + front(js([{"type": "text", "text": t}]))[0] for t in texts]
        return ["[Tool result]: " + a + (f"\n\n[... {left} more characters truncated]" if left else "") for a, left in map(front, texts)]
    args = {i: script.shown.get(("call", i), None if c["truncated"] else c["args"]) for i, c in calls.items()}
    if None in args.values():
        return []  # cut off by the output limit, and no request has shown yet what the harness made of it
    args = {i: json.loads(a) for i, a in args.items()}
    if not json_form:
        said = [f"[Assistant]: {v}" for t, v in more[0] if t == "text"]
        asked = "; ".join(f"{calls[i]['name']}({', '.join(f'{k}={js(v)}' for k, v in a.items())})" for i, a in args.items())
        return ["\n\n".join(said + [f"[Assistant tool calls]: {asked}"] * bool(asked))]
    # This form holds ids and signatures of the wire format, so the line is read and every field of it is checked.
    line, seen = rest.split("\n", 1)[0], []
    try:
        parts = json.loads(line.removeprefix("assistant: "))
        for p in parts:
            if p["type"] == "text":
                good = set(p) <= {"type", "text", "textSignature"} and re.fullmatch(r'(\{"v":1,"id":"msg_\d+"\})?', p.get("textSignature", ""))
                seen += [("text", p["text"])] if p["text"] else []
            elif p["type"] == "toolCall":
                cid, _, item = p["id"].partition("|")
                good = p == {"type": "toolCall", "id": p["id"], "name": calls[cid]["name"], "arguments": args[cid]} and re.fullmatch(r"(fc_[0-9_]+)?", item)
                seen.append(("call", cid))
            else:
                good = p == {"type": "thinking", "thinking": "hmm", "thinkingSignature": script.replies[n - 1]["think"]}
            if not good:
                return []
    except (ValueError, KeyError, TypeError):
        return []
    return [line] if line == "assistant: " + js(parts) and seen == more[0] else []  # as written: no field twice, nothing between


def check_summary(flat, script, prompts=()):
    """A request to summarize has to hold the conversation from its front, word for word and without a gap, or an earlier summary
    and then what follows the reach of that one, and no other words than the harness's own fixed ones.
    Returns (problems, reach: how many entries of conversation() the summary stands for)."""
    asked = [i for i in flat if i["role"] not in ("system", "developer")]
    head, foot, gap = "<conversation>\n", "\n</conversation>\n\n", "\n" if script.host["form"] == "json" else "\n\n"
    if [(i["t"], i["role"]) for i in asked] != [("text", "user")] or not asked[0]["text"].startswith(head):
        return ["request to summarize: it is not one user message that starts with the conversation"], 0
    want, blank = conversation(script, prompts), script.host.get("blank")
    older = [(("user", script.host["summary"].format(r["text"])), r["n"], r["reach"]) for r in script.replies if not r["main"]]
    ended = lambda text: text.startswith(foot) and around(flat, text[len(foot):]) == script.host["ask"]

    def follow(reach):
        rest, count = gap + asked[0]["text"][len(head):], 0
        while not (count and ended(rest)) or reach < len(want) and want[reach][0][0] == "result":  # never between a call and its result
            rest = rest.removeprefix(gap)
            while blank and rest.startswith(blank + gap):
                rest = rest[len(blank + gap):]
            following = [(e, n, reach + 1) for e, n, _ in want[reach:reach + 1]]
            for entry, n, to in following if count else older + following:
                hit = [w for w in written(script, entry, n, rest) if rest.startswith(w) and (rest[len(w):].startswith(gap) or ended(rest[len(w):]))]
                if hit:
                    rest, reach, count = rest[len(hit[0]):], to, count + 1
                    break
            else:
                return [f"request to summarize: message {count + 1} is {rest[:110]!r}, it should be {str(following[0][0] if following else 'nothing')[:110]}"], 0
        return [], reach

    # a prompt may be missing at the very front if its process was killed before anything showed that it was saved
    skips = [i for i in range(len(want) + 1) if all(maybe for *_, maybe in want[:i])]
    tries = [follow(i) for i in skips]
    return next((t for t in tries if not t[0]), tries[0])


def check_history(kind, flat, script, prompts=()):
    """Returns (problems, what each result told the model, numbers of the replies that a summary now stands for)."""
    bad, told, open_calls = [], [], []
    for it in flat:
        t, cid = it["t"], it["id"]
        if t == "call":
            reply, call = script.find(cid, kind)
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", cid or ""):
                bad.append(f"id not accepted by the vendor: {str(cid)[:80]}")
            if it["role"] != "assistant":
                bad.append(f"call {cid} in a {it['role']} message")
            if not call:
                bad.append(f"call {cid} was never issued")
            else:
                if not reply["delivered"] or reply["lost"]:
                    bad.append(f"call {cid} comes from a reply that never arrived")
                if it["name"] != call["name"] or not same_args(call, it["text"]):
                    bad.append(f"call {cid} came back with another name or other arguments")
            open_calls.append(cid)
        elif t == "result":
            if it["role"] not in ("tool", "user"):
                bad.append(f"result {cid} in a {it['role']} message")
            if cid not in open_calls:
                bad.append(f"result without call {cid}")
                continue
            open_calls.remove(cid)
            _, call = script.find(cid, kind)
            if call:
                state, got = read_result(script.host, call, it["text"]), set(RECEIPT.findall(it["text"]))
                if got - set(KEY.findall(call["args"])):
                    bad.append(f"result {cid} carries a receipt of another call: {sorted(got)}")
                if state is None:
                    bad.append(f"result {cid} is neither what the tool said nor a known notice: {it['text'][:80]!r}")
                told.append({"id": call["id"], "state": state, "receipts": sorted(got), "text": it["text"][:160], "sha": hashlib.sha256(it["text"].encode()).hexdigest()[:16]})
        elif t == "thinking":
            if not any(r["think"] == cid and r["kind"] == kind and it["role"] == "assistant" and it["text"] == "hmm" for r in script.replies):
                bad.append("reasoning block this vendor never issued")
        elif it["role"] in ("user", "assistant") and it["text"] and open_calls:
            bad.append(f"call without result {open_calls}")
            open_calls = []
    if open_calls:
        bad.append(f"call without result {open_calls}")

    system = [i["text"] for i in flat if i["role"] in ("system", "developer")]
    if script.system is None:
        script.system = system
    if system != script.system:
        bad.append("the system prompt changed")
    differences, trimmed = compare(kind, flat, script, prompts)
    bad += differences
    if GOAL not in "\n".join(i["text"] for i in flat if i["t"] == "text" and i["role"] == "user"):
        bad.append("the goal is gone")
    received = [r for r in script.replies if r["main"] and r["received"]]
    last = received[-1] if received else None
    if last and last["think"] and last["calls"] and last["n"] not in trimmed and last["kind"] == kind and flat[-1]["t"] == "result" and last["think"] not in [i["id"] for i in flat if i["t"] == "thinking"]:
        bad.append("reasoning dropped inside a tool loop")
    return bad, told, trimmed


def reconcile(replies, requests, ledger):
    """One effect key belongs to one issued call, so ledger, call and told result must agree one to one."""
    bad, count, rounds = [], {}, {}
    for key in ledger:
        count[key] = count.get(key, 0) + 1
    calls = [(r, c, KEY.findall(c["args"])) for r in replies for c in r["calls"]]
    issued = {k for _, _, keys in calls for k in keys}
    bad += [f"effect that no call asked for: {k}" for k in sorted(set(count) - issued)]
    bad += [f"effect ran {v} times: {k}" for k, v in count.items() if v > 1]
    told = {}
    for q in requests:
        for t in q["told"]:
            told.setdefault(t["id"], []).append((t["state"], tuple(t["receipts"]), t["sha"]))
    tally = {"done": 0, "unknown": 0, "not_run": 0}
    for r, c, keys in calls:
        ran = [k for k in keys if k in count]
        if not r["delivered"] or r["lost"]:
            if ran:
                bad.append(f"ran a call from a reply that was never saved: {ran}")
            continue
        views = set(told.get(c["id"], ()))
        if len(views) != 1:
            bad.append(f"call {keys}: " + ("the model was told different things" if views else "the model never got a result"))
            continue
        state, receipts, _ = views.pop()
        if state not in tally:
            bad.append(f"call {keys}: no usable result")
            continue
        tally[state] += 1
        if state != "done":
            rounds.setdefault(r["n"], []).append(state)
        if c["truncated"] and (ran or state != "not_run"):
            bad.append(f"call {keys} was cut off by the output limit but not reported as not run")
        if state == "done" and (sorted(ran) != sorted(keys) or sorted(receipts) != sorted(keys)):
            bad.append(f"call {keys}: reported as done, the ledger has {ran}")
        if state == "not_run" and ran:
            bad.append(f"call {keys}: reported as not run, the ledger has {ran}")
        if set(receipts) - set(ran):
            bad.append(f"call {keys}: receipt without an effect")
    return bad, tally, rounds


def expected(case, plan):
    """Planned effect name -> allowed number of rows."""
    names = {k.split(".")[0]: (1,) for s in plan for _, a in s.get("calls", []) for k in re.findall(r"key=([A-Za-z0-9_]+\.__R__)", json.dumps(a))}
    for k in names:
        if k in ("CUTOFF", "LATE1", "LATE2"):
            names[k] = (0,)
        elif case == "fuzz" or case == "parcrash" and k == "C":
            names[k] = (0, 1)  # a call that was killed; reconcile() then demands that the model was told so
    return names


def verdict(f):
    """f holds case, plan, runs, ledger, replies, requests, settle and what the case adds. Returns (problems, facts worth printing)."""
    case, plan = re.sub(r"\d+$", "", f["case"]), f["plan"]
    bad = [] if case in CASES else [f"unknown case {case}"]
    need = lambda ok, text: ok or bad.append(text)
    main = [q for q in f["requests"] if q["main"]]
    asked = [r for r in f["replies"] if r["main"]]
    served = [r["step"] for r in asked if r["delivered"] and not r["lost"]]
    lost = [r["n"] for r in asked if r["lost"]]
    need(main, "the model was never asked")
    bad += [f"request {i + 1}: {b}" for i, q in enumerate(f["requests"]) for b in q["bad"]][:5]
    told_bad, tally, rounds = reconcile(f["replies"], f["requests"], f["ledger"])
    bad += told_bad
    need(served == list(range(len(plan))), f"steps served {served}, planned {len(plan)}")
    faults = [q["fault"] for q in main if q["fault"] not in (None, "limit")]
    need(faults == [x for s in plan for x in s.get("faults", [])], f"faults that really happened: {faults}")
    count = {}
    for k in f["ledger"]:
        count[k.split(".")[0]] = count.get(k.split(".")[0], 0) + 1
    want = expected(case, plan)
    need(set(count) <= set(want) and all(count.get(k, 0) in v for k, v in want.items()), f"effects {count}, expected {want}")

    # Exit codes and answers. "answer" is the newest text the model had sent when that run ended.
    for i, r in enumerate(f["runs"]):
        if r["role"] == "killed":
            need(r["code"] == -9, f"run {i + 1} should have been killed, exit code {r['code']}")
        elif r["role"] == "refused":
            need(r["code"] == 3 and "LOCKED" in r["out"], f"the second process was not refused: exit code {r['code']}, {r['out'][-80:]!r}")
        else:
            need(r["code"] == 0, f"run {i + 1} ended with exit code {r['code']}")
            if r["role"] == "resume":
                need(r["out"] in (r["answer"], "idle"), f"run {i + 1} ended with {r['out'][-80:]!r}, not {r['answer']!r}")
            elif r["role"] == "normal":
                need(r["answer"] and r["out"] == r["answer"], f"run {i + 1} ended with {r['out'][-80:]!r}, not {r['answer']!r}")

    # Was the end really saved? An extra resume must ask nothing and do nothing, and a further question must still show it all.
    s = f["settle"]
    need(s["resume"]["code"] == 0 and s["resume"]["asked"] == 0 and s["resume"]["effects"] == 0, f"a resume after the end was not idle: {s['resume']}")
    need(s["more"]["code"] == 0 and s["more"]["asked"] == 1 and s["more"]["effects"] == 0 and s["more"]["out"] == s["more"]["answer"], f"a further question did not work: {s['more']}")
    need(case == "fuzz" or lost == ([1] if case == "lostreply" else []), f"replies lost although nothing was killed at that point, or not lost although it was: {lost}")

    trimmed = sorted({n for q in main for n in q["trimmed"]})
    state = lambda name: [t["state"] for r in f["replies"] if r["delivered"] and not r["lost"] for c in r["calls"] if any(k.split(".")[0] == name for k in KEY.findall(c["args"]))
                          for q in f["requests"] for t in q["told"] if t["id"] == c["id"]][:1]
    need(case in ("fuzz", "parcrash", "cancel") or not tally["unknown"], f"{tally['unknown']} calls of unknown outcome although nothing was interrupted")
    if case == "parallel":
        need(f["round_seconds"] < 2.5, f"three calls of one second took {f['round_seconds']} s")
    if case == "parcrash":
        need(f["held"] and f["alive"], "the crash did not hit a running harness")
        need([k.split(".")[0] for k in f["at_kill"]].count("A") == 1 and [k.split(".")[0] for k in f["at_kill"]].count("B") == 1, f"ledger at the crash: {f['at_kill']}")
        need(state("A") == ["done"], f"A had finished, the model was told {state('A')}")
        need(state("B") == ["unknown"], f"B ran without returning, the model was told {state('B')}")
    if case == "lostreply":
        need(f["issued"] and f["alive"] and not f["at_kill"], "the crash did not fall between the model's reply and its arrival")
    if case == "cancel":
        need(f["running"], "the tools were not running when the stop came")
        need(f["stop_seconds"] < 3, f"stopping took {f['stop_seconds']} s")
        need(state("START1") == ["unknown"] and state("START2") == ["unknown"], f"the model was told {state('START1') + state('START2')}")
    if case in ("long", "overflow"):
        need(trimmed, "nothing was ever compacted, so this case tested nothing")
    if case == "double":
        need(f["alive"], "the first process was not running any more")
        need(f["second_asked"] == 0, "the refused process still asked the model")
        need([r["role"] for r in f["runs"]] == ["refused", "normal"], "one refused and one normal run expected")
    if case == "switch":
        need([r["kind"] for r in asked][:-1] == ["anthropic", "anthropic", "chat", "chat", "resp", "resp", "anthropic", "anthropic"], "the vendors were not switched as planned")
        need(sum(bool(r["think"]) for r in asked) == 3, "the model never sent its reasoning blocks")
    if case == "fuzz":
        kills = f["kills"]
        need(kills and len(kills) == sum(r["role"] == "killed" for r in f["runs"]), "no kill, or a kill that was not recorded")
        need(f["runs"][-1]["role"] in ("normal", "resume"), "never finished")
        hit = {k["reply"] for k in kills}
        need(set(lost) | set(rounds) <= hit, f"rounds {sorted((set(lost) | set(rounds)) - hit)} lost work although no kill hit them")
        prev, seen = 0, 0
        for k in kills + [{"reply": len(f["replies"]), "ledger": len(f["ledger"])}]:  # receipts of one segment belong to replies of that segment
            seg = [int(TAG.search(x).group(1)) for x in f["ledger"][seen:k["ledger"]]]
            need(all(prev <= n <= k["reply"] for n in seg), f"segment after reply {prev}: effects of replies {sorted(set(seg))}")
            prev, seen = k["reply"], k["ledger"]
    return bad, {"calls": tally, "lost_replies": len(lost), "compacted_replies": len(trimmed), "summaries": sum(not r["main"] for r in f["replies"])}


CASES = ("lostreply", "retry", "cut", "truncate", "parallel", "parcrash", "cancel", "long", "overflow", "switch", "double", "fuzz")


def scan(paths, secret):
    """Count a secret in files. A file that is missing, unreadable or empty is an error, never a clean result."""
    hits, errors = 0, [] if paths else ["nothing to scan"]
    for p in paths:
        try:
            with open(p, "rb") as f:
                data = f.read()
            hits += data.count(secret.encode())
            if not data:
                errors.append(f"empty: {p}")
        except OSError as e:
            errors.append(f"cannot read {p}: {e.strerror}")
    return hits, errors


def verdict_key(f):
    """Key test. f: code, out, answer, upstream_keys, secret, leaks, errors, probe, control."""
    bad = list(f["errors"])
    need = lambda ok, text: ok or bad.append(text)
    need(f["code"] == 0, f"exit code {f['code']}" + (" (time ran out)" if f["code"] in (124, 137) else ""))
    need(f["answer"] and f["out"] == f["answer"], f"ended with {f['out'][-80:]!r}, not {f['answer']!r}")
    need(len(f["upstream_keys"]) >= 2 and all(f["secret"] in k for k in f["upstream_keys"]), "the vendor did not get the real key every time")
    need(f["probe"] == ["mock:000 other-path:403"], f"probe from inside: {f['probe']}")
    need(bool(f["leaks"]) == f["control"], "the planted key was not found, so the scan is blind" if f["control"] else f"the key is inside {f['leaks']} times")
    return bad


if __name__ == "__main__":
    failed = total = 0
    for line in open(sys.argv[1]):
        f = json.loads(line)
        problems, _ = verdict(f)
        total, failed = total + 1, failed + bool(problems)
        print(f["harness"], f["case"], f.get("vendor", ""), "FAIL" if problems else "pass", *problems[:3])
    print(f"{total - failed} of {total} pass")
    sys.exit(1 if failed or not total else 0)
