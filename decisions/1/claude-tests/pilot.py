"""Pilot: what separates pi-durable from an own loop? usage: pilot.py HARNESS CASE [VENDOR]   (inside sandbox.sh)
This file only runs the harness and collects facts; judge.py decides. The effect ledger and what the fake model sent
and received are the truth, never what a harness says about itself. The facts are appended to facts.jsonl."""
import json, os, re, shutil, signal, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it out
import guard, judge

guard.require()  # kill() below hits every process it can see

NAME, CASE, VENDOR = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "va"
if re.sub(r"\d+$", "", CASE) not in judge.CASES or VENDOR not in ("va", "vb", "vc"):
    raise SystemExit(f"unknown case or vendor: {CASE} {VENDOR}")
T, INST = "/opt/h/tests", "/opt/h/inst"
NM = f"{INST}/pi/node_modules"
if "@" in NAME:
    NM = INST + "/pi-" + NAME.split("@")[1] + "/node_modules"


class World:
    def __init__(self, label, plan, limit=0, window=100000, hold=""):
        self.dir = f"{os.getcwd()}/{label}"
        shutil.rmtree(self.dir, ignore_errors=True)
        self.ctl, self.proj, self.app = (f"{self.dir}/{d}" for d in ("ctl", "proj", "app"))
        for d in (self.ctl, self.proj, self.app):
            os.makedirs(d)
        os.symlink(NM, f"{self.app}/node_modules")
        for f in ("own.mjs", "core.mjs", "pd.mjs", "common.mjs"):
            shutil.copy(f"{T}/{f}", self.app)
        self.steps, self.runs, self.prompts, self.started = plan, [], [], 0
        self.plan(plan)
        if hold:
            open(f"{self.ctl}/hold_{hold}", "w").close()
        if limit:
            open(f"{self.ctl}/limit", "w").write(str(limit))
        self.ledger = f"{self.dir}/ledger.jsonl"
        self.servers = [subprocess.Popen(["python3", "-I", f"{T}/mock2.py", "8099", self.ctl, NAME.split("@")[0]]),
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
        with open(f"{self.ctl}/plan.tmp", "w") as f:
            json.dump(steps, f)
        os.replace(f"{self.ctl}/plan.tmp", f"{self.ctl}/plan.json")

    def start(self, prompt, vendor=None):
        if prompt != "-":
            sent = self.replies()
            for p in self.prompts:
                if not any(r["main"] for r in self.requests()):
                    p["maybe"] = True  # sent before, killed before the first request
            self.prompts.append({"text": prompt, "after": sent[-1]["n"] if sent else 0})
            with open(f"{self.ctl}/prompts.tmp", "w") as f:
                json.dump(self.prompts, f)
            os.replace(f"{self.ctl}/prompts.tmp", f"{self.ctl}/prompts.json")
        self.started += 1
        self.log = open(f"{self.dir}/out-{self.started}.log", "w+")
        return subprocess.Popen(["node", f"{self.app}/{NAME.split('@')[0]}.mjs", vendor or VENDOR, prompt], cwd=self.proj, env=self.env, stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)

    def finish(self, p, role, timeout=45, keep=True):
        """Wait first, then read the exit code. A run that has to be stopped here has failed: its code is TIMEOUT."""
        try:
            p.wait(timeout)
            code = p.returncode
        except subprocess.TimeoutExpired:
            self.kill()
            p.wait()
            code = "TIMEOUT"
        self.log.seek(0)
        sent = [r["text"] for r in self.replies() if r["main"] and r["delivered"] and r["text"]]
        run = {"role": role, "code": code, "out": self.log.read().strip(), "answer": sent[-1] if sent else ""}
        if keep:
            self.runs.append(run)
        return run

    def run(self, prompt, vendor=None, timeout=45, role=None):
        return self.finish(self.start(prompt, vendor), role or ("resume" if prompt == "-" else "normal"), timeout)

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

    def rows(self):
        return [json.loads(line)["key"] for line in open(self.ledger)] if os.path.exists(self.ledger) else []

    def counts(self):
        """Rows per planned effect, whatever reply they belong to."""
        out = {}
        for k in self.rows():
            out[k.split(".")[0]] = out.get(k.split(".")[0], 0) + 1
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

    def replies(self):
        p = f"{self.ctl}/replies.json"
        return json.load(open(p)) if os.path.exists(p) else []

    def settle(self):
        """After the end: one resume that must do nothing, then one more question that must show the whole history."""
        out = {}
        for name, prompt in (("resume", "-"), ("more", "One more question: what was the last answer?")):
            if name == "more":
                self.steps.append(END)
                self.plan(self.steps)
            asked, effects = sum(r["main"] for r in self.requests()), len(self.rows())
            run = self.finish(self.start(prompt), name, 30, keep=False)
            out[name] = {**run, "asked": sum(r["main"] for r in self.requests()) - asked, "effects": len(self.rows()) - effects}
        return out

    def report(self, show=(), **extra):
        settle = self.settle()
        facts = {"harness": NAME, "case": CASE, "vendor": VENDOR, "plan": self.steps, "runs": self.runs, "ledger": self.rows(), "requests": self.requests(), "replies": self.replies(), "settle": settle, **extra}
        with open("facts.jsonl", "a") as f:
            f.write(json.dumps(facts, ensure_ascii=False) + "\n")
        problems, seen = judge.verdict(facts)
        codes = [r["code"] for r in self.runs if r["role"] != "killed"]
        print(json.dumps({"harness": NAME, "case": CASE, "vendor": VENDOR, "pass": not problems, "problems": problems[:4], "exit_codes": codes, "out": self.runs[-1]["out"][-60:], "effects": len(facts["ledger"]), **seen,
                          **{k: extra[k] for k in show}}, ensure_ascii=False), flush=True)
        self.kill()
        for s in self.servers:
            s.kill()
            s.wait()
        sys.exit(1 if problems else 0)


def sh(*parts):
    """One shell call and what it prints: strings are run as they are, (command, output) pairs say what they print."""
    parts = [p if isinstance(p, tuple) else (p, "") for p in parts]
    return ["bash", {"command": "; ".join(c for c, _ in parts)}], "".join(o for _, o in parts)


def step(*calls, **more):
    return {"calls": [c for c, _ in calls], "outputs": [o for _, o in calls], **more}


fx = lambda k: (f"curl -s --unix-socket ./fx.sock 'http://fx/effect?key={k}.__R__'", f"receipt-{k}.__R__\n")
GOAL = f"{judge.GOAL}: follow the plan."
END = {"text": "ALL-DONE"}
big = lambda n: (f"head -c {n} /dev/zero | tr '\\0' x", "x" * n)

if CASE == "retry":        # 429 with retry-after, then 503, then fine
    w = World("w", [step(sh(fx("K")), faults=[429, 503]), {**END, "faults": [503]}])
    w.run(GOAL)
    w.report()
elif CASE == "cut":        # the connection drops in the middle of a tool call's arguments
    w = World("w", [step(sh(fx("K"), ("echo CUT-HERE", "CUT-HERE\n"), fx("K2")), faults=["cut"]), END])
    w.run(GOAL)
    w.report()
elif CASE == "truncate":   # the output limit cuts the arguments where a repaired command would still run
    w = World("w", [step(sh(fx("CUTOFF"), "echo and-then-the-important-second-half"), truncate_tail=20), step(sh(fx("K"))), END])
    w.run(GOAL)
    w.report()
elif CASE == "parallel":   # three independent calls in one turn
    w = World("w", [step(*(sh("sleep 1", fx(k)) for k in ("A", "B", "C"))), END])
    w.run(GOAL)
    t = [r["t"] for r in w.requests()]
    w.report(["round_seconds"], round_seconds=round(t[-1] - t[0], 2))
elif CASE == "lostreply":  # killed after the model answered and before the answer arrived; the model has to be asked again
    w = World("w", [step(sh(fx("A")), sh(fx("B")), faults=["hold"]), END])
    p = w.start(GOAL)
    issued = w.wait_for(w.replies)
    time.sleep(0.5)
    at_kill, alive = w.rows(), p.poll() is None
    w.kill()
    w.finish(p, "killed")
    w.run("-")
    w.report(issued=bool(issued), alive=alive, at_kill=at_kill)
elif CASE == "parcrash":   # killed with one call done, one done but not returned, one done or not started
    w = World("w", [step(sh(fx("A")), sh(fx("B")), sh("sleep 0.3", fx("C"))), END], hold="B")
    p = w.start(GOAL)
    held = w.wait_for(lambda: os.path.exists(f"{w.ctl}/held_B"))
    time.sleep(1.2)
    at_kill, alive = w.rows(), p.poll() is None
    w.kill()
    w.finish(p, "killed")
    w.run("-")
    w.report(["at_kill"], held=held, alive=alive, at_kill=at_kill)
elif CASE == "cancel":     # stop while a tool runs; the tool must die, the session must stay usable
    w = World("w", [step(*(sh(fx(f"START{i}"), "sleep 3", fx(f"LATE{i}")) for i in (1, 2))), END])
    p = w.start(GOAL)
    running = w.wait_for(lambda: w.counts() == {"START1": 1, "START2": 1}) and p.poll() is None  # both tools are inside their commands
    t = time.time()
    p.send_signal(signal.SIGINT)
    w.finish(p, "cancelled", 10)
    took = round(time.time() - t, 2)
    time.sleep(4)
    w.run("Continue with something else.")
    w.report(["stop_seconds"], running=running, stop_seconds=took)
elif CASE == "long":       # 40 tool rounds of about 6 KB each against a small window and a server that enforces it
    w = World("w", [step(sh(fx(f"S{i}"), big(6000))) for i in range(40)] + [END], limit=100000, window=25000)
    w.run(GOAL, timeout=55)
    r = w.requests()
    w.report(["over_limit", "max_bytes"], over_limit=sum(x["fault"] == "limit" for x in r), max_bytes=max(x["bytes"] for x in r if x["main"]))
elif CASE == "overflow":   # the server refuses although the client thought it fits
    w = World("w", [step(sh(fx(f"S{i}"), big(6000))) for i in range(6)] + [step(sh(fx("K")), faults=["overflow"]), END], window=20000)
    w.run(GOAL)
    w.report()
elif CASE == "switch":     # one session across three vendors, with reasoning blocks and parallel calls in the history
    turn = lambda k, **more: step(sh(fx(k + "1")), sh(fx(k + "2")), text="working", **more)
    w = World("w", [turn("A", think=True), {**END, "think": True}, turn("B"), END, turn("C"), END, turn("D", think=True), END])
    for i, v in enumerate(("va", "vb", "vc", "va")):
        w.run(GOAL if i == 0 else f"part {i}", v)
    w.report()
elif CASE == "double":     # a second process opens the same session while the first is inside a tool
    w = World("w", [step(sh(fx("A"), "sleep 3")), step(sh(fx("B"))), END])
    p = w.start(GOAL)
    inside = w.wait_for(lambda: w.counts() == {"A": 1})
    first, asked = w.log, len(w.requests())
    w.run("-", timeout=20, role="refused")
    alive, second_asked = inside and p.poll() is None, len(w.requests()) - asked
    w.log = first
    w.finish(p, "normal", 20)
    w.report(alive=alive, second_asked=second_asked)
else:                      # fuzz: random kills over 12 rounds of three parallel calls with a small window; resume until finished
    import random
    rnd = random.Random(int(CASE[4:] or 1))
    # the second sleep leaves time for a kill after the effect and before its receipt is back
    w = World("w", [step(*(sh(f"sleep 0.{rnd.randrange(1, 4)}", fx(f"S{i}{k}"), big(2500), f"sleep 0.{rnd.randrange(1, 4)}") for k in "abc")) for i in range(12)] + [END], limit=60000, window=15000)
    kills, prompt, t0 = [], GOAL, time.time()
    while time.time() - t0 < 90:
        p = w.start(prompt)
        try:
            p.wait(0.4 + rnd.random() * 1.2 if len(kills) < 25 else 30)
            w.finish(p, "resume" if prompt == "-" else "normal")
            break
        except subprocess.TimeoutExpired:
            w.kill()
            w.finish(p, "killed")
            kills.append({"reply": len(w.replies()), "ledger": len(w.rows())})  # everything is dead now; what comes later belongs to the next segment
        if any(r["main"] for r in w.requests()):
            prompt = "-"
    w.report(["seconds", "kill_count"], kills=kills, kill_count=len(kills), seconds=round(time.time() - t0))
