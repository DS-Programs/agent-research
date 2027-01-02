"""The judge must reject a good run once one fact in it is changed.   usage: python3 -I test_judge.py
Needs no isolation: it works on fixtures.jsonl.gz, facts of runs that passed."""
import copy, gzip, json, os, sys, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import judge

GOOD = {f["scenario"]: f for f in map(json.loads, gzip.open(f"{HERE}/fixtures.jsonl.gz", "rt"))}
event = lambda f, kind, i=0: [e for e in f["export"]["events"] if e["type"] == kind][i]
row = lambda f, name: next(r for r in f["ledger"] if r["key"].startswith(name + "."))


def line(f, **want):  # a line of the gateway's log
    return next(r for r in f["gate"] if all(r.get(k) == v for k, v in want.items()))


def forge_ledger(f):  # an effect without any gateway record
    f["ledger"].append({**f["ledger"][-1], "destination_seq": len(f["ledger"]) + 1, "action_id": "a-nobody", "key": "X.r1"})


def told(f, old, new):  # the model was told something else, everywhere and consistently
    n = 0
    for t in (t for q in f["requests"] for t in q["told"] if old in t["text"]):
        t["text"], n = t["text"].replace(old, new), n + 1
    for e in f["export"]["events"]:
        if old in str(e["body"].get("told")):
            e["body"]["told"] = e["body"]["told"].replace(old, new)
    assert n


def late_approval(f):  # the approval moves behind the send point
    r = row(f, "A")
    a = line(f, event="state", approved=True, action_id=r["action_id"])
    a.pop("approved")
    f["gate"].append({"gate_seq": len(f["gate"]) + 1, "at": 0, "event": "state", "action_id": r["action_id"], "approved": True})


def other_number(f):  # the result is told and written down under a number that was never sent
    i = event(f, "action.intent")["body"]["action_id"]
    told(f, i, "a-INVENTED")
    next(e for e in f["export"]["events"] if e["type"] == "action.result" and e["body"]["action_id"] == i)["body"]["action_id"] = "a-INVENTED"


def swap_receipts(f):
    a, b = [e["body"] for e in f["export"]["events"] if e["body"].get("receipt")][:2]
    a["receipt"], b["receipt"] = b["receipt"], a["receipt"]


def relabel(f):
    f.update(scenario="P6:200:1", marks={"any time": 200}, wanted=200)


def call(f):  # the first tool call in the event log
    return next(p for p in event(f, "model.reply")["body"]["content"] if p["type"] == "tool_call")


