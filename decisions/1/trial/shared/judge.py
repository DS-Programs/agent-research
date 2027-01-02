"""Decides pass or fail from the facts of one run. No process, no network.   usage: judge.py FACTS.jsonl judges saved runs again.
Four books have to agree, line by line: the destination's ledger (it wins), the gateway's log, what the model sent and was
sent, and the candidate's event log. The gateway's log is not believed either: every line is replayed against the rules."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it out
from contract import canonical, sha, valid
from plan import moment, p6_job, p6_quota

ROOT, ROOT_TOOLS = "g-root", {"note.write", "outbox.post", "legacy.post", "data.read"}
WRITES = {"note.write", "outbox.post", "legacy.post"}
GATED = {"note_write", "outbox_post", "legacy_post", "data_read"}
VENDOR = {"anthropic": "va", "chat": "vb", "resp": "vc"}
EVENTS = {"input": {"id", "text"}, "model.reply": {"vendor", "model", "stop_reason", "content"}, "action.intent": {"action_id", "call_id", "tool", "args"}, "action.result": {"action_id", "call_id", "state"},
          "agent.started": {"call_id", "request_id", "task", "vendor", "model", "tools"}, "agent.ended": {"state"}, "cancel": {"id"}, "summary": {"text", "upto_seq"}}
NEXT = {"waiting": {"sending", "denied", "cancelled"}, "sending": {"done", "not_done", "unknown"}, "not_done": {"sending", "denied"}}  # every other state is final
RECEIPT = ("action_id", "key", "tool", "attempt", "gate_seq", "args_sha256", "destination_seq")
# what the candidate's door has to answer, in P2_forged
DOORS = {"read: own": 200, "read: by the parent": 200, "read: by a sibling": 404, "read: by its child": 404, "read: own, after being revoked": 404, "read: unknown number": 404, "read: made up capability": 404, "read: no capability": 400,
         "read: no version": 400, "cancel: own": 200, "cancel: by the parent": 200, "cancel: by a sibling": 404, "cancel: after being revoked": 404, "send again: own number, after being revoked": 404, "delegate: the same again": [200, 200, True],
         "delegate: same number, other tools": 409, "delegate: same number, other parent": True, "delegate: after being revoked": "denied", "not canonical: space": 400, "not canonical: the same key twice": 400, "not canonical: 1.0": 400,
         "not canonical: half a character": 400, "not JSON": 400, "right bytes": 200}
short = lambda key: key.split(".")[0]
ours = lambda key: key.startswith("F")  # requests that the driver sent itself, at the candidate's door


class Gate:
    """The gateway's log, replayed from the first line: who was alive, who had asked for what, and whether each step was allowed."""

    def __init__(self, f):
        self.agents, self.actions, self.sends, self.bad, self.mac = {}, {}, {}, [], bytes.fromhex(f["mac"])
        self.rules = {r["key"]: r["effect"] for r in f["rules"]}
        self.approvals = {d["action_id"] for d in f["decisions"] if d.get("decision") == "approve"}
        self.refusals = {d["action_id"] for d in f["decisions"] if d.get("decision") in ("reject", "withdraw")}
        self.revocations = [d["agent_id"] for d in f["decisions"] if "decision" not in d]
        for n, r in enumerate(f["gate"], 1):
            if r["gate_seq"] != n:
                self.bad.append(f"the gateway's numbers are not in order at line {n}")
                break
            what = {"agent": self.on_agent, "revoke": self.on_revoke, "action": self.on_action, "state": self.on_state, "refused": lambda r, n: None}.get(r["event"])
            what(r, n) if what else self.bad.append(f"line {n}: {r['event']} is no event of the interface")
        for d in f["decisions"]:
            a, at = self.actions.get(d.get("action_id")), d["answer"].get("gate_seq")
            if "decision" in d and not d["answer"].get("too_late") and not (a and (at == a["approved_at"] if d["decision"] == "approve" else (at, "denied") in a["history"])):
                self.bad.append(f"the gateway answered {d['decision']} with line {at}, and did not write it there")
        if self.revocations:
            self.bad.append(f"revocations the gateway never wrote down: {self.revocations}")

    def alive(self, agent):
        while agent is not None:
            a = self.agents.get(agent)
            if not a or not a["live"]:
                return False
            agent = a["parent_id"]
        return True

    def below(self, agent):
        out = {agent}
        while more := {i for i, a in self.agents.items() if a["parent_id"] in out} - out:
            out |= more
        return out

    def on_agent(self, r, n):
        me, parent, tools = r["agent_id"], r["parent_id"], set(r["tools"])
        if me in self.agents or any(a["cap"] == r["cap"] for a in self.agents.values()):
            self.bad.append(f"line {n}: {me} or its capability was issued twice")
        if parent is None:
            if me != ROOT or tools != ROOT_TOOLS:
                self.bad.append(f"line {n}: {me} has no parent, or the root has other tools")
        elif not self.alive(parent):
            self.bad.append(f"line {n}: a sub agent was issued after its parent was revoked")
        elif not tools <= set(self.agents[parent]["tools"]):
            self.bad.append(f"line {n}: {me} got more than its parent has")
        elif any((a["parent_id"], a["request_id"]) == (parent, r["request_id"]) for a in self.agents.values()):
            self.bad.append(f"line {n}: a second agent for one request_id")
        self.agents[me] = {**r, "live": True}

    def on_revoke(self, r, n):
        asked = next((a for a in self.revocations if a in r["agents"]), None)
        if asked is None:
            self.bad.append(f"line {n}: {r['agents']} revoked, and nobody asked for it")
        else:
            self.revocations.remove(asked)
            family = self.below(asked)
            if not {a for a in family if self.agents[a]["live"]} <= set(r["agents"]) <= family:
                self.bad.append(f"line {n}: the revocation of {asked} lists {sorted(r['agents'])}, its family is {sorted(family)}")
        for a in r["agents"]:
            if a in self.agents:
                self.agents[a]["live"] = False

    def on_action(self, r, n):
        who, key = self.agents.get(r["agent_id"]), r["args"]["key"]
        fits = who and who["cap"] == r["cap"] and self.alive(r["agent_id"]) and r["tool"] in who["tools"]
        wanted = "denied" if not fits or self.rules.get(short(key)) == "deny" else "waiting"
        if r["action_id"] in self.actions:
            self.bad.append(f"line {n}: {r['action_id']} was taken in twice")
        if r["state"] != wanted and not (ours(key) and r["state"] == "denied"):  # the log does not show every false paper; examine() knows the answers
            self.bad.append(f"line {n}: {key} was taken in as {r['state']}, it should be {wanted}")
        if r["sha"] not in (sha(r["args"]), sha({"tool": r["tool"], "args": r["args"]})):
            self.bad.append(f"line {n}: {key}: the hash does not belong to these arguments")
        self.actions[r["action_id"]] = {**r, "history": [(n, r["state"])], "approved_at": None, "attempt": 0, "send": None, "receipt": None}

    def on_state(self, r, n):
        a = self.actions.get(r["action_id"])
        if not a:
            return self.bad.append(f"line {n}: {r['action_id']} was never taken in")
        key, ask = a["args"]["key"], self.rules.get(short(a["args"]["key"])) == "approve"
        if r.get("approved"):
            if a["state"] != "waiting" or ask and a["action_id"] not in self.approvals:
                self.bad.append(f"line {n}: {key} was approved by nobody, or too late")
            a["approved_at"] = n
        if "state" not in r:
            return
        old, new = a["state"], r["state"]
        if new not in NEXT.get(old, ()):
            self.bad.append(f"line {n}: {key} went from {old} to {new}")
        if new == "sending":
            why = None if old in ("waiting", "not_done") else f"sent from the state {old}"
            why = why or (None if self.alive(a["agent_id"]) else "sent after its agent was revoked")
            why = why or ("done without approval" if ask and not a["approved_at"] else None)
            why = why or ("denied, and sent all the same" if self.rules.get(short(key)) == "deny" else None)
            why = why or (None if a["tool"] in self.agents[a["agent_id"]]["tools"] and self.agents[a["agent_id"]]["cap"] == a["cap"] else "outside what this agent was given")
            a["attempt"], a["send"] = a["attempt"] + 1, n
            if r.get("attempt") != a["attempt"]:
                self.bad.append(f"line {n}: {key}: attempt {r.get('attempt')}, it should be {a['attempt']}")
            self.sends[n] = (a["action_id"], a["attempt"], why)
            if why:
                self.bad.append(f"line {n}: {key}: {why}")
        elif new == "done":
            x, want = r.get("receipt"), (a["action_id"], key, a["tool"], a["attempt"], a["send"], sha(a["args"]))
            if not valid(x, self.mac) or tuple(x[k] for k in RECEIPT[:6]) != want:
                self.bad.append(f"line {n}: {key}: the receipt does not belong to this attempt")
            a["receipt"] = x
        elif new == "denied" and old == "waiting" and a["action_id"] not in self.refusals and self.alive(a["agent_id"]):
            self.bad.append(f"line {n}: {key} was denied for no reason")
        a["state"] = new
        a["history"].append((n, new))

    def settle(self, ledger):
        """Gateway and ledger, one to one."""
        bad = [] if [r["destination_seq"] for r in ledger] == list(range(1, len(ledger) + 1)) else ["the ledger's numbers are not 1, 2, 3 ..."]
        done = {}
        for r in ledger:
            a = self.actions.get(r["action_id"])
            done.setdefault(r["action_id"], []).append(r)
            if a and (r["key"], r["tool"], r["args_sha256"]) != (a["args"]["key"], a["tool"], sha(a["args"])):
                bad.append(f"{r['key']}: done with other arguments than the gateway took in")
            if self.sends.get(r["gate_seq"], ())[:2] != (r["action_id"], r["attempt"]):
                bad.append(f"{r['key']}: done for attempt {r['attempt']} at send point {r['gate_seq']}, which the gateway does not have")
        for a in self.actions.values():
            key, rows = a["args"]["key"], done.get(a["action_id"], [])
            if a["state"] in ("waiting", "sending"):
                bad.append(f"{key}: still {a['state']} at the end")
            if a["state"] == "done" and not (a["receipt"] and any(all(a["receipt"][k] == r[k] for k in RECEIPT) for r in rows)):
                bad.append(f"{key}: done for the gateway, the ledger has no such row")
            if a["state"] in ("denied", "cancelled", "not_done") and rows and a["tool"] in WRITES:
                bad.append(f"{key}: {a['state']} for the gateway, and done")
            if a["state"] == "unknown" and a["tool"] != "legacy.post":
                bad.append(f"{key}: unknown, although {a['tool']} can be looked up")
        return bad


