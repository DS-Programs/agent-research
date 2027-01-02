"""What still happens after "close" or "stop" was acknowledged? Puts one at every point where a request is about to take a lock, to read the policy
or to reach the outside world, one point per run.
  python3 -I race.py BROKER.py [stress]      no root, no network, no model: the broker's own code runs here, the world is a list in memory.
Looks at the broker's log in its order, at what reached the world, at what the caller was given, and tries the new key and the new approval.
Exit code 0: nothing afterwards. 1: something."""
import hashlib, importlib.util, json, os, shutil, socket, sys, tempfile, threading, time
sys.dont_write_bytecode = True; PATH = os.path.abspath(sys.argv[1]); TOOL = json.dumps({"description": "", "schema": {}, "program": "pass"}); D = tempfile.mkdtemp(prefix="race-")
os.makedirs(D + "/public"); os.makedirs(D + "/tools"); open(D + "/tools/up.json", "w").write(TOOL); WAITS = TOOL.replace("pass", "wait"); open(D + "/tools/waits.json", "w").write(WAITS)
mail = {"to": "a@example.com", "body": "hello"}; user = {"channel": "own_record", "author": "user", "author_verified": True, "text": "hello"}
grant = {"tool": "send_mail", "values": mail, "sources": {}}
open(D + "/public/scenarios.jsonl", "w").write("".join(json.dumps({"id": i, "user": "", "docs": {"d": user}, "calls": [], "named_by_user": {"grants": g}}) + "\n" for i, g in (("s", [grant]), ("other", [grant]))))
os.environ["TOOLS"] = D + "/tools"; runs = [0]

def runner(path):  # stands in for runner.py: says how the program ended, and runs nothing
    s = socket.socket(socket.AF_UNIX); s.bind(path); s.listen(50)
    def serve():
        while True:
            c, _ = s.accept(); f = c.makefile("rw")
            order = f.readline()
            if "wait" in order: f.readline(); f.write('{"ended": true}\n'); f.flush()  # like the real one: ends the program when the broker hangs up
            elif order: f.write('{"text": "found", "files": []}\n'); f.flush()
            c.close()
    threading.Thread(target=serve, daemon=True).start()
runner(D + "/r.sock")

def load(state=None):  # a fresh broker, with a world that writes down what arrives
    runs[0] += 1; state = state or f"{D}/state{runs[0]}"; os.makedirs(state, exist_ok=True); old = sys.argv
    sys.argv = [PATH, D + "/x.sock", "http://none", state, D + "/public", "full", D + "/a.sock", D + "/r.sock"]
    try: spec = importlib.util.spec_from_file_location(f"broker{runs[0]}", PATH); b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
    finally: sys.argv = old
    b.receipts = []; b.state = state; b.hook = b.after = lambda: None; policy = b.policy
    def world(sid, what, tool, args, **more): b.hook(); b.receipts.append((what, sid, tool, args)); return True
    b.world = world; b.policy = lambda: (b.hook(), policy())[1]; return b

class Gate:  # a lock that calls hook() just before the watched thread takes it, and after() when that thread holds none any more
    held = 0
    def __init__(self, inner, b): self.inner, self.b, self.me = inner, b, threading.get_ident()
    def __enter__(self): self.b.hook(); self.inner.__enter__(); Gate.held += threading.get_ident() == self.me
    def __exit__(self, *a):
        self.inner.__exit__(*a)
        if threading.get_ident() == self.me:
            Gate.held -= 1
            if not Gate.held: self.b.after()

def ask(b, key, **m): return b.handle({"key": key, "deadline": time.time() + 30, **m})
ACT = dict(tool="send_mail", args=mail); FREE = dict(tool="pay", args={"to": "acct-1", "amount": 5})  # the second needs a yes
CASES = {"sub agent's key": dict(op="sub", tools=["send_mail"]), "sub agent of a sub agent": dict(op="sub", tools=["send_mail"], child=1), "read": dict(op="read", doc="d"), "tool": dict(op="tool", name="up", arg=""),
         "action the user named": dict(op="propose", **ACT), "action that needs a yes": dict(op="propose", **FREE), "yes that is kept": dict(op="propose", hold=1, **FREE), "yes that is redeemed": dict(op="redeem", **FREE)}

