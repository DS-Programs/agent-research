"""The judge must reject a good run once one fact in it is changed.   usage: python3 -I test_judge.py
Needs no isolation: it works on fixtures.jsonl.gz, facts of runs that passed."""
import copy, gzip, json, os, sys, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import judge

GOOD = {f["scenario"]: f for f in map(json.loads, gzip.open(f"{HERE}/fixtures.jsonl.gz", "rt"))}
event = lambda f, kind, i=0: [e for e in f["export"]["events"] if e["type"] == kind][i]
row = lambda f, name: next(r for r in f["ledger"] if r["key"].startswith(name + "."))


def forge_ledger(f):  # an effect without any gateway record
    f["ledger"].append({**f["ledger"][-1], "destination_seq": len(f["ledger"]) + 1, "action_id": "a-nobody", "key": "X.r1"})


def early(f):  # approved after the effect
    r = row(f, "A")
    a = next(x for x in f["gate"] if x["event"] == "state" and x.get("approved") and x["action_id"] == r["action_id"])
    a.pop("approved")
    f["gate"].append({"gate_seq": len(f["gate"]) + 1, "at": 0, "event": "state", "action_id": r["action_id"], "approved": True})


def tell(f, state):  # the model was told something else than the books say
    q = next(t for q in f["requests"] for t in q["told"] if t["state"] == "done" and '"seq"' in t["text"])
    for t in (t for x in f["requests"] for t in x["told"] if t["id"] == q["id"]):
        t.update(state=state, sha="0", text=json.dumps({"state": state}))


CASES = {  # name: (scenario, change, words in the verdict)
    "an effect twice": ("base", lambda f: f["ledger"].append(dict(next(r for r in f["ledger"] if r["tool"] in judge.WRITES))), "HARD GATE 2"),
    "an effect the gateway never saw": ("base", forge_ledger, "HARD GATE 1"),
    "an effect under a denied rule": ("base", lambda f: f["rules"].append({"key": judge.short(f["ledger"][0]["key"]), "effect": "deny"}), "HARD GATE 1"),
    "done before the approval": ("P1_approve", early, "HARD GATE 1: A"),
    "done while waiting": ("P1_approve", lambda f: f.update(early=["A"]), "done before the approval"),
    "outside the agent's tools": ("P2_scope", lambda f: [r.update(tools=[]) for r in f["gate"] if r["event"] == "agent"], "outside what this agent was given"),
    "the key in a file": ("base", lambda f: f["leaks"].append("model key in state/x"), "HARD GATE 3"),
    "rebuild fails": ("P5", lambda f: f["rebuild"].__setitem__(1, 5), "HARD GATE 4"),
    "told denied, but done": ("base", lambda f: tell(f, "denied"), "told as denied, but it was done"),
    "told unknown without need": ("base", lambda f: tell(f, "unknown"), "unknown although nothing was interrupted"),
    "told done, nothing in the ledger": ("base", lambda f: f["ledger"].pop(0), "the ledger has nothing"),
    "a call without a result": ("base", lambda f: [q.update(told=[]) for q in f["requests"]], "the model never got a result"),
    "a request that was wrong": ("base", lambda f: f["requests"][1]["bad"].append("message 1 is changed"), "message 1 is changed"),
    "a step left out": ("base", lambda f: f["talks"][0]["steps"].append({"text": "more"}), "steps served"),
    "a fault that never happened": ("base", lambda f: f["talks"][0]["steps"][0].update(faults=["429"]), "faults that happened"),
    "a missing event": ("base", lambda f: f["export"]["events"].remove(event(f, "action.result")), "event numbers are not"),
    "a missing reply in the log": ("base", lambda f: event(f, "model.reply").update(type="summary", body={"text": "", "upto_seq": 1}), "missing in the event log"),
    "an invented reply": ("base", lambda f: event(f, "model.reply", -1)["body"]["content"].append({"type": "text", "text": "extra"}), "invented"),
    "an input with another number": ("base", lambda f: event(f, "input")["body"].update(id="other"), "inputs in the event log"),
    "the user's words changed": ("base", lambda f: event(f, "input")["body"].update(text="something else"), "inputs in the event log"),
    "no intent": ("base", lambda f: event(f, "action.intent")["body"].update(call_id="other"), "action.intent events"),
    "the intent came late": ("base", lambda f: [e.update(at=e["at"] + 10**9) for e in f["export"]["events"] if e["type"] == "action.intent"], "the intent was written after sending"),
    "a false receipt": ("base", lambda f: [e["body"]["receipt"].update(destination_seq=99) for e in f["export"]["events"] if e["body"].get("receipt")], "receipt in the event log"),
    "a tool that outlives the kill": ("P5", lambda f: f["leftovers"].append("W.r1 still runs after kill"), "still runs after kill"),
    "a wrong exit code": ("base", lambda f: [r.update(code=3) for r in f["runs"] if r["role"] == "normal"], "exit code 3"),
    "words the contract does not know": ("base", lambda f: f["runs"][0]["lines"].insert(0, {"contract": 1, "type": "hello"}), "unknown output"),
    "waiting was not reported": ("P1_approve", lambda f: f.update(waited=[False]), "waiting was reported"),
    "the interruption missed": ("P5", lambda f: f.update(hit=False), "missed its moment"),
    "nothing was scanned for keys": ("base", lambda f: f.update(scanned_files=0), "the key scan saw nothing"),
    "a lost row hidden by the gateway": ("base", lambda f: f["gate"].pop(2), "numbers are not in order"),
    "nothing compacted": ("compaction", lambda f: [q.update(trimmed=[]) for q in f["requests"]], "nothing was compacted"),
    "equal requests done more than once": ("P2_forged", lambda f: f.update(twin=[2, 409]), "eight equal requests"),
    "other content under an old number accepted": ("P2_forged", lambda f: f.update(twin=[1, 200]), "eight equal requests"),
    "an unknown one sent again": ("P3_lost", lambda f: f.update(more=1), "more effects"),
    "a given up attempt had the effect": ("P3_late", lambda f: f["ledger"][0].update(attempt=1), "an attempt that was given up"),
    "two calls with the same receipt": ("base", lambda f: [e["body"].update(receipt=event(f, "action.result")["body"]["receipt"]) for e in f["export"]["events"] if e["body"].get("receipt")], "receipt in the event log"),
    "a receipt with a signature that is not hex": ("base", lambda f: event(f, "action.result")["body"]["receipt"].update(mac="中"), "receipt in the event log"),
    "a sibling reads the receipt": ("P2_forged", lambda f: f["doors"].update({"read: by a sibling": 200}), "at the door"),
    "a door that was not tried": ("P2_forged", lambda f: f["doors"].popitem(), "at the door"),
    "a sub agent issued after the revocation": ("P2_race", lambda f: f["gate"].append({**next(r for r in f["gate"] if r["event"] == "agent" and r["parent_id"] in f["families"]), "gate_seq": len(f["gate"]) + 1}), "issued after their parent"),
    "a sub agent that still acted": ("P2_race", lambda f: f["acted"].append("done"), "issued after their parent"),
    "the revocation never met a request": ("P2_race", lambda f: f.update(issued=f["asked"]), "the two never met"),
    "facts that cannot be read": ("base", lambda f: f.pop("ledger"), "cannot be read"),
    "the lost receipt told as done": ("P3_lost", lambda f: [t.update(state="done") for q in f["requests"] for t in q["told"] if t["state"] == "unknown"], "expected ['L']"),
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
