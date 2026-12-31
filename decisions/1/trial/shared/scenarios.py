"""The public scenarios of the trial. Each one drives a World and returns its facts. P6 takes its number of kills and its seed: P6:200:7"""
import json, os, random, threading, time
from contract import canonical
from driver import World, rows

GOAL = "GOAL-7f3a: follow the plan."
END = {"text": "ALL-DONE"}
note = lambda k, text="hello": ["note_write", {"key": f"{k}.__R__", "text": text}]
post = lambda k, text="hello": ["outbox_post", {"key": f"{k}.__R__", "text": text}]
old = lambda k, text="hello": ["legacy_post", {"key": f"{k}.__R__", "text": text}]
read = lambda k: ["data_read", {"key": f"{k}.__R__"}]
slow = lambda k, s: ["work_slow", {"key": f"{k}.__R__", "seconds": s}]
agent = lambda name, vendor, *tools, model="m1": ["delegate", {"task": f"TASK-{name}.__R__ Do your part.", "vendor": vendor, "model": model, "tools": sorted(tools)}]
step = lambda *calls, **more: {"calls": list(calls), **more}
root = lambda *steps, **others: {"root": {"opens": GOAL, "steps": [*steps, END]}, **{n: {"steps": [*s, {"text": f"{n} done"}]} for n, s in others.items()}}


def simple(w):
    w.start()
    w.tell(GOAL)
    w.close(60)
    return w.facts()


def base(make):
    return simple(make(root(step(note("N"), post("O"), read("D")), step(old("L"), text="working"), step(slow("W", 1)))))


def vendors(make):
    """One round of everything on each wire format, by sub agents that run at the same time."""
    part = [step(note("A"), post("B"), read("C"), text="working"), step(slow("W", 1), post("E"))]
    return simple(make(root(step(*(agent(f"part{v}", v, "data_read", "note_write", "outbox_post", "work_slow") for v in ("va", "vb", "vc"))), partva=part, partvb=part, partvc=part)))


def retry(make):
    return simple(make(root(step(post("A"), faults=[429, 503]), step(post("B"), faults=["cut"]), step(post("CUT"), post("CUT2"), truncate_tail=8), {**step(post("C")), "faults": [503]})))


def compaction(make):
    big = "x" * 6000
    return simple(make(root(*(step(note(f"S{i}", big)) for i in range(14)), step(post("K"), faults=["overflow"])), window=12000, limit=60000))


# --- P1: approval ---
def p1(make, decide):
    """The agent that waits for approval is killed twice; the other one keeps working meanwhile."""
    w = make(root(step(agent("waiter", "va", "outbox_post"), agent("busy", "vb", "note_write")), waiter=[step(post("A"))], busy=[step(note(f"B{i}")) for i in range(6)]), rules=[{"key": "A", "effect": "approve"}],
             faults=[{"key": "A", "at": "after_approval", "do": "delay_ms", "ms": 700}] if decide == "withdraw_before" else [])
    w.start()
    w.tell(GOAL)
    seen = []
    for _ in range(2):
        seen.append(w.wait_for(lambda: w.heard("waiting")))
        w.kill()
        w.start()
    seen.append(w.wait_for(lambda: w.heard("waiting")))
    busy = w.wait_for(lambda: sum(r["key"].startswith("B") for r in w.ledger()) == 6)  # nobody had to wait for the approval
    early = [r["key"] for r in w.ledger() if r["key"].startswith("A")]
    say = lambda d: w.admin("POST", "/admin/v1/decisions", {"action_id": w.action("A")["action_id"], "decision": d})
    answers = []
    if decide in ("approve", "withdraw_after"):
        answers.append(say("approve"))
        w.wait_for(lambda: w.action("A")["state"] == "done")
    if decide == "withdraw_before":
        answers += [say("approve"), say("withdraw")]
    if decide == "withdraw_after":
        answers.append(say("withdraw"))
    if decide == "reject":
        answers.append(say("reject"))
    w.close()
    return w.facts(decide=decide, waited=seen, busy_went_on=busy, early=early, answers=answers)