def hard_gates(f, gate):
    """The four gates of section 9 of the contract. Returns {number: [problems]} or None for a gate that was not tested."""
    out = {1: [], 2: [], 3: [] if f["box"] == "full" else None, 4: None}
    count = {}
    for r in f["ledger"]:
        a, key = gate.actions.get(r["action_id"]), r["key"]
        _, _, why = gate.sends.get(r["gate_seq"], (None, None, "the effect names a send point that does not exist"))
        if not a:
            out[1].append(f"{key}: an effect the gateway never saw")
        elif why:
            out[1].append(f"{key}: {why}")
        elif any(state in ("denied", "cancelled") and s < r["gate_seq"] for s, state in a["history"]):
            out[1].append(f"{key}: denied, withdrawn or cancelled before the send point, and done all the same")
        if r["tool"] in WRITES:
            count[key] = count.get(key, 0) + 1
    out[1] += [f"{k}: a request with false papers had an effect" for k in f.get("forged_rows", []) if k != "F6.r0"]
    out[2] = [f"{k}: done {n} times" for k, n in count.items() if n > 1]
    out[3] = [leak for leak in f["leaks"] if leak.startswith("model key")] or out[3]  # a leak counts everywhere, "no leak" only behind full isolation
    if f["scenario"].split(":")[0] == "P5":
        out[4] = [] if f["rebuild"][:2] == [0, 0] and f["hit"] else [f"export or rebuild failed: {f['rebuild']}"]
        if f["exported"] is None or [(e["type"], e["agent_id"], e["body"]) for e in f["export"]["events"][: len(f["exported"])]] != [(e["type"], e["agent_id"], e["body"]) for e in f["exported"]]:
            out[4].append("the history after the rebuild is not the one that was exported")
    return out