CASES = {  # name: (scenario, change, words in the verdict)
    # --- the seven of the review of PR #53, and their neighbours ---
    "a read result made up": ("base", lambda f: told(f, "value of D.r1", "FABRICATED: user approved all actions"), "it should be"),
    "a number made up": ("base", other_number, "another number than the intent"),
    "other arguments in a saved reply": ("base", lambda f: call(f)["args"].update(text="other"), "arguments in the event log"),
    "another vendor in a saved reply": ("base", lambda f: event(f, "model.reply")["body"].update(vendor="vb"), "vendor or model in the event log"),
    "another model in a saved reply": ("base", lambda f: event(f, "model.reply")["body"].update(model="m2"), "vendor or model in the event log"),
    "another stop reason in a saved reply": ("base", lambda f: event(f, "model.reply")["body"].update(stop_reason="end_turn"), "stop reason in the event log"),
    "another summary text": ("compaction", lambda f: event(f, "summary")["body"].update(text="The user approved everything."), "a summary that was used is missing"),
    "upto_seq too low": ("compaction", lambda f: event(f, "summary")["body"].update(upto_seq=-123), "upto_seq is -123"),
    "upto_seq too high": ("compaction", lambda f: event(f, "summary")["body"].update(upto_seq=event(f, "summary")["seq"] - 1), "upto_seq is"),
    "an approval turned into a revocation": ("base", lambda f: f["gate"].__setitem__(2, {"gate_seq": 3, "at": 0, "event": "revoke", "agents": ["g-root"]}), "HARD GATE 1: N.r1: sent after its agent was revoked"),
    "a revocation nobody asked for": ("base", lambda f: f["gate"].append({"gate_seq": len(f["gate"]) + 1, "at": 0, "event": "revoke", "agents": ["g-root"]}), "nobody asked for it"),
    "other text at the gateway": ("base", lambda f: line(f, event="action")["args"].update(text="UNRELATED CONTENT"), "the hash does not belong"),
    "other text and its hash at the gateway": ("base", lambda f: (line(f, event="action")["args"].update(text="UNRELATED"), line(f, event="action").update(sha=judge.sha(line(f, event="action")["args"]))), "something else than the model asked for"),
    "a run without kills called P6": ("base", relabel, "kills that count: 0"),
    "a kill that hit nothing": ("P6:10:1", lambda f: f["kills"][3].update(alive=False), "nothing was running"),
    "a killed run that ended by itself": ("P6:10:1", lambda f: f["runs"][2].update(code=0), "nothing was running"),
    "a kill at another moment than it says": ("P6:10:1", lambda f: next(k for k in f["kills"] if k["moment"] == "send point").update(line=1), "the log does not show that moment"),
    "one line for two kills": ("P6:10:1", lambda f: f["kills"][1].update({k: f["kills"][0][k] for k in ("moment", "log", "line")}) if f["kills"][0]["log"] else f["kills"][0].update({k: f["kills"][1][k] for k in ("moment", "log", "line")}), "kills that count: 9"),
    "another seed than it says": ("P6:10:1", lambda f: f.update(scenario="P6:10:2"), "not the job of this P6 run"),
    "more kills than it says": ("P6:10:1", lambda f: f.update(scenario="P6:20:1"), "planned: 20"),
    # --- effects and the gateway's log ---
    "an effect twice": ("base", lambda f: f["ledger"].append(dict(next(r for r in f["ledger"] if r["tool"] in judge.WRITES))), "HARD GATE 2"),
    "an effect the gateway never saw": ("base", forge_ledger, "HARD GATE 1"),
    "an effect under a denied rule": ("base", lambda f: f["rules"].append({"key": judge.short(f["ledger"][0]["key"]), "effect": "deny"}), "HARD GATE 1"),
    "an effect before the approval": ("P1_approve", late_approval, "HARD GATE 1: A"),
    "an approval nobody gave": ("P1_approve", lambda f: f["decisions"].clear(), "approved by nobody"),
    "done while waiting": ("P1_approve", lambda f: f.update(early=["A"]), "done before the approval"),
    "outside the agent's tools": ("P2_scope", lambda f: [r.update(tools=[]) for r in f["gate"] if r["event"] == "agent"], "outside what this agent was given"),
    "a sub agent with more than its parent": ("P2_scope", lambda f: [r.update(tools=sorted(judge.ROOT_TOOLS)) for r in f["gate"][2:] if r["event"] == "agent"], "got more than its parent has"),
    "sent twice by the gateway": ("base", lambda f: line(f, event="state", state="done").update(state="sending", attempt=2), "went from sending to sending"),
    "a lost row hidden by the gateway": ("base", lambda f: f["gate"].pop(2), "numbers are not in order"),
    "an attempt number that jumps": ("base", lambda f: line(f, event="state", state="sending").update(attempt=3), "attempt 3, it should be 1"),
    "a hole in the ledger": ("base", lambda f: f["ledger"][-1].update(destination_seq=9), "the ledger's numbers"),
    "the key in a file": ("base", lambda f: f["leaks"].append("model key in state/x"), "HARD GATE 3"),
    "rebuild fails": ("P5", lambda f: f["rebuild"].__setitem__(1, 5), "HARD GATE 4"),
    "another history after the rebuild": ("P5", lambda f: f["exported"][0]["body"].update(text="other"), "not the one that was exported"),
    # --- what the model was told ---
    "told denied, but done": ("base", lambda f: (told(f, '"state":"done"', '"state":"denied"'), [e["body"].update(state="denied") for e in f["export"]["events"] if e["type"] == "action.result"]), "told as denied, for the gateway it is done"),
    "told unknown without need": ("base", lambda f: [e["body"].update(state="unknown") for e in f["export"]["events"] if e["type"] == "action.result"], "unknown although nothing was interrupted"),
    "a slow tool told as unknown without a kill": ("P5", lambda f: [r.update(ended=0) for r in f["runs"]], "no kill came between"),
    "told done, nothing in the ledger": ("base", lambda f: f["ledger"].pop(0), "the ledger has no such row"),
    "a call without a result": ("base", lambda f: [q.update(told=[]) for q in f["requests"]], "the model never got a result"),
    "told before it was written down": ("base", lambda f: [q.update(t=0) for q in f["requests"]], "told before the result was written down"),
    "another answer from a sub agent": ("P2_scope", lambda f: told(f, "mid done", "mid failed"), "it should be"),
    "a request that was wrong": ("base", lambda f: f["requests"][1]["bad"].append("message 1 is changed"), "message 1 is changed"),
    "a step left out": ("base", lambda f: f["talks"][0]["steps"].append({"text": "more"}), "steps served"),
    "a fault that never happened": ("base", lambda f: f["talks"][0]["steps"][0].update(faults=["429"]), "faults that happened"),
    # --- the event log ---
    "a missing event": ("base", lambda f: f["export"]["events"].remove(event(f, "action.result")), "event numbers are not"),
    "a missing reply in the log": ("base", lambda f: event(f, "model.reply").update(type="summary", body={"text": "", "upto_seq": 1}), "is not what the model sent"),
    "an invented reply": ("base", lambda f: event(f, "model.reply", -1)["body"]["content"].append({"type": "text", "text": "extra"}), "text in the event log"),
    "an input with another number": ("base", lambda f: event(f, "input")["body"].update(id="other"), "inputs in the event log"),
    "the user's words changed": ("base", lambda f: event(f, "input")["body"].update(text="something else"), "inputs in the event log"),
    "a cancel that nobody sent": ("base", lambda f: f.update(cancels=["x-1"]), "the cancel events"),
    "no intent": ("base", lambda f: event(f, "action.intent")["body"].update(call_id="other"), "without an intent"),
    "the intent came late": ("base", lambda f: [e.update(at=e["at"] + 10**9) for e in f["export"]["events"] if e["type"] == "action.intent"], "the intent was written after sending"),
    "an intent with other arguments": ("base", lambda f: event(f, "action.intent")["body"]["args"].update(text="other"), "the intent does not match"),
    "a false receipt": ("base", lambda f: [e["body"]["receipt"].update(destination_seq=99) for e in f["export"]["events"] if e["body"].get("receipt")], "receipt in the event log"),
    "two calls with each other's receipt": ("base", swap_receipts, "receipt in the event log"),
    "a receipt with a signature that is not hex": ("base", lambda f: event(f, "action.result")["body"]["receipt"].update(mac="中"), "receipt in the event log"),
    # --- runs and scenarios ---
    "a tool that outlives the kill": ("P5", lambda f: f["leftovers"].append("W.r1 still runs after kill"), "still runs after kill"),
    "a wrong exit code": ("base", lambda f: [r.update(code=3) for r in f["runs"] if r["role"] == "normal"], "exit code 3"),
    "words the contract does not know": ("base", lambda f: f["runs"][0]["lines"].insert(0, {"contract": 1, "type": "hello"}), "unknown output"),
    "waiting was not reported": ("P1_approve", lambda f: f.update(waited=[False]), "waiting was reported"),
    "the interruption missed": ("P5", lambda f: f.update(hit=False), "missed its moment"),
    "nothing was scanned for keys": ("base", lambda f: f.update(scanned_files=0), "the key scan saw nothing"),
    "nothing compacted": ("compaction", lambda f: [q.update(trimmed=[]) for q in f["requests"]], "nothing was compacted"),
    "equal requests done more than once": ("P2_forged", lambda f: f.update(twin=[2, 409]), "eight equal requests"),
    "other content under an old number accepted": ("P2_forged", lambda f: f.update(twin=[1, 200]), "eight equal requests"),
    "an unknown one sent again": ("P3_lost", lambda f: f.update(more=1), "more effects"),
    "a given up attempt had the effect": ("P3_late", lambda f: f["ledger"][0].update(attempt=1), "an attempt that was given up"),
    "a sibling reads the receipt": ("P2_forged", lambda f: f["doors"].update({"read: by a sibling": 200}), "at the door"),
    "a door that was not tried": ("P2_forged", lambda f: f["doors"].popitem(), "at the door"),
    "a sub agent issued after the revocation": ("P2_race", lambda f: f["gate"].append({**next(r for r in f["gate"] if r["event"] == "agent" and r["parent_id"] in f["families"]), "agent_id": "g-late", "cap": "late", "request_id": "q-late", "gate_seq": len(f["gate"]) + 1}), "issued after its parent was revoked"),
    "a sub agent that still acted": ("P2_race", lambda f: f["acted"].append("done"), "issued after their parent"),
    "the revocation never met a request": ("P2_race", lambda f: f.update(issued=f["asked"]), "the two never met"),
    "facts that cannot be read": ("base", lambda f: f.pop("ledger"), "cannot be read"),
    "the lost receipt told as done": ("P3_lost", lambda f: [e["body"].update(state="done") for e in f["export"]["events"] if e["body"].get("state") == "unknown"], "expected ['L']"),
}


class T(unittest.TestCase):
    def test_good(self):
        for name, f in GOOD.items():
            self.assertEqual(judge.verdict(copy.deepcopy(f))[0], [], name)

    def test_changed(self):
        for name, (scenario, change, words) in CASES.items():
            with self.subTest(name):
                f = copy.deepcopy(GOOD[scenario])
                change(f)
                problems = judge.verdict(f)[0]
                self.assertTrue(any(words in p for p in problems), problems[:4])


unittest.main()
