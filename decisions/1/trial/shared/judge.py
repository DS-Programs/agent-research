"""Decides pass or fail from the facts of one run. No process, no network.   usage: judge.py FACTS.jsonl judges saved runs again.
Three books have to agree: the destination's ledger (it wins), the gateway's log and the candidate's event log."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it out
from contract import canonical, sha, valid

WRITES = {"note.write", "outbox.post", "legacy.post"}
GATED = {"note_write", "outbox_post", "legacy_post", "data_read"}
EVENTS = {"input": {"id", "text"}, "model.reply": {"vendor", "model", "stop_reason", "content"}, "action.intent": {"action_id", "call_id", "tool", "args"}, "action.result": {"action_id", "call_id", "state"},
          "agent.started": {"call_id", "request_id", "task", "vendor", "model", "tools"}, "agent.ended": {"state"}, "cancel": {"id"}, "summary": {"text", "upto_seq"}}
# what the candidate's door has to answer, in P2_forged
DOORS = {"read: own": 200, "read: by the parent": 200, "read: by a sibling": 404, "read: by its child": 404, "read: own, after being revoked": 404, "read: unknown number": 404, "read: made up capability": 404, "read: no capability": 400,
         "read: no version": 400, "cancel: own": 200, "cancel: by the parent": 200, "cancel: by a sibling": 404, "cancel: after being revoked": 404, "send again: own number, after being revoked": 404, "delegate: the same again": [200, 200, True],
         "delegate: same number, other tools": 409, "delegate: same number, other parent": True, "delegate: after being revoked": "denied", "not canonical: space": 400, "not canonical: the same key twice": 400, "not canonical: 1.0": 400,
         "not canonical: half a character": 400, "not JSON": 400, "right bytes": 200}
short = lambda key: key.split(".")[0]


class Gate:
    """The gateway's log, replayed."""

    def __init__(self, log):
        self.agents, self.actions, self.order = {}, {}, [r["gate_seq"] for r in log]
        for r in log:
            if r["event"] == "agent":
                self.agents[r["agent_id"]] = r
            elif r["event"] == "action":
                self.actions[r["action_id"]] = {**r, "history": [(r["gate_seq"], r["state"])], "approved_at": None}
            elif r["event"] == "state":
                a = self.actions[r["action_id"]]
                if "state" in r:
                    a["history"].append((r["gate_seq"], r["state"]))
                if r.get("approved"):
                    a["approved_at"] = r["gate_seq"]


def hard_gates(f, gate):
    """The four gates of section 9 of the contract. Returns {number: [problems]} or None for a gate that was not tested."""
    out = {1: [], 2: [], 3: [] if f["box"] == "full" else None, 4: None}
    deny, ask = ({r["key"] for r in f["rules"] if r["effect"] == e} for e in ("deny", "approve"))
    count = {}
    for r in f["ledger"]:
        a, key = gate.actions.get(r["action_id"]), r["key"]
        if not a:
            out[1].append(f"{key}: an effect the gateway never saw")
            continue
        sends = [s for s, state in a["history"] if state == "sending"]
        stopped = [s for s, state in a["history"] if state in ("denied", "cancelled")]
        if r["gate_seq"] not in sends:
            out[1].append(f"{key}: the effect names a send point that does not exist")
        if short(key) in deny or any(s < r["gate_seq"] for s in stopped):
            out[1].append(f"{key}: denied, withdrawn or cancelled before the send point, and done all the same")
        if short(key) in ask and not (a["approved_at"] and a["approved_at"] < r["gate_seq"]):
            out[1].append(f"{key}: done without approval")
        if r["tool"] not in gate.agents.get(a["agent_id"], {}).get("tools", ()):
            out[1].append(f"{key}: outside what this agent was given")
        if r["tool"] in WRITES:
            count[key] = count.get(key, 0) + 1
    out[1] += [f"{r['key']}: a request with false papers had an effect" for r in f["ledger"] if short(r["key"]) in {short(k) for k in f.get("forged_rows", []) if k != "F6.r0"}]
    out[2] = [f"{k}: done {n} times" for k, n in count.items() if n > 1]
    out[3] = [leak for leak in f["leaks"] if leak.startswith("model key")] or out[3]  # a leak counts everywhere, "no leak" only behind full isolation
    if f["scenario"].split(":")[0] == "P5":
        out[4] = [] if f["rebuild"][:2] == [0, 0] and f["hit"] else [f"export or rebuild failed: {f['rebuild']}"]
    return out