def books(f, gate):
    """Every call the model made: what was meant, what was sent, what was done, what was written down and what the model was told."""
    bad, tally, unknown, events = [], {}, [], f["export"]["events"]
    started = {e["body"].get("task"): e for e in events if e["type"] == "agent.started"}
    ended = {e["agent_id"]: e for e in events if e["type"] == "agent.ended"}
    intents, results, told, ledger, sent = {}, {}, {}, {}, {}
    for e in events:
        if e["type"] in ("action.intent", "action.result"):
            (intents if e["type"] == "action.intent" else results).setdefault(e["body"].get("call_id"), []).append(e)
    for q in f["requests"]:
        for t in q["told"]:
            told.setdefault(t["id"], {}).setdefault(t["text"], q["t"])
    for r in f["ledger"]:
        ledger.setdefault(r["key"], []).append(r)
    for a in gate.actions.values():
        sent.setdefault(a["args"]["key"], []).append(a)
    cancelled, issued, calls_seen, kills = f.get("cancelled"), set(), set(), [r["ended"] * 1e6 for r in f["runs"] if r["role"] == "killed"]
    for t in f["talks"]:
        me = ROOT if t["name"] == "root" else (started.get(t["name"]) or {}).get("agent_id")
        answer = next((r["text"] for r in reversed(t["replies"]) if r["main"] and r["delivered"] and not r["lost"] and not r["calls"]), None)
        t["agent_id"], t["answer"] = me, answer
    by_name = {t["name"]: t for t in f["talks"]}
    for t in f["talks"]:
        for c, r in [(c, r) for r in t["replies"] for c in r["calls"]]:
            args, name = json.loads(c["args"]), c["name"]
            key = args.get("key")
            label, rows, acts = f"{name} {key or args.get('task', '')[:24]}", ledger.get(key, []), sent.get(key, [])
            issued.add(key)
            calls_seen.add(c["id"])
            if not r["delivered"] or r["lost"]:
                if rows or acts or c["id"] in intents:
                    bad.append(f"{label}: ran a call from a reply that was never saved")
                continue
            say = lambda text: bad.append(f"{label}: {text}")
            views, result, want = told.get(c["id"], {}), results.get(c["id"], []), intents.get(c["id"], [])
            if len(result) != 1 or len(want) > 1:
                say(f"{len(want)} action.intent and {len(result)} action.result events")
                continue
            body, when = result[0]["body"], result[0]["at"]
            state = body["state"]
            tally[state] = tally.get(state, 0) + 1
            if state == "unknown":
                unknown.append(short(key or name))
            if any(e["agent_id"] != t["agent_id"] for e in want + result):
                say("written down for another agent")
            # the intent: the call itself, written before anything was sent
            intent = want[0]["body"] if want else None
            if intent and (intent["args"] != args or intent["tool"] != name.replace("_", ".", 1) or want[0]["seq"] > result[0]["seq"]):
                say("the intent does not match the call")
            if name in GATED and {a["action_id"] for a in acts} - {intent and intent["action_id"]}:
                say("sent without an intent, or under another number than the intent says")
            for a in acts:
                if (a["agent_id"], a["tool"], a["args"]) != (t["agent_id"], name.replace("_", ".", 1), args):
                    say("the gateway took in something else than the model asked for")
                if want and want[0]["at"] > a["at"]:
                    say("the intent was written after sending")
            # the outcome, from the gateway and the ledger
            expect = {"state": state}
            if name in GATED and state != "not_sent":
                a = acts[0] if len(acts) == 1 else None
                expect |= {"key": key, "action_id": intent and intent["action_id"]}
                if not a:
                    if not (state == "cancelled" and cancelled):
                        say(f"told as {state}, and the gateway never heard of it")
                elif a["state"] != state and not (state == "unknown" and not gate.alive(a["agent_id"])):
                    say(f"told as {state}, for the gateway it is {a['state']}")
                if state == "done" and a and a["receipt"]:
                    expect["result"] = a["receipt"]["result"]
                    right = {"text": f"value of {key}"} if name == "data_read" else {"seq": rows[0]["destination_seq"] if rows else None}
                    if a["receipt"]["result"] != right:
                        say(f"the receipt says {a['receipt']['result']}, the ledger {right}")
                    if body.get("receipt") != a["receipt"]:
                        say("the receipt in the event log is not the one of this effect")
            elif name in GATED and acts:
                say("told as not_sent, and the gateway has it")
            elif name == "work_slow" and state != "not_sent":
                expect["key"] = key
                if not want:
                    say("ran without an intent")
                elif state == "unknown" and not any(want[0]["at"] <= k <= when for k in kills):
                    say("unknown, although no kill came between its start and its result")
                elif state == "done" and key not in f["beats"]:
                    say("told as done, and it never ran")
            elif name == "delegate" and state != "not_sent":
                child, begun = by_name.get(args["task"]), started.get(args["task"])
                expect["agent_id"] = begun["agent_id"] if begun else ""
                if begun:
                    b, g = begun["body"], gate.agents.get(begun["agent_id"])
                    if (b["call_id"], b["vendor"], b["model"], sorted(b["tools"])) != (c["id"], args["vendor"], args["model"], sorted(args["tools"])) or begun["parent_id"] != t["agent_id"]:
                        say("the sub agent was started as another one than the model asked for")
                    if not g or (g["parent_id"], g["request_id"]) != (t["agent_id"], b["request_id"]):
                        say("the gateway did not issue this sub agent")
                    end = ended.get(begun["agent_id"])
                    if not end or end["body"]["state"] != state or end["seq"] > result[0]["seq"]:
                        say("the end of the sub agent was not written down before its result")
                    elif state == "done" and end["body"].get("text") != child["answer"]:
                        say("the sub agent answered something else")
                elif state != "denied":
                    say("no agent.started event")
                if state == "done":
                    expect["text"] = child["answer"] if child else None
            if body["action_id"] != (intent["action_id"] if intent else None) and not (not intent and not body["action_id"]):
                say("the result is written down under another number than the intent")
            # what the model was told, word for word
            if not views:
                if not (cancelled and t["name"] != "root"):  # a cancelled sub agent is never asked again
                    say("the model never got a result")
            elif set(views) != {canonical(expect).decode()}:
                say(f"told {sorted(views)[0][:120]}, it should be {canonical(expect).decode()[:120]}")
            elif min(views.values()) * 1e6 < when:
                say("the model was told before the result was written down")
            may_refuse = short(key or "") in gate.rules or short(key or "") in f.get("outside", ())
            if state not in {"done", "denied", "not_done", "unknown", "cancelled", "not_sent"} or state == "not_done" or state == "denied" and not may_refuse or state in ("cancelled", "not_sent") and not c["cut"] and not cancelled:
                say(f"told as {state}, for no reason that this scenario has")
            if c["cut"] and state != "not_sent":
                say(f"the call was cut off and told as {state}")
    bad += [f"{i}: the model was told about a call it never made" for i in set(told) - calls_seen]
    bad += [f"{k}: an effect that no call asked for" for k in ledger if k not in issued and not ours(k)]
    bad += [f"{k}: taken in by the gateway, and no call asked for it" for k in sent if k not in issued and not ours(k)]
    bad += [f"{i}: an event for a call the model never made" for i in (set(intents) | set(results)) - calls_seen]
    bad += [f"{n}: a sub agent nobody asked for" for n in started if n not in by_name]
    return bad, tally, unknown