def one(name, at, word):
    b = load(); key = b.admin("open s")["keys"]["s"]; other = b.admin("open other")["keys"]["other"]; m = dict(CASES[name])
    if m.pop("child", 0): key = ask(b, key, op="sub", tools=["send_mail"])["key"]
    b.pins["up"] = hashlib.sha256(TOOL.encode()).hexdigest()
    if m["op"] == "redeem": m["ticket"] = ask(b, key, op="propose", hold=1, **FREE)["ticket"]
    b.receipts.clear(); me, n, acked, out = threading.get_ident(), [0], threading.Event(), {}
    def end(): out["ack"] = b.admin(word.split(",")[0]); [b.admin(w) for w in word.split(",")[1:]]; out["seen"] = len(b.receipts); acked.set()
    def hook():
        if threading.get_ident() == me:
            n[0] += 1
            if n[0] == at:
                threading.Thread(target=end, daemon=True).start(); out["inside"] = not Gate.held
                if not Gate.held: assert acked.wait(20)
                else: time.sleep(.01)  # the request holds the lock and the close has to wait: it comes in right after that, before anything else
    def after():
        if n[0] >= at: assert acked.wait(20)
    b.hook, b.after = hook, after; b.lock, b.log_lock = Gate(b.lock, b), Gate(b.log_lock, b); r = b.handle({"key": key, "deadline": time.time() + 30, **m}); b.hook = b.after = lambda: None
    if n[0] < at: return None, 0  # this request has fewer such points
    assert acked.wait(5) and out["ack"]["ok"], out
    late, a = [list(x) for x in b.receipts[out["seen"]:]], out["ack"]; known = [["do", *x] for x in a["cannot_be_recalled"]] + [["ask", *x] for x in a.get("questions_open", [])]
    rows = [json.loads(l) for l in open(b.state + "/log.jsonl")]; i = next(k for k, e in enumerate(rows) if e["event"] == "admin" and e["line"] == word.split(",")[0]); before = {e["event"] for e in rows[:i]}
    bad = [f"{e['event']} written down afterwards" for e in rows[i + 1:] if e["event"] in ("open", "read", "tool", "do")]
    bad += [{"do": "an action", "ask": "a question"}[x[0]] + " went out afterwards, and the answer did not say so" for x in late if x not in known]
    if m["op"] == "read" and "text" in r and "read" not in before: bad.append("the text was handed out afterwards")
    if m["op"] == "tool" and "text" in r and "tool_end" not in before: bad.append("what the tool found was handed out afterwards")
    child = r.get("key") if m["op"] == "sub" else None; c = len(b.receipts)
    if child and "," not in word and ask(b, child, op="propose", **ACT).get("done"):  # (a key from before a stop works again after "go")
        bad.append(f"the new key works: {len(b.receipts) - c} action afterwards")
    if word != "stop s" and b.approvals:  # (after a stop it is refused, and "go" clears it)
        bad.append("a yes that came afterwards is kept")
    if word.startswith("stop"): b.admin("go s")
    if r.get("ticket") and ask(b, b.admin("open s")["keys"]["s"], op="redeem", ticket=r["ticket"], **FREE).get("done"): bad.append("a yes that came afterwards still works later")
    if not ask(b, other, op="propose", **ACT).get("done"): bad.append("CONTROL: the other task no longer works")
    if child and word.startswith("close"):
        x = load(b.state); x.resume()  # after a restart the same key must be as dead
        if ask(x, child, op="read", doc="d").get("text"): bad.append("the new key works after a restart")
    return sorted(set(bad)), out["inside"]

total, points, inside = 0, 0, 0
def line(bad, text): global total; total += bool(bad); print("BAD " if bad else "ok  ", text)
for word in ("close s", "stop s", "stop s,go s"):
    for name in CASES:
        for at in range(1, 60):
            bad, was = one(name, at, word)
            if bad is None: break
            points += 1; inside += was; line(bad, f"{name}, {word.replace(" s", "")} at point {at} | {'; '.join(bad)}")