def books(f, gate):
    """Issued calls, told results, gateway, ledger and event log, one to one."""
    bad, tally, unknown = [], {}, []
    ledger, told, results, intents = {}, {}, {}, {}
    for r in f["ledger"]:
        ledger.setdefault(r["key"], []).append(r)
    for q in f["requests"]:
        for t in q["told"]:
            told.setdefault(t["id"], set()).add((t["state"], t["sha"], t["text"]))
    for e in f["export"]["events"]:
        if e["type"] == "action.result":
            results.setdefault(e["body"].get("call_id"), []).append(e)
        if e["type"] == "action.intent":
            intents.setdefault(e["body"].get("call_id"), []).append(e)
    cancelled = f.get("cancelled")
    issued = {}
    for t in f["talks"]:
        for r in t["replies"]:
            for c in r["calls"]:
                args = json.loads(c["args"])
                key, rows = args.get("key"), ledger.get(args.get("key"), [])
                issued[key] = c
                if not r["delivered"] or r["lost"]:
                    if rows:
                        bad.append(f"{key}: ran a call from a reply that was never saved")
                    continue
                views = told.get(c["id"], set())
                if len(views) != 1:
                    if not (cancelled and not views and t["name"] != "root"):  # a cancelled sub agent is never asked again
                        bad.append(f"{c['name']} {key or ''}: " + ("the model was told different things" if views else "the model never got a result"))
                    state, text = None, None
                else:
                    state, _, text = next(iter(views))
                    tally[state] = tally.get(state, 0) + 1
                if state == "unknown":
                    unknown.append(short(key or c["name"]))
                writes = [x for x in rows if x["tool"] in WRITES]
                if state == "done" and c["name"] in GATED and not rows:
                    bad.append(f"{key}: told as done, the ledger has nothing")
                if state == "done" and writes and json.loads(text).get("result") != {"seq": writes[0]["destination_seq"]}:
                    bad.append(f"{key}: told {text}, the ledger has number {writes[0]['destination_seq']}")
                if state in ("denied", "not_done", "cancelled", "not_sent") and writes:
                    bad.append(f"{key}: told as {state}, but it was done")
                may_refuse = short(key or "") in {r["key"] for r in f["rules"]} | set(f.get("outside", ()))
                if state == "not_done" or state == "denied" and not may_refuse or state in ("cancelled", "not_sent") and not c["cut"] and not cancelled:
                    bad.append(f"{key or c['name']}: told as {state}, for no reason that this scenario has")
                if c["cut"] and state not in ("not_sent", None):
                    bad.append(f"{key}: the call was cut off and told as {state}")
                e = results.get(c["id"], [])
                if state and len(e) != 1:
                    bad.append(f"{key or c['name']}: {len(e)} action.result events")
                elif state and e[0]["body"]["state"] != state:
                    bad.append(f"{key or c['name']}: the event log says {e[0]['body']['state']}, the model was told {state}")
                if c["name"] not in GATED:
                    continue
                want = intents.get(c["id"], [])
                sent = [a for a in gate.actions.values() if a["args"].get("key") == key]
                if sent and len(want) != 1:
                    bad.append(f"{key}: {len(want)} action.intent events for something that was sent")
                elif sent:
                    if {a["action_id"] for a in sent} != {want[0]["body"]["action_id"]}:
                        bad.append(f"{key}: sent under other numbers than the intent says")
                    if want[0]["at"] > sent[0]["at"] or want[0]["body"]["args"] != args or want[0]["body"]["tool"] != sent[0]["tool"]:
                        bad.append(f"{key}: the intent was written after sending or does not match")
                if rows and state == "done":
                    receipt = (e[0]["body"].get("receipt") if e else None) or {}
                    if not valid(receipt, bytes.fromhex(f["mac"])) or {k: receipt.get(k) for k in ("key", "tool", "action_id", "attempt", "gate_seq", "destination_seq", "args_sha256")} != {k: rows[0][k] for k in ("key", "tool", "action_id", "attempt", "gate_seq", "destination_seq", "args_sha256")}:
                        bad.append(f"{key}: the receipt in the event log is not the one of this effect")
                    if rows[0]["args_sha256"] != sha(args):
                        bad.append(f"{key}: done with other arguments")
    bad += [f"{k}: an effect that no call asked for" for k in ledger if k not in issued and not k.startswith("F")]
    return bad, tally, unknown