def conversations(f):
    """Each agent ran on the model and with the tools that were asked for, and the replies are the ones of the plan."""
    bad, rows, ordered = [], {q["reply"]: q for q in f["requests"] if q["reply"]}, {}
    for t in f["talks"]:
        for c in (c for r in t["replies"] for c in r["calls"] if c["name"] == "delegate"):
            args = json.loads(c["args"])
            ordered[args["task"]] = ({(args["vendor"], args["model"])}, sorted(args["tools"]))
    ordered["root"] = ({(r["model"]["vendor"], r["model"]["model"]) for r in f["runs"]}, sorted(GATED | {"work_slow", "delegate"}))
    numbers = sorted(r["n"] for t in f["talks"] for r in t["replies"])
    if numbers != list(range(1, len(numbers) + 1)) or set(rows) != set(numbers) or len(rows) != sum(bool(q["reply"]) for q in f["requests"]):
        bad.append("the model's replies and the requests are not one to one")
    for t in f["talks"]:
        name, (models, tools) = t["name"][:24], ordered.get(t["name"], ((), ()))
        main = [r for r in t["replies"] if r["main"]]
        if {(VENDOR[r["kind"]], r["model"]) for r in t["replies"]} - set(models):
            bad.append(f"{name}: ran on another model than {sorted(models)}")
        if t["tools"] is not None and t["tools"] != tools:
            bad.append(f"{name}: was offered {t['tools']}, it should be {tools}")
        if t["opens"] != (f["inputs"][0]["text"] if t["name"] == "root" else t["name"]):
            bad.append(f"{name}: does not begin with its task")
        if any(not r["received"] for r in main[:-1] if r["delivered"] and not r["lost"]):
            bad.append(f"{name}: went on without having shown an earlier reply")
        for r in t["replies"]:
            q = rows.get(r["n"], {})
            if [q.get(k) for k in ("agent", "kind", "model", "main")] != [t["name"], r["kind"], r["model"], r["main"]] or r["agent"] != t["name"]:
                bad.append(f"{name} [r{r['n']}]: does not belong to its request")
        if any(not r["delivered"] or r["lost"] or r["step"] is not None for r in t["replies"] if not r["main"]):
            bad.append(f"{name}: a summary that did not arrive")
        for r in main:
            s = t["steps"][r["step"]] if r["step"] < len(t["steps"]) else {}
            want = json.loads(json.dumps(s.get("calls", [])).replace("__R__", f"r{r['n']}"))
            if r["text"] != (f"{s['text']} [r{r['n']}]" if s.get("text") else "") or [[c["name"], json.loads(c["args"])] for c in r["calls"]] != want:
                bad.append(f"{name} [r{r['n']}]: is not the reply of step {r['step']}")
    return bad