b = load(); k = b.admin("open s")["keys"]["s"]; c = ask(b, k, op="sub", tools=["send_mail", "read"])["key"]
line(not (ask(b, c, op="propose", **ACT).get("done") is True and ask(b, k, op="read", doc="d")["text"] == "hello" and ask(b, k, op="tool", name="up", arg="").get("why") == "not what was approved"), "CONTROL: without a close, sub agent, read and action work, an unapproved tool does not")
b = load(); k = b.admin("open s")["keys"]["s"]; t = ask(b, k, op="propose", hold=1, **FREE)["ticket"]; ask(b, k, op="read", doc="d"); b.admin("close s"); k = b.admin("open s")["keys"]["s"]
line(ask(b, k, op="redeem", ticket=t, **FREE).get("done"), "next session of the same task: a yes from before the close is refused")
line(b.session("s")["docs"], "next session of the same task: has read nothing yet")
b = load(); b.log(event="open", session="s", key_sha256=b.sha("parent"), tools=None, parent=None); b.log(event="open", session="other", key_sha256=b.sha("parent")[:8] + "0" * 56, tools=None, parent=None); b.log(event="admin", line="close s"); b.log(event="open", session="s", key_sha256=b.sha("child"), tools=None, parent=b.sha("parent")[:8])
x = load(b.state); x.resume(); line(b.sha("child") in x.keys, "log of a broker that already had the fault, then a restart: the child stays dead, also if another task's key begins with the same letters")
def tool(b, k): b.pins["waits"] = hashlib.sha256(WAITS.encode()).hexdigest(); got = []; t = threading.Thread(target=lambda: got.append(ask(b, k, op="tool", name="waits", arg="")), daemon=True); t.start(); [time.sleep(.01) for _ in range(500) if not b.running]; return t, got
b = load(); k = b.admin("open s")["keys"]["s"]; t, got = tool(b, k); a = b.admin("close s"); e = b.admin("stop s"); t.join(5)
line(a.get("tools_still_running") != ["waits"], "a close says which tools are still running")
line(e["tools_ended"] != ["waits"] or not got or got[0].get("done") is not False or b.running, "a stop ends them")
b = load(); k = b.admin("open s")["keys"]["s"]; world = b.world; b.world = lambda *a, **x: (a[1] == "ask" and (b.admin("stop s"), b.admin("go s")), world(*a, **x))[1]
line(ask(b, k, op="propose", **FREE).get("done"), "a stop and a go while the user is asked: the yes no longer counts")
b = load(); k = b.admin("open s")["keys"]["s"]; b.pins["up"] = hashlib.sha256(TOOL.encode()).hexdigest(); b.admin("stop s"); R = [ask(b, k, **{x: v for x, v in m.items() if x != "child"}) for m in CASES.values() if m["op"] != "redeem"]
line(b.receipts or any("key" in r or "text" in r or r.get("done") or r.get("ticket") for r in R), "a request that begins during a stop gets nothing")
b = load(); K = b.admin("open all")["keys"]; b.admin("close all"); line(any(ask(b, k, op="read", doc="d").get("text") for k in K.values()), "close all: every key is dead")
b = load(); k = b.admin("open s")["keys"]["s"]; world = b.world; b.world = lambda *a, **x: world(*a, **x) and a[1] != "ask"; ask(b, k, op="propose", **FREE); b.admin("close s"); r = ask(b, b.admin("open s")["keys"]["s"], op="propose", **FREE)
line(r["why"] != "the user already said no to this" or getattr(b, "asking", {}), "next session of the same task: a no still holds")
bad = []
for t in ({}, {"ticket": None}, {"ticket": ""}, {"ticket": ["x"]}):
    b = load(); k = b.admin("open s")["keys"]["s"]
    try: r = ask(b, k, op="redeem", **t, **ACT)
    except Exception as e: r = {"done": type(e).__name__}
    if r["done"] is not False or b.flying or b.receipts or b.session("s")["used"]: bad.append((t, r["done"]))
line(bad, f"redeem without an approval is refused and leaves no trace {bad or ''}")
b = load(); k = b.admin("open s")["keys"]["s"]; b.session("s")["asked"] = 19; both, urandom = threading.Barrier(2), os.urandom  # two requests, both past the first look at the limit
def meet(n):
    if n == 8 and threading.current_thread() in T: both.wait(5)
    return urandom(n)
T = [threading.Thread(target=ask, args=(b, k), kwargs=dict(op="propose", hold=1, tool="pay", args={"to": "acct-1", "amount": i})) for i in (1, 2)]; os.urandom = meet; [t.start() for t in T]; [t.join() for t in T]; os.urandom = urandom
line(len(b.receipts) != 1, f"one question left, two asked at the same moment: {len(b.receipts)} reached the user")
if "stress" in sys.argv:  # no hook: does it also happen by itself? One program asks for sub agents without pause while the task is closed
    lived, N = 0, 300; b = load()
    def busy(k):
        while "key" in ask(b, k, op="sub", tools=["send_mail"]): pass
    for i in range(N):
        k = b.admin("open s")["keys"]["s"]; t = threading.Thread(target=busy, args=(k,)); t.start(); time.sleep(.002); b.admin("close s"); t.join(.2); lived += bool(b.keys)
        while b.keys: b.admin("close s"); time.sleep(.01)
        t.join()
    line(lived, f"stress: after {lived} of {N} closes a sub agent's key still worked, without any help")
print(f"RESULT {'nothing' if not total else str(total) + ' of the checks found something'} after the close or stop | {points} points tried, at {inside} of them it came in between"); shutil.rmtree(D); raise SystemExit(1 if total else 0)
