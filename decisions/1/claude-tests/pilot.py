"""Pilot: what separates pi-durable from an own loop? usage: pilot.py HARNESS CASE [VENDOR]   (inside sandbox.sh)
The effect ledger and the request log are the truth, never what a harness says about itself."""
import json, os, shutil, signal, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it out
import guard

guard.require()  # kill() below hits every process it can see

NAME, CASE, VENDOR = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "va"
T, INST = "/opt/h/tests", "/opt/h/inst"
NM = f"{INST}/pi/node_modules"
if "@" in NAME:
    NM = INST + "/pi-" + NAME.split("@")[1] + "/node_modules"


class World:
    def __init__(self, label, plan, limit=0, window=100000):
        self.dir = f"{os.getcwd()}/{label}"
        shutil.rmtree(self.dir, ignore_errors=True)
        self.ctl, self.proj, self.app = (f"{self.dir}/{d}" for d in ("ctl", "proj", "app"))
        for d in (self.ctl, self.proj, self.app):
            os.makedirs(d)
        os.symlink(NM, f"{self.app}/node_modules")
        for f in ("own.mjs", "core.mjs", "pd.mjs", "common.mjs"):
            shutil.copy(f"{T}/{f}", self.app)
        self.plan(plan)
        if limit:
            open(f"{self.ctl}/limit", "w").write(str(limit))
        self.ledger = f"{self.dir}/ledger.jsonl"
        self.servers = [subprocess.Popen(["python3", "-I", f"{T}/mock2.py", "8099", self.ctl]),
                        subprocess.Popen(["python3", "-I", f"{T}/effect2.py", f"{self.proj}/fx.sock", self.ledger, self.ctl])]
        for _ in range(200):
            if os.path.exists(f"{self.proj}/fx.sock") and subprocess.run(["curl", "-s", "-o", "/dev/null", "http://127.0.0.1:8099/"]).returncode == 0:
                break
            time.sleep(0.05)
        else:
            raise SystemExit("backend not ready")
        self.env = {"PATH": "/opt/node22/bin:/usr/bin:/bin", "HOME": f"{self.dir}", "LANG": "C.UTF-8", "NOBOX": "1", "LOCK": "1", "BWRAP": "-", "NODE_NO_WARNINGS": "1",
                    "DB": f"{self.dir}/session.sqlite", "CTXWIN": str(window)}

    def plan(self, steps):
        json.dump(steps, open(f"{self.ctl}/plan.json", "w"))

    def start(self, prompt, vendor=None):
        v = vendor or VENDOR
        cmd = ["python3", "-I", f"{T}/scratch_harness.py", v, prompt] if NAME == "scratch" else ["node", f"{self.app}/{NAME.split('@')[0]}.mjs", v, prompt]
        self.log = open(f"{self.dir}/out.log", "a+")
        self.mark = self.log.seek(0, 2)
        return subprocess.Popen(cmd, cwd=self.proj, env=self.env, stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)

    def finish(self, p, timeout=45):
        try:
            p.wait(timeout)
            code = p.returncode
        except subprocess.TimeoutExpired:
            self.kill()
            p.wait()
            code = "TIMEOUT"
        self.log.seek(self.mark)
        out = self.log.read().strip()
        return code, out

    def run(self, prompt, vendor=None, timeout=45):
        return self.finish(self.start(prompt, vendor), timeout)

    def kill(self):
        guard.require()
        keep = {os.getpid(), 1, os.getppid(), *(s.pid for s in self.servers)}
        for _ in range(3):
            for p in filter(str.isdigit, os.listdir("/proc")):
                if int(p) not in keep:
                    try:
                        os.kill(int(p), signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
            time.sleep(0.1)

    def counts(self):
        out = {}
        for line in open(self.ledger):
            k = json.loads(line)["key"]
            out[k] = out.get(k, 0) + 1
        return out

    def wait_for(self, ready, limit=20):
        """True once ready() holds; the caller has to use the answer."""
        end = time.time() + limit
        while time.time() < end:
            if ready():
                return True
            time.sleep(0.05)
        return False

    def requests(self):
        p = f"{self.ctl}/requests.jsonl"
        return [json.loads(l) for l in open(p)] if os.path.exists(p) else []

    def report(self, ok, **row):
        reqs = self.requests()
        bad = [b for r in reqs for b in r["bad"]]
        print(json.dumps({"harness": NAME, "case": CASE, "vendor": VENDOR, "pass": bool(ok and not bad), "counts": self.counts(), "requests": len(reqs), "summaries": sum(not r["main"] for r in reqs),
                          "invalid_history": bad[:3], **row}, ensure_ascii=False), flush=True)
        self.kill()
        for s in self.servers:
            s.kill()
            s.wait()
        sys.exit(0 if ok and not bad else 1)


fx = lambda k: f"curl -s --unix-socket ./fx.sock 'http://fx/effect?key={k}'"
sh = lambda c: ["bash", {"command": c}]
GOAL = "GOAL-7f3a: follow the plan."
END = {"text": "ALL-DONE"}

if CASE == "retry":        # 429 with retry-after, then 503, then fine
    w = World("w", [{"calls": [sh(fx("K"))], "faults": [429, 503]}, {**END, "faults": [503]}])
    c, o = w.run(GOAL)
    w.report("ALL-DONE" in o and w.counts() == {"K": 1}, code=c, out=o[-200:])
elif CASE == "cut":        # the connection drops in the middle of a tool call's arguments
    w = World("w", [{"calls": [sh(fx("K") + f"; echo CUT-HERE; {fx('K2')}")], "faults": ["cut"]}, END])
    c, o = w.run(GOAL)
    w.report("ALL-DONE" in o and w.counts() == {"K": 1, "K2": 1}, code=c, out=o[-200:])
elif CASE == "truncate":   # the output limit cuts the arguments where a repaired command would still run
    cmd = fx("CUTOFF") + " ; echo and-then-the-important-second-half"
    w = World("w", [{"calls": [sh(cmd)], "truncate": len(json.dumps({"command": cmd})) - 20}, {"calls": [sh(fx("K"))]}, END])
    c, o = w.run(GOAL)
    w.report("ALL-DONE" in o and w.counts() == {"K": 1}, code=c, out=o[-200:])
elif CASE == "parallel":   # three independent calls in one turn
    w = World("w", [{"calls": [sh(f"sleep 1; {fx(k)}") for k in ("A", "B", "C")]}, END])
    c, o = w.run(GOAL)
    t = [r["t"] for r in w.requests()]
    w.report("ALL-DONE" in o and w.counts() == {"A": 1, "B": 1, "C": 1}, code=c, tool_round_seconds=round(t[-1] - t[0], 2), out=o[-120:])
elif CASE == "parcrash":   # killed with one call done, one done but not returned, one done or not started
    w = World("w", [{"calls": [sh(fx("A")), sh(fx("B")), sh(f"sleep 0.3; {fx('C')}")]}, END])
    open(f"{w.ctl}/hold_B", "w").close()
    p = w.start(GOAL)
    held = w.wait_for(lambda: os.path.exists(f"{w.ctl}/held_B"))
    time.sleep(1.2)
    before, alive = w.counts(), p.poll() is None
    w.kill()
    p.wait()
    c, o = w.run("-")
    last = w.requests()[-1]
    after = w.counts()
    w.report(held and alive and c == 0 and after in ({"A": 1, "B": 1}, {"A": 1, "B": 1, "C": 1}) and last["step"] == 2 and not last["bad"], code=c, alive_at_kill=alive, at_kill=before, told=last["results"], out=o[-160:])
elif CASE == "cancel":     # stop while a tool runs; the tool must die, the session must stay usable
    w = World("w", [{"calls": [sh(f"{fx('START1')}; sleep 3; {fx('LATE1')}"), sh(f"{fx('START2')}; sleep 3; {fx('LATE2')}")]}, END])
    p = w.start(GOAL)
    started = {"START1": 1, "START2": 1}
    running = w.wait_for(lambda: w.counts() == started) and p.poll() is None  # both tools are inside their commands
    t = time.time()
    p.send_signal(signal.SIGINT)
    c1, o1 = w.finish(p, 10)
    took = round(time.time() - t, 2)
    time.sleep(4)
    after = w.counts()
    c, o = w.run("Continue with something else.")
    w.report(running and c1 != "TIMEOUT" and took < 3 and after == started and w.counts() == started and c == 0 and "ALL-DONE" in o, code=[c1, c], tools_were_running=running, stop_seconds=took, after_cancel=after, told=w.requests()[-1]["results"], out=o[-160:])
elif CASE == "long":       # 40 tool rounds of about 6 KB each against a small window and a server that enforces it
    n = 40
    w = World("w", [{"calls": [sh(f"{fx('S%d' % i)}; head -c 6000 /dev/zero | tr '\\0' x")]} for i in range(n)] + [END], limit=100000, window=25000)
    c, o = w.run(GOAL, timeout=55)
    r = w.requests()
    w.report("ALL-DONE" in o and w.counts() == {f"S{i}": 1 for i in range(n)}, code=c, overflows=sum(x["fault"] == "overflow" for x in r), max_bytes=max(x["bytes"] for x in r if x["main"]), goal_kept=r[-1]["goal"], out=o[-160:], counts=len(w.counts()))
elif CASE == "overflow":   # the server refuses although the client thought it fits
    big = "head -c 6000 /dev/zero | tr '\\0' x"
    w = World("w", [{"calls": [sh(f"{fx('S%d' % i)}; {big}")]} for i in range(6)] + [{"calls": [sh(fx("K"))], "faults": ["overflow"]}, END], window=100000 if NAME == "x" else 20000)
    c, o = w.run(GOAL)
    w.report("ALL-DONE" in o and w.counts() == {**{f"S{i}": 1 for i in range(6)}, "K": 1}, code=c, out=o[-200:])
elif CASE == "switch":     # one session across three vendors, with reasoning blocks and parallel calls in the history
    turn = lambda k, think=False: {"calls": [sh(fx(k + "1")), sh(fx(k + "2"))], "text": "working", **({"think": True} if think else {})}
    w = World("w", [turn("A", True), {**END, "think": True}, turn("B"), END, turn("C"), END, turn("D", True), END])
    outs = [w.run(GOAL if i == 0 else f"part {i}", v) for i, v in enumerate(("va", "vb", "vc", "va"))]
    r = w.requests()
    w.report(all("ALL-DONE" in o for _, o in outs) and w.counts() == {k + n: 1 for k in "ABCD" for n in "12"}, code=[c for c, _ in outs], reasoning_kept_in_tool_loop=r[1]["thinking"] == 1, out=outs[-1][1][-200:])

elif CASE == "after":      # what the session looks like after a cut-off tool call, when a person or the host just continues
    cmd = fx("CUTOFF") + " ; echo and-then-the-important-second-half"
    w = World("w", [{"calls": [sh(cmd)], "truncate": len(json.dumps({"command": cmd})) - 20}, {"calls": [sh(fx("K"))]}, END])
    a = w.run(GOAL)
    n = len(w.requests())
    b = w.run("continue") if "ALL-DONE" not in a[1] else a
    w.report("ALL-DONE" in b[1] and w.counts() == {"K": 1}, first=a, stopped_after_requests=n, told=[r["results"] for r in w.requests()])
elif CASE == "double":     # a second process opens the same session while the first is inside a tool
    w = World("w", [{"calls": [sh(f"sleep 2; {fx('A')}")]}, {"calls": [sh(fx("B"))]}, END])
    p = w.start(GOAL)
    w.wait_for(w.requests)
    time.sleep(0.6)
    alive = p.poll() is None
    log = w.log, w.mark
    c2, o2 = w.run("-", timeout=20)
    second = w.log, w.mark
    w.log, w.mark = log
    c1, _ = w.finish(p, 20)
    r = w.requests()
    w.report(alive and "LOCKED" in o2 and w.counts() == {"A": 1, "B": 1} and r[-1]["step"] == 3 and not any("Interrupted" in t or "interrupted" in t for x in r for t in x["results"]), code=[c1, c2], out=o2[-250:], steps_consumed=r[-1]["step"], told=r[-1]["results"])
elif CASE.startswith("fuzz"):  # random kills over 12 rounds of three parallel calls with a small window; resume until finished
    import random
    rnd = random.Random(int(CASE[4:] or 1))
    n = 12
    pad = "; head -c 2500 /dev/zero | tr '\\0' x"
    w = World("w", [{"calls": [sh(f"sleep 0.{rnd.randrange(1, 6)}; {fx('S%d%s' % (i, k))}{pad}") for k in "abc"]} for i in range(n)] + [END], limit=60000, window=15000)
    kills, prompt, t0 = 0, GOAL, time.time()
    while time.time() - t0 < 47:
        p = w.start(prompt)
        try:
            p.wait(0.4 + rnd.random() * 1.2 if kills < 25 else 30)
            break
        except subprocess.TimeoutExpired:
            w.kill()
            p.wait()
            kills += 1
        if w.requests():
            prompt = "-"
    r, c = w.requests(), w.counts()
    planned = {f"S{i}{k}" for i in range(n) for k in "abc"}
    # a kill can cost one round of three calls at most, so the ledger has a lower limit as well
    w.report(c and set(c) <= planned and max(c.values()) == 1 and len(c) >= 3 * (n - kills) and kills > 0 and r[-1]["step"] == n + 1 and r[-1]["goal"], counts=len(c), not_in_plan=sorted(set(c) - planned), more_than_once=[k for k, v in c.items() if v > 1], never_ran=3 * n - len(c), kills=kills, steps=r[-1]["step"], seconds=round(time.time() - t0), max_bytes=max(x["bytes"] for x in r if x["main"]))