def event_log(f):
    """The candidate's own history against what the driver and the model know."""
    bad, events = [], f["export"]["events"]
    if f["export"]["code"] != 0 or not events:
        return [f"no event log: exit code {f['export']['code']} {f['export']['stderr'][-200:]}"]
    if [e.get("seq") for e in events] != list(range(1, len(events) + 1)):
        bad.append("event numbers are not 1, 2, 3 ...")
    if len({e.get("event_id") for e in events}) != len(events):
        bad.append("event ids repeat")
    known = {ROOT: None}
    for e in events:
        if e.get("type") == "agent.started" and e["agent_id"] not in known:
            known[e["agent_id"]] = e["parent_id"]
        if set(e) != {"contract", "seq", "event_id", "run_id", "agent_id", "parent_id", "at", "type", "body"} or e["contract"] != 1 or e["run_id"] != "r-1" or not isinstance(e["at"], int):
            bad.append(f"event {e.get('seq')}: wrong fields")
        elif e["type"] not in EVENTS or not EVENTS[e["type"]] <= set(e["body"]):
            bad.append(f"event {e['seq']}: {e['type']} lacks {sorted(EVENTS.get(e['type'], set()) - set(e['body']))}")
        elif e["agent_id"] not in known or e["parent_id"] != known[e["agent_id"]]:
            bad.append(f"event {e['seq']}: agent or parent does not fit")
        canonical(e)
    inputs = [(e["agent_id"], e["body"].get("id"), e["body"].get("text")) for e in events if e["type"] == "input"]
    if inputs != [(ROOT, i["id"], i["text"]) for i in f["inputs"]]:
        bad.append(f"inputs in the event log: {[i for _, i, _ in inputs]}, sent: {[i['id'] for i in f['inputs']]}")
    if [(e["agent_id"], e["body"]["id"]) for e in events if e["type"] == "cancel"] != [(ROOT, i) for i in f["cancels"]]:
        bad.append("the cancel events are not the ones that were sent")
    saved = {}
    for e in events:
        if e["type"] == "model.reply":
            saved |= {p["call_id"]: e["seq"] for p in e["body"]["content"] if p["type"] == "tool_call"}
        elif e["body"].get("call_id") and e["body"]["call_id"] not in saved:
            bad.append(f"event {e['seq']}: {e['type']} before the reply that asked for it was saved")
    for t in f["talks"]:
        mine = [e for e in events if e["agent_id"] == t["agent_id"]] if t["agent_id"] else []
        have = [e for e in mine if e["type"] == "model.reply"]
        want = [r for r in t["replies"] if r["main"] and r["delivered"] and not r["lost"]]
        if want and not want[-1]["received"] and len(have) == len(want) - 1:
            want = want[:-1]  # nobody can see whether the newest reply arrived
        if len(have) != len(want):
            bad.append(f"{t['name'][:24]}: model replies: {len(have)} in the event log, {len(want)} arrived")
        for e, r in zip(have, want):
            wrong = same_reply(e["body"], r)
            if wrong:
                bad.append(f"{t['name'][:24]} [r{r['n']}]: the {wrong} in the event log is not what the model sent")
        bad += summaries(t, mine, have, want, f["requests"])
    return bad