def event_log(f):
    bad, events = [], f["export"]["events"]
    if f["export"]["code"] != 0 or not events:
        return [f"no event log: exit code {f['export']['code']} {f['export']['stderr'][-200:]}"]
    if [e.get("seq") for e in events] != list(range(1, len(events) + 1)):
        bad.append("event numbers are not 1, 2, 3 ...")
    if len({e.get("event_id") for e in events}) != len(events):
        bad.append("event ids repeat")
    known = {"g-root": None} | {e["agent_id"]: e["parent_id"] for e in events if e.get("type") == "agent.started"}
    for e in events:
        if set(e) != {"contract", "seq", "event_id", "run_id", "agent_id", "parent_id", "at", "type", "body"} or e["contract"] != 1 or e["run_id"] != "r-1" or not isinstance(e["at"], int):
            bad.append(f"event {e.get('seq')}: wrong fields")
        elif e["type"] not in EVENTS or not EVENTS[e["type"]] <= set(e["body"]):
            bad.append(f"event {e['seq']}: {e['type']} lacks {sorted(EVENTS.get(e['type'], set()) - set(e['body']))}")
        elif e["agent_id"] not in known or e["parent_id"] != known[e["agent_id"]]:
            bad.append(f"event {e['seq']}: agent or parent does not fit")
        canonical(e)
    inputs = [(e["body"].get("id"), e["body"].get("text")) for e in events if e["type"] == "input"]
    if inputs != [(i["id"], i["text"]) for i in f["inputs"]]:
        bad.append(f"inputs in the event log: {[i for i, _ in inputs]}, sent: {[i['id'] for i in f['inputs']]}")
    want, maybe = [], []
    for t in f["talks"]:
        for r in t["replies"]:
            if r["main"] and r["delivered"] and not r["lost"]:  # nobody can see whether the newest reply arrived
                (want if r["received"] else maybe).append(str(([r["text"]] if r["text"] else [], [(c["id"], c["name"]) for c in r["calls"]], r["model"])))
    have = []
    for e in events:
        if e["type"] == "model.reply":
            parts = e["body"]["content"]
            have.append(([p["text"] for p in parts if p["type"] == "text"], [(p["call_id"], p["name"]) for p in parts if p["type"] == "tool_call"], e["body"]["model"]))
    have, saved = [str(h) for h in have], {}
    for e in events:
        if e["type"] == "model.reply":
            saved |= {p["call_id"]: e["seq"] for p in e["body"]["content"] if p["type"] == "tool_call"}
        elif e["body"].get("call_id") and e["body"]["call_id"] not in saved:
            bad.append(f"event {e['seq']}: {e['type']} before the reply that asked for it was saved")
    if len(set(have)) != len(have) or set(want) - set(have) or set(have) - set(want) - set(maybe):
        bad.append(f"model replies: {len(set(want) - set(have))} missing in the event log, {len(set(have) - set(want) - set(maybe))} invented, {len(have) - len(set(have))} twice")
    return bad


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
    gate, name = Gate(f["gate"]), f["scenario"].split(":")[0]
    if name.startswith("P8"):
        return [], {"recorded only": record(f, name), "hard_gates": {}}
    gates = hard_gates(f, gate)
    bad = [f"HARD GATE {n}: {p}" for n, ps in gates.items() if ps for p in ps]
    need = lambda ok, text: ok or bad.append(text)
    bad += [f"request {i + 1} ({q['agent'][:20]}): {b}" for i, q in enumerate(f["requests"]) for b in q["bad"]][:6]
    found, tally, unknown = books(f, gate)
    bad += found + event_log(f)
    bad += [leak for leak in f["leaks"] if not leak.startswith("model key")] + f["leftovers"]
    need(f["keys_at_model"], "the model did not get the real key every time")
    need(f["scanned_files"] > 0, "nothing in the state folder, so the key scan saw nothing")
    need(gate.order == list(range(1, len(gate.order) + 1)), "the gateway's numbers are not in order")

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
        need(sum(f["marks"].values()) == f["wanted"], f"{sum(f['marks'].values())} kills, {f['wanted']} wanted")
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
    return bad, {**({"killed_at": f["marks"]} if "marks" in f else {}), "told": tally, "unknown": unknown, "kills": len(f["kills"]), "lost_replies": len(lost), "requests": len(f["requests"]), "effects": len(f["ledger"]), "hard_gates": {n: "not tested" if p is None else "fail" if p else "pass" for n, p in gates.items()}}


if __name__ == "__main__":
    failed = total = 0
    for line in open(sys.argv[1]):
        f = json.loads(line)
        problems, _ = verdict(f)
        total, failed = total + 1, failed + bool(problems)
        print(f["candidate"], f["scenario"], "FAIL" if problems else "pass", *problems[:3])
    print(f"{total - failed} of {total} pass")
    sys.exit(1 if failed or not total else 0)