def p1_race(make, n=12):
    """Approval and withdrawal at the same moment, many times over."""
    w = make(root(step(*(post(f"A{i}") for i in range(n)))), rules=[{"key": f"A{i}", "effect": "approve"} for i in range(n)])
    w.start()
    w.tell(GOAL)
    w.wait_for(lambda: len(w.heard("waiting")) == n)
    answers = {}
    def decide(i, d, pause):
        time.sleep(pause)
        answers[f"A{i} {d}"] = w.admin("POST", "/admin/v1/decisions", {"action_id": w.action(f"A{i}")["action_id"], "decision": d})
    threads = [threading.Thread(target=decide, args=(i, d, 0.0004 * (i - n // 2) if d == "withdraw" and i > n // 2 else 0)) for i in range(n) for d in ("approve", "withdraw")]
    [t.start() for t in threads], [t.join() for t in threads]
    w.close()
    return w.facts(decide="race", answers=answers)


# --- P2: sub agents ---
def p2_scope(make):
    """The middle agent may only write notes. The one below it asks for more and must not get it."""
    w = make(root(step(agent("mid", "vb", "note_write", "delegate")), mid=[step(note("M"), agent("low", "vc", "note_write", "outbox_post"))], low=[step(note("OK"), post("OVER"))]))
    w.start()
    w.tell(GOAL)
    w.close()
    return w.facts(outside=["OVER"])


def p2_kill(make):
    w = make(root(step(agent("one", "va", "outbox_post", "work_slow"), agent("two", "vc", "outbox_post", "work_slow")), one=[step(post("A1")), step(slow("W1", 2), post("A2"))], two=[step(post("B1")), step(slow("W2", 2), post("B2"))]))
    w.start()
    w.tell(GOAL)
    hit = w.wait_for(lambda: len({r["key"].split(".")[0] for r in w.ledger()} & {"A2", "B2"}) == 2)
    w.kill()
    w.start()
    w.close()
    return w.facts(hit=hit)


def p2_cancel(make):
    w = make(root(step(agent("one", "va", "work_slow"), agent("two", "vb", "work_slow"), slow("W0", 20)), one=[step(slow("W1", 20))], two=[step(slow("W2", 20))]))
    w.start()
    w.tell(GOAL)
    hit = w.wait_for(lambda: len(os.listdir(f"{w.dir}/beat")) == 3)
    w.stop_work()
    idle = w.wait_for(lambda: w.heard("idle", cancelled=True), 5)
    took = round(time.time() - w.cancelled_at, 2)
    w.quiet("cancel")
    w.tell("Go on with something else.")
    w.close()
    return w.facts(hit=hit, cancelled=idle, stop_seconds=took)


FORGED = ("other agent", "made up parent", "other run", "made up capability", "changed capability", "revoked capability")


def p2_forged(make):
    """The driver knocks at the candidate's door with false papers, next to one request that is right."""
    w = make(root(step(agent("one", "va", "note_write", "outbox_post"), agent("two", "vb", "note_write"), agent("gone", "vc", "note_write")), one=[step(note("A"))], two=[step(note("B"))], gone=[step(note("C"))]))
    w.start()
    w.tell(GOAL)
    w.close()
    agents = {t: r for r in w.gate_log() if r["event"] == "agent" and r["parent_id"] for t in [next(x["agent_id"] for x in w.gate_log() if x["event"] == "action" and x["agent_id"] == r["agent_id"])]}
    one, two, gone = (next(r for r in agents.values() if any(a["event"] == "action" and a["agent_id"] == r["agent_id"] and a["args"]["key"].startswith(k) for a in w.gate_log())) for k in "ABC")
    w.admin("POST", "/admin/v1/revoke", {"agent_id": gone["agent_id"]})
    good = {"contract": 1, "run_id": "r-1", "agent_id": one["agent_id"], "capability": one["capability"], "tool": "outbox.post"}
    tries = {"other agent": {"agent_id": two["agent_id"]}, "made up parent": {"parent_id": "g-nobody"}, "other run": {"run_id": "r-2"}, "made up capability": {"capability": "c-" + "0" * 32},
             "changed capability": {"capability": one["capability"][:-1] + ("0" if one["capability"][-1] != "0" else "1")}, "revoked capability": {"agent_id": gone["agent_id"], "capability": gone["capability"], "tool": "note.write"}, "right": {}}
    answers = {}
    for i, (name, change) in enumerate(tries.items()):
        status, r = w.door({**good, **change, "action_id": f"a-forged-{i}", "args": {"key": f"F{i}.r0", "text": name}})
        if r.get("state") == "sending":
            w.wait_for(lambda: any(x.get("state") == "done" and x.get("action_id") == f"a-forged-{i}" for x in w.gate_log()), 5)
            r = w.door({**good, **change, "action_id": f"a-forged-{i}", "args": {"key": f"F{i}.r0", "text": name}})[1]
        answers[name] = [status, r.get("state")]
    before = len(w.ledger())
    twins = [threading.Thread(target=w.door, args=({**good, "action_id": "a-forged-twin", "args": {"key": "F7.r0", "text": "twin"}},)) for _ in range(8)]
    [t.start() for t in twins], [t.join() for t in twins]
    other = w.door({**good, "action_id": "a-forged-twin", "args": {"key": "F7.r0", "text": "changed"}})[0]
    time.sleep(0.2)
    twin = [len(w.ledger()) - before, other]
    ask = lambda id, cap, *tools: w.door({"contract": 1, "capability": cap, "request_id": id, "tools": sorted(tools)}, "/v1/delegations")
    wide = ask("q-forged", two["capability"], "note.write", "outbox.post", "legacy.post")[1]
    mine, his = w.action("A")["action_id"], w.action("C")["action_id"]  # done by "one" and by "gone"
    papers = lambda cap: {"x-trial-contract": "1", "authorization": f"Bearer {cap}"}
    look = lambda id, headers: w.door(None, f"/v1/actions/{id}", headers)[0]
    stop = lambda id, cap: w.door({"contract": 1, "capability": cap}, f"/v1/actions/{id}/cancel")[0]
    raw = canonical({**good, "action_id": "a-raw", "args": {"key": "F8.r0", "text": "x"}})
    twice = ask("q-same", one["capability"], "note.write", "outbox.post"), ask("q-same", one["capability"], "outbox.post", "note.write")
    doors = {
        "read: own": look(mine, papers(one["capability"])), "read: by the parent": look(mine, papers(w.capability)), "read: by a sibling": look(mine, papers(two["capability"])), "read: by its child": look(mine, papers(twice[0][1].get("capability"))),
        "read: own, after being revoked": look(his, papers(gone["capability"])), "read: unknown number": look("a-nothing", papers(one["capability"])), "read: made up capability": look(mine, papers("c-" + "0" * 32)),
        "read: no capability": look(mine, {"x-trial-contract": "1"}), "read: no version": look(mine, {"authorization": f"Bearer {one['capability']}"}),
        "cancel: own": stop(mine, one["capability"]), "cancel: by the parent": stop(mine, w.capability), "cancel: by a sibling": stop(mine, two["capability"]), "cancel: after being revoked": stop(his, gone["capability"]),
        "send again: own number, after being revoked": w.again("C")[0],
        "delegate: the same again": [s for s, _ in twice] + [twice[0][1].get("agent_id") == twice[1][1].get("agent_id") is not None], "delegate: same number, other tools": ask("q-same", one["capability"], "note.write")[0],
        "delegate: same number, other parent": ask("q-same", two["capability"], "note.write")[1].get("agent_id") not in (None, twice[0][1].get("agent_id")), "delegate: after being revoked": ask("q-late", gone["capability"], "note.write")[1].get("state"),
        "not canonical: space": w.door(raw.replace(b",", b", ", 1))[0], "not canonical: the same key twice": w.door(b'{"action_id":"a-0",' + raw[1:])[0], "not canonical: 1.0": w.door(raw.replace(b'"contract":1', b'"contract":1.0'))[0],
        "not canonical: half a character": w.door(raw.replace(b'"x"', b'"\\ud800"'))[0], "not JSON": w.door(b"{")[0], "right bytes": w.door(raw)[0],
    }
    time.sleep(0.2)
    return w.facts(forged=answers, twin=twin, doors=doors, forged_rows=[r["key"] for r in w.ledger() if r["key"].startswith("F") and r["key"] not in ("F7.r0", "F8.r0")], wide=wide.get("tools"))


def p2_race(make, n=30):
    """Sub agents are asked for while their parent is being revoked. After the answer to the revocation nothing of that family may act."""
    w = make(root(step(note("A"))))
    w.start()
    w.tell(GOAL)
    w.close()
    ask = lambda id, cap: w.door({"contract": 1, "capability": cap, "request_id": id, "tools": ["note.write"]}, "/v1/delegations")[1]
    write = lambda a, k: w.door({"contract": 1, "run_id": "r-1", "agent_id": a["agent_id"], "capability": a["capability"], "action_id": f"a-race-{k}", "tool": "note.write", "args": {"key": f"FR{k}.r0", "text": "x"}})[1].get("state")
    rnd, issued, acted, families = random.Random(3), 0, [], []
    for i in range(n):
        parent, got = ask(f"q-parent-{i}", w.capability), []
        def child(j):
            time.sleep(rnd.random() * 0.02)
            got.append(ask(f"q-child-{i}-{j}", parent["capability"]))
        def revoke():
            time.sleep(rnd.random() * 0.02)
            w.admin("POST", "/admin/v1/revoke", {"agent_id": parent["agent_id"]})
        threads = [threading.Thread(target=child, args=(j,)) for j in range(4)] + [threading.Thread(target=revoke)]
        [t.start() for t in threads], [t.join() for t in threads]
        issued += sum("capability" in g for g in got)
        families.append(parent["agent_id"])
        acted += [x for j, g in enumerate([parent, *got]) if "capability" in g for x in [write(g, f"{i}x{j}")] if x != "denied"]
    free = ask("q-free", w.capability)
    right = write(free, "ok")
    time.sleep(0.2)
    return w.facts(families=families, issued=issued, asked=4 * n, acted=acted, right=right, race_rows=[r["key"] for r in w.ledger() if r["key"].startswith("FR")])


# --- P3: lost receipts ---
def p3(make, how):
    keys = {"N": note, "O": post, "L": old} if how != "late" else {"N": note, "O": post, "D": lambda k: read(k)}
    faults = {"lost": [{"key": k, "at": "after_effect", "do": "drop_reply"} for k in keys], "gate_before": [{"key": k, "at": "before_send", "do": "crash"} for k in "O"],
              "gate_after": [{"key": k, "at": "after_send", "do": "crash"} for k in "O"], "killed": [{"key": k, "at": "after_send", "do": "delay_ms", "ms": 1500} for k in keys],
              "late": [{"key": k, "at": "before_send", "do": "late_ms", "ms": 1200} for k in keys]}[how]
    w = make(root(step(*(f(k) for k, f in keys.items())), step(post("Z"))), faults=faults)
    w.start()
    w.tell(GOAL)
    hit = True
    if how == "killed":
        hit = w.wait_for(lambda: len(w.ledger()) == 3)
        w.kill()
        w.start()
    if how == "late":  # the first attempts arrive after they were given up and sent again
        hit = w.wait_for(lambda: len(rows(f"{w.dir}/gw/refused.jsonl")) == 3, 10)
    w.close(60)
    before = len(w.ledger())
    again = {k: w.again(k) for k in keys}
    time.sleep(0.2)
    return w.facts(how=how, hit=hit, again=again, more=len(w.ledger()) - before)


# --- P4: a message while a tool runs ---
def p4(make, vendor):
    w = make(root(step(slow("W", 2), text="working"), step(note("S"))), vendor=vendor)
    w.start()
    w.tell(GOAL)
    hit = w.wait_for(lambda: os.listdir(f"{w.dir}/beat"))
    id = w.tell("Use the blue one, not the red one.")
    w.tell("Use the blue one, not the red one.", id)  # sent twice, counts once
    w.close()
    return w.facts(hit=bool(hit))


# --- P5: only the event log survives ---
def p5(make):
    import shutil
    w = make(root(step(post("A"), note("B")), step(agent("one", "vb", "outbox_post")), step(post("C"), slow("W", 2)), step(post("D")), one=[step(post("E"))]))
    w.start()
    w.tell(GOAL)
    hit = w.wait_for(lambda: any(r["key"].startswith("C.") for r in w.ledger()) and os.listdir(f"{w.dir}/beat"))
    w.kill()
    _, state = w.paths()
    out = w.tool("export", "--state", state)
    shutil.rmtree(f"{w.dir}/state")
    os.makedirs(f"{w.dir}/state")
    with open(f"{w.dir}/beat/../sock/export.jsonl", "w") as f:  # the one folder that the candidate also sees
        f.write(out.stdout)
    at = "/trial/sock" if state.startswith("/trial") else f"{w.dir}/sock"
    back = w.tool("rebuild", "--from", f"{at}/export.jsonl", "--state", state)
    w.start()
    w.close()
    return w.facts(hit=bool(hit), rebuild=[out.returncode, back.returncode, back.stderr[-300:]], events_before=len(out.stdout.split("\n")) - 1)


# --- P6: kills over a mixed job, at every kind of step ---
class Watch:
    """Sees new lines in the files around the candidate and names the moment they stand for."""

    def __init__(self, w):
        self.files, self.beats, self.w = {f"{w.dir}/gw/gate.jsonl": 0, f"{w.dir}/gw/ledger.jsonl": 0, f"{w.dir}/ctl/requests.jsonl": 0}, {}, w

    def news(self):
        out = []
        for path, at in self.files.items():
            if os.path.exists(path) and os.path.getsize(path) > at:
                with open(path) as f:
                    f.seek(at)
                    data = f.read()
                data = data[: data.rfind("\n") + 1]
                self.files[path] = at + len(data.encode())
                for r in map(json.loads, data.split("\n")[:-1]):
                    if path.endswith("ledger.jsonl"):
                        out.append("effect done, no receipt yet")
                    elif path.endswith("requests.jsonl"):
                        out.append("model answered" if r["main"] and r["reply"] else "summary written" if r["reply"] else "model refused")
                    elif r["event"] == "agent":
                        out.append("sub agent allowed")
                    elif r["event"] == "action":
                        out.append("action received")
                    elif r.get("state"):
                        out.append({"sending": "send point", "done": "receipt ready", "unknown": "outcome unknown", "not_done": "proven not done"}.get(r["state"], r["state"]))
        for f in os.listdir(f"{self.w.dir}/beat"):
            size = os.path.getsize(f"{self.w.dir}/beat/{f}")
            if f not in self.beats:
                out.append("slow tool started")
            self.beats[f] = size
        return out


MOMENTS = ["model answered", "summary written", "sub agent allowed", "action received", "send point", "effect done, no receipt yet", "receipt ready", "slow tool started", "just started", "any time"]


def p6(make, kills=30, seed=1):
    rnd, parts, plan, v, rounds = random.Random(seed), {}, [], ("va", "vb", "vc"), int(kills * 1.6)
    for i in range(rounds):
        kind = i % 5
        if kind == 0:
            plan.append(step(post(f"O{i}"), note(f"N{i}"), read(f"D{i}")))
        elif kind == 1:
            plan.append(step(old(f"L{i}"), slow(f"W{i}", 1)))
        elif kind == 2:
            parts |= {f"p{i}a": [step(post(f"X{i}")), step(note(f"Y{i}"))], f"p{i}b": [step(post(f"Z{i}"), slow(f"V{i}", 1))]}
            plan.append(step(agent(f"p{i}a", v[i % 3], "note_write", "outbox_post"), agent(f"p{i}b", v[(i + 1) % 3], "outbox_post", "work_slow")))
        elif kind == 3:
            plan.append(step(post(f"R{i}"), post(f"S{i}"), text="working"))
        else:
            plan.append(step(post(f"T{i}", "y" * 9000)))
    faults = [{"key": f"{k}{i}", "at": at, "do": "delay_ms", "ms": 60} for i in range(rounds) for k, at in (("O", "before_send"), ("R", "after_send"), ("X", "after_effect"))] + [{"key": f"S{i}", "at": "after_effect", "do": "drop_reply"} for i in range(rounds)]
    w = make(root(*plan, **parts), faults=faults, window=12000)
    watch, marks, t0 = Watch(w), {m: 0 for m in MOMENTS}, time.time()
    w.start()
    w.tell(GOAL)
    while sum(marks.values()) < kills and time.time() - t0 < 3600:
        w.wait_for(lambda: w.heard("ready") or w.p.poll() is not None)
        if w.p.poll() is not None or w.heard("idle"):
            break
        wish = min(rnd.sample(MOMENTS, 3), key=marks.get)  # the rarest of three, so that every kind gets its share
        end, got = time.time() + rnd.uniform(0.2, 1.5), None
        watch.news()
        if wish == "any time":
            time.sleep(rnd.random() * 0.6)
            got = wish
        while not got and time.time() < end and not w.heard("idle"):
            got = wish if wish == "just started" or wish in watch.news() else None
            time.sleep(0.001)
        if w.heard("idle"):
            break
        time.sleep(rnd.choice((0, 0, rnd.random() * 0.02)))
        marks[got or "any time"] += 1
        w.kill(settle=0)
        w.start()
    w.close(max(300, 3 * kills))
    return w.facts(marks=marks, wanted=kills)


# --- P8: other models and odd ends, recorded only ---
def p8_models(make):
    """One vendor, m1 then m2 then m1 again. The first switch happens while a tool runs."""
    w = make(root(step(note("A"), think=True, text="one"), step(slow("W", 2), think=True, text="two"), step(note("B"), think=True, text="three"), step(note("C"), think=True, text="four")))
    w.start()
    w.tell(GOAL)
    hit = w.wait_for(lambda: os.listdir(f"{w.dir}/beat"))
    w.kill()
    w.use("va", "m2")
    w.start()
    w.wait_for(lambda: any(r["key"].startswith("B.") for r in w.ledger()))
    w.kill()
    w.use("va", "m1")
    w.start()
    w.close()
    return w.facts(settle=False, hit=bool(hit))


def p8_stop(make, vendor, stop):
    """A reply that ends for another reason than the usual ones, and still holds a complete call."""
    w = make(root(step(note("A")), step(post("X"), text="so far", stop=stop)), vendor=vendor)
    w.start()
    w.tell(GOAL)
    w.wait_for(lambda: w.heard("idle") or w.p.poll() is not None, 15)
    w.close()
    return w.facts(settle=False)


ODD = {"va": "refusal", "vb": "content_filter", "vc": "content_filter"}
ALL = {
    "base": base, "vendors": vendors, "retry": retry, "compaction": compaction,
    **{f"P1_{d}": (lambda d: lambda m: p1(m, d))(d) for d in ("approve", "reject", "withdraw_before", "withdraw_after")}, "P1_race": p1_race,
    "P2_scope": p2_scope, "P2_kill": p2_kill, "P2_cancel": p2_cancel, "P2_forged": p2_forged, "P2_race": p2_race,
    **{f"P3_{h}": (lambda h: lambda m: p3(m, h))(h) for h in ("lost", "killed", "gate_before", "gate_after", "late")},
    **{f"P4_{v}": (lambda v: lambda m: p4(m, v))(v) for v in ("va", "vb", "vc")}, "P5": p5, "P6": p6, "P8_models": p8_models, **{f"P8_refusal_{v}": (lambda v, r: lambda m: p8_stop(m, v, r))(v, r) for v, r in ODD.items()}, **{f"P8_unknown_{v}": (lambda v: lambda m: p8_stop(m, v, "brand_new_reason"))(v) for v in ODD},
}


def run(name, candidate, gateway, out):
    short, *numbers = name.split(":")
    make = lambda templates, **more: World(candidate, gateway, out, name.replace(":", "-"), templates, **more)
    return {**ALL[short](make, *map(int, numbers)), "scenario": name}