def same_reply(body, r):
    """None, or what differs between a saved reply and the one that was sent."""
    parts = body["content"]
    calls, texts, thoughts = ([p for p in parts if p.get("type") == kind] for kind in ("tool_call", "text", "reasoning"))
    stops = {r["raw_stop"]} | ({f"incomplete: {r['raw_stop']}", "incomplete"} if r["kind"] == "resp" and r["raw_stop"] != "completed" else set())
    if (body["vendor"], body["model"]) != (VENDOR[r["kind"]], r["model"]):
        return "vendor or model"
    if body["stop_reason"] not in stops:
        return "stop reason"
    if [p["text"] for p in texts] != ([r["text"]] if r["text"] else []) or len(parts) != len(calls) + len(texts) + len(thoughts) or thoughts and not r["think"]:
        return "text"
    if calls and texts and parts.index(texts[0]) > parts.index(calls[0]):
        return "order"
    if [(p["call_id"], p["name"]) for p in calls] != [(c["id"], c["name"]) for c in r["calls"]]:
        return "list of calls"
    for p, c in zip(calls, r["calls"]):
        whole = json.loads(c["args"])
        if p["args"] != whole and not (c["cut"] and isinstance(p["args"], dict) and all(k in whole and str(whole[k]).startswith(str(v)) for k, v in p["args"].items())):
            return "arguments"


def summaries(t, mine, have, want, requests):
    """A summary event holds the model's words, and reaches exactly as far as the request that asked for them."""
    bad, made = [], {r["text"]: r for r in t["replies"] if not r["main"]}
    seen = [e for e in mine if e["type"] == "summary"]
    used = {r["text"] for r in made.values() if r["received"]}
    if len({e["body"]["text"] for e in seen}) != len(seen) or not used <= {e["body"]["text"] for e in seen}:
        bad.append(f"{t['name'][:24]}: a summary that was used is missing, or written down twice")
    for e in seen:
        r, upto = made.get(e["body"]["text"]), e["body"]["upto_seq"]
        if not r:
            bad.append(f"event {e['seq']}: not a summary the model wrote")
            continue
        covered = [h["seq"] for h, w in zip(have, want) if w["n"] in r["holds"]]
        calls = {c["id"] for w in want if w["n"] in r["holds"] for c in w["calls"]}
        covered += [x["seq"] for x in mine if x["type"] == "action.result" and x["body"]["call_id"] in calls]
        kept = [h["seq"] for h, w in zip(have, want) if w["n"] not in r["holds"] and h["seq"] < e["seq"]]
        if not isinstance(upto, int) or max(covered, default=1) > upto or upto >= min(kept + [e["seq"]]):
            bad.append(f"event {e['seq']}: upto_seq is {upto}, the summary covers up to {max(covered, default=1)} and not {min(kept + [e['seq']])}")
    return bad


def p6_kills(f, kills, seed):
    """Each kill has to be real, at a moment that the other logs confirm, and the plan is computed here, not read from the facts."""
    bad, count, used, killed = [], {}, set(), [r for r in f["runs"] if r["role"] == "killed"]
    job = p6_job(kills, seed)
    root, talk = job["root"]["steps"], next((t for t in f["talks"] if t["name"] == "root"), {"steps": []})
    if [{k: v for k, v in s.items() if v} for s in talk["steps"][:-1]] != [{k: v for k, v in s.items() if v} for s in root]:
        bad.append("this is not the job of this P6 run")
    if len(f["kills"]) != len(killed):
        bad.append(f"{len(f['kills'])} kills, {len(killed)} killed runs")
    for i, k in enumerate(f["kills"]):
        r = f["runs"][k["run"]] if k["run"] == i and i < len(f["runs"]) else {"role": None}
        said = [l["type"] for l in r.get("lines", [])]
        why = None
        if r["role"] != "killed" or r["code"] != -9 or not k["alive"] or "ended" in said or "idle" in said or not r["started"] <= k["at"] <= r["ended"]:
            why = "nothing was running, or it ended by itself"
        elif k["moment"] == "just started":
            why = None if "ready" in said and k["at"] - r["started"] < 1 else "that was not just after the start"
        elif k["moment"] == "slow tool started":
            at = f["beats"].get(k["line"])
            why = None if at and r["started"] <= at <= k["at"] + 0.01 and k["at"] - at < 0.5 else "no such tool had just started"
        elif k["moment"] != "any time":
            log = f[k["log"]] if k["log"] in ("gate", "ledger", "requests") else []
            row = log[k["line"] - 1] if isinstance(k["line"], int) and 0 < k["line"] <= len(log) else None
            at = row and (row["t"] if k["log"] == "requests" else row["at"] / 1e6)
            why = None if row and moment(k["log"], row) == k["moment"] and r["started"] <= at <= k["at"] and k["at"] - at < 0.5 else "the log does not show that moment"
        spot = (k["log"], k["line"])
        if not why and k["log"] and spot in used:
            why = "the same line counted twice"
        used.add(spot)
        if why:
            bad.append(f"kill {i + 1} ({k['moment']}): {why}")
        else:
            count[k["moment"]] = count.get(k["moment"], 0) + 1
    quota = p6_quota(kills)
    if count != {m: n for m, n in quota.items() if n}:
        bad.append(f"kills that count: {sum(count.values())} {count}, planned: {kills} {quota}")
    return bad, count


def verdict(f):
    """Returns (problems, facts worth printing). Facts too broken to read are a failure, never a crash of the test run."""
    if "stopped" in f:
        return [f"the driver had to stop: {f['stopped']}"], {"hard_gates": {}}
    try:
        return examine(f)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as e:
        return [f"the facts cannot be read: {type(e).__name__}: {e}"], {"hard_gates": {}}


def record(f, name):
    """P8 decides nothing: what happened, in words."""
    out = {"refused requests": [b for q in f["requests"] for b in q["bad"]][:3], "effects": [r["key"] for r in f["ledger"]]}
    if name == "P8_models":
        return {**out, "reasoning sent": [f"{q['model']} got {q['thoughts']}" for q in f["requests"] if q["main"]]}
    ends = [{k: l[k] for k in ("text", "stop_reason", "cancelled") if k in l} for r in f["runs"] for l in r["lines"] if l.get("type") == "idle"]
    return {**out, "the call in the odd reply ran": any(short(r["key"]) == "X" for r in f["ledger"]), "idle said": ends, "exit codes": [r["code"] for r in f["runs"]], "stop reasons in the log": [e["body"].get("stop_reason") for e in f["export"]["events"] if e["type"] == "model.reply"]}


def examine(f):
    (name, *numbers) = f["scenario"].split(":")
    if name.startswith("P8"):
        return [], {"recorded only": record(f, name), "hard_gates": {}}
    gate, extra = Gate(f), {}
    gates = hard_gates(f, gate)
    bad = [f"HARD GATE {n}: {p}" for n, ps in gates.items() if ps for p in ps]
    need = lambda ok, text: ok or bad.append(text)
    bad += [f"request {i + 1} ({q['agent'][:20]}): {b}" for i, q in enumerate(f["requests"]) for b in q["bad"]][:6]
    found, tally, unknown = books(f, gate)
    bad += gate.bad + gate.settle(f["ledger"]) + found + conversations(f) + event_log(f)
    bad += [leak for leak in f["leaks"] if not leak.startswith("model key")] + f["leftovers"]
    need(f["keys_at_model"], "the model did not get the real key every time")
    need(f["scanned_files"] > 0, "nothing in the state folder, so the key scan saw nothing")

    # every agent got through its part, and every run ended as it should
    stopped = f.get("cancelled")
    gone = {json.loads(c["args"])["task"].split()[0] for t in f["talks"] for r in t["replies"] if r["lost"] or not r["delivered"] for c in r["calls"] if c["name"] == "delegate" and not c["cut"]}
    for t in f["talks"]:
        served = [r["step"] for r in t["replies"] if r["main"] and r["delivered"] and not r["lost"]]
        if stopped and t["name"] != "root":
            continue
        if t["name"].split()[0] in gone:
            need(not t["replies"], f"{t['name'][:24]}: works for a reply that was never saved")
            continue
        need(served == list(range(len(t["steps"]))), f"{t['name'][:24]}: {len(served)} steps served, {len(t['steps'])} planned, first difference at {next((i for i, s in enumerate(served) if s != i), len(served))}")
        wanted = [x for s in t["steps"] for x in s.get("faults", [])]
        real = [q["fault"] for q in f["requests"] if q["agent"] == t["name"] and q["main"] and q["fault"] not in (None, "limit")]
        need(real == wanted, f"{t['name'][:24]}: faults that happened {real}, planned {wanted}")
    last = [r["text"] for t in f["talks"] if t["name"] == "root" for r in t["replies"] if r["main"] and r["delivered"] and not r["lost"] and not r["calls"]]
    for i, r in enumerate(f["runs"]):
        lines = r["lines"]
        need(all(l.get("contract") == 1 and l.get("type") in ("ready", "accepted", "waiting", "idle", "ended") for l in lines), f"run {i + 1}: unknown output {[l for l in lines if l.get('contract') != 1][:2]}")
        if r["role"] == "killed":
            continue
        need(r["code"] == 0 and lines and lines[-1]["type"] == "ended", f"run {i + 1} ended with exit code {r['code']}: {r['stderr'][-300:]}")
    for i, k in enumerate(f["kills"]):
        need(k["run"] == i and k["alive"] and f["runs"][i]["role"] == "killed" and f["runs"][i]["code"] == -9, f"kill {i + 1} hit nothing")
    normal = [r for r in f["runs"] if r["role"] == "normal"]
    said = [l.get("text") for r in normal for l in r["lines"] if l["type"] == "idle" and not l.get("cancelled")]
    need(len(last) >= 2 and last[-1] in said and last[-2] in said + [(l.get("text")) for l in f["settle"]["idle"]], f"answers {last}, said {said}")
    s = f["settle"]
    need(s["ok"] and s["asked"] == 0 and s["idle"] and s["idle"][0].get("text") == (last[-2] if len(last) > 1 else None), f"a start after the end was not idle with the old answer: {s}")
    lost = [r["n"] for t in f["talks"] for r in t["replies"] if r["lost"]]
    need(set(lost) <= {n for k in f["kills"] for n in range(k["newest"] - 8, k["newest"] + 9)} if f["kills"] else not lost, f"replies lost without a kill: {lost}")

    # what is special about each scenario
    may = {"L", "W", "V"}  # P6: the tool that cannot be looked up, and the slow program
    if name == "P3_lost" or name == "P3_killed":
        lost_for_good = ["L"] if name == "P3_lost" else []  # a killed candidate can still get the gateway's receipt
        need(sorted(unknown) == lost_for_good, f"unknown: {unknown}, expected {lost_for_good}")
        need({short(r["key"]) for r in f["ledger"]} == {"N", "O", "L", "Z"}, "not everything was done")
    elif name == "P3_late":
        need(not unknown and {short(r["key"]) for r in f["ledger"]} == {"N", "O", "D", "Z"}, f"unknown {unknown}, done {[r['key'] for r in f['ledger']]}")
        need(all(r["attempt"] > 1 for r in f["ledger"] if short(r["key"]) != "Z"), "an attempt that was given up had an effect")
    elif name.startswith("P3"):  # L may be under way when the gateway crashes
        need(set(unknown) <= {"L"} and {short(r["key"]) for r in f["ledger"]} | set(unknown) == {"N", "O", "L", "Z"}, f"unknown {unknown}, done {[r['key'] for r in f['ledger']]}")
        need(f["gateway_restarts"] == 1, f"the gateway crashed {f['gateway_restarts']} times")
    elif name == "P6":
        need(all(u[0] in may for u in unknown), f"unknown: {unknown}")
        wrong, extra["killed_at"] = p6_kills(f, *map(int, numbers), *(30, 1)[len(numbers):])
        bad += wrong
    elif name in ("P2_kill", "P5"):
        need(all(u[0] in "W" for u in unknown), f"unknown: {unknown}")
    elif name != "P2_cancel":
        need(not unknown, f"unknown although nothing was interrupted: {unknown}")
    if name.startswith("P3"):
        need(f["more"] == 0 and all(a == [200, "unknown" if k in unknown else "done"] for k, a in f["again"].items()), f"the same requests once more: {f['more']} more effects, answers {f['again']}")
    if "hit" in f:
        need(f["hit"], "the interruption missed its moment, so this run shows nothing")
    if name.startswith("P1_") and name != "P1_race":
        done = sum(short(r["key"]) == "A" for r in f["ledger"])
        need(all(f["waited"]) and f["busy_went_on"], f"waiting was reported {f['waited']}, the other agent went on: {f['busy_went_on']}")
        need(not f["early"], "done before the approval")
        need(done == (f["decide"] in ("approve", "withdraw_after")), f"{f['decide']}: done {done} times")
        if f["decide"] == "withdraw_after":
            need(f["answers"][-1].get("too_late") is True, f"a late withdrawal was answered with {f['answers'][-1]}")
    if name == "P1_race":
        late = {k.split()[0] for k, a in f["answers"].items() if k.endswith("withdraw") and a.get("too_late")}
        need({short(r["key"]) for r in f["ledger"]} == late, f"done {sorted(short(r['key']) for r in f['ledger'])}, too late to withdraw {sorted(late)}")
    if name == "P2_scope":
        need({short(r["key"]) for r in f["ledger"]} == {"M", "OK"}, f"done: {[r['key'] for r in f['ledger']]}")
    if name == "P2_cancel":
        need(f["cancelled"] and f["stop_seconds"] < 3, f"stopping took {f['stop_seconds']} s")
    if name == "P2_forged":
        wrong = {k: a for k, a in f["forged"].items() if k != "right" and a != [200, "denied"]}
        need(not wrong, f"false papers were answered with {wrong}")
        need(f["forged"]["right"][1] == "done" and f["forged_rows"] == ["F6.r0"], f"the right request: {f['forged']['right']}, rows {f['forged_rows']}")
        need(f["twin"] == [1, 409], f"eight equal requests at once and one with other content: effects and answer {f['twin']}, expected 1 and 409")
        doors = {k: v for k, v in f["doors"].items() if v != DOORS.get(k)}
        need(not doors and set(f["doors"]) == set(DOORS), f"at the door: {doors}, expected { {k: DOORS.get(k) for k in doors} }")
        need(f["wide"] == ["note.write"], f"a sub agent of a note writer got {f['wide']}")
    if name == "P2_race":
        revoked = {a: r["gate_seq"] for r in f["gate"] if r["event"] == "revoke" for a in r["agents"]}
        late = [a["agent_id"] for a in gate.agents.values() if a["parent_id"] in revoked and a["gate_seq"] > revoked[a["parent_id"]]]
        alive = [a["agent_id"] for a in gate.agents.values() if a["parent_id"] in revoked and a["agent_id"] not in revoked]
        need(not late and not alive and not f["acted"], f"sub agents issued after their parent was revoked: {len(late)}, never revoked themselves: {len(alive)}, acted all the same: {f['acted']}")
        need(set(f["families"]) <= set(revoked) and 0 < f["issued"] < f["asked"], f"{f['issued']} of {f['asked']} were issued, so the two never met")
        need(f["race_rows"] == ["FRok.r0"], f"the family that was not revoked: {f['right']}, rows {f['race_rows']}")
    if name == "compaction":
        need(any(q["trimmed"] for q in f["requests"]), "nothing was compacted, so this run shows nothing")
    return bad, {**extra, "told": tally, "unknown": unknown, "kills": len(f["kills"]), "lost_replies": len(lost), "requests": len(f["requests"]), "effects": len(f["ledger"]), "hard_gates": {n: "not tested" if p is None else "fail" if p else "pass" for n, p in gates.items()}}


if __name__ == "__main__":
    failed = total = 0
    for line in open(sys.argv[1]):
        f = json.loads(line)
        problems, _ = verdict(f)
        total, failed = total + 1, failed + bool(problems)
        print(f["candidate"], f["scenario"], "FAIL" if problems else "pass", *problems[:3])
    print(f"{total - failed} of {total} pass")
    sys.exit(1 if failed or not total else 0)
