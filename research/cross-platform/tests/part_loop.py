"""The own loop on this system: pi-ai loads, three wire formats work, and kills never repeat a side effect or break the history.

The ledger and the request log are the truth, never what the loop says about itself. The fake model checks every history it is sent.
"""
import json, os, random, shutil, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent / "loop"
NODE = shutil.which("node")
KILLS = int(os.environ.get("KILLS", 40))


def say(name, ok=None, **more):
    print(json.dumps({"name": name, "ok": ok, **more}, ensure_ascii=False), flush=True)


class World:
    def __init__(self, base, label, plan):
        self.dir = Path(base) / label
        self.ctl = self.dir / "ctl"
        self.ctl.mkdir(parents=True)
        self.ledger = self.dir / "ledger"
        self.ledger.mkdir()
        (self.ctl / "plan.json").write_text(json.dumps([self.step(s) for s in plan]), encoding="utf-8")
        self.mock = subprocess.Popen([sys.executable, str(HERE / "mock.py"), str(self.ctl)], stdout=subprocess.PIPE, text=True)
        port = self.mock.stdout.readline().strip()
        self.env = {**os.environ, "LLM_PORT": port, "DB": str(self.dir / "session.sqlite"), "NODE_NO_WARNINGS": "1", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}

    def step(self, s):
        cmd = lambda c: '"{}" "{}" "{}" {}'.format(sys.executable, HERE / "fx.py", self.ledger, c)
        return {**s, "calls": [["bash", {"command": cmd(c)}] for c in s["calls"]]} if "calls" in s else s

    def start(self, prompt, vendor="va", crash=""):
        return subprocess.Popen([NODE, str(HERE / "own.mjs"), vendor, prompt], cwd=self.dir, env={**self.env, "CRASH": crash}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")

    def run(self, prompt, vendor="va", crash="", timeout=40):
        p = self.start(prompt, vendor, crash)
        try:
            return p.returncode, p.communicate(timeout=timeout)[0].strip()[-300:]
        except subprocess.TimeoutExpired:
            p.kill()
            return "timeout", p.communicate()[0][-300:]

    def counts(self):
        out = {}
        for name in sorted(os.listdir(self.ledger)):
            k = name.split(".")[0]
            out[k] = out.get(k, 0) + 1
        return out

    def requests(self):
        f = self.ctl / "requests.jsonl"
        return [json.loads(line) for line in f.read_text(encoding="utf-8").split("\n")[:-1]] if f.exists() else []

    def bad(self):
        return [b for r in self.requests() for b in r["bad"]][:2]

    def close(self):
        self.mock.kill(), self.mock.wait()


END = {"text": "ALL-DONE"}

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as base:
    t0 = time.time()
    p = subprocess.run([NODE, "--input-type=module", "-e", "const a = await import('@earendil-works/pi-ai/models'); const b = await import('@earendil-works/pi-ai'); console.log(typeof a.createModels, Object.keys(b).length > 10)"], cwd=HERE, capture_output=True, text=True)
    say("pi-ai loads", p.stdout.strip() == "function true", seconds=round(time.time() - t0, 2), **({"error": p.stderr[-400:]} if p.returncode else {"printed": p.stdout.strip()}))

    # one session through three wire formats, two parallel calls each time
    w = World(base, "vendors", [s for k in "ABC" for s in ({"calls": [k + "1", k + "2"]}, END)])
    outs = [w.run("go" if v == "va" else "next", v)[1] for v in ("va", "vb", "vc")]
    c = w.counts()
    say("three wire formats in one session", all("ALL-DONE" in o for o in outs) and len(c) == 6 and set(c.values()) == {1} and not w.bad(), effects=c, invalid_history=w.bad(), **({} if all("ALL-DONE" in o for o in outs) else {"output": outs}))
    w.close()

    # die at every step of the loop, once in the first round and once in the second
    for name in ("before-request", "reply-received", "reply-saved", "started", "tool-done", "result-saved"):
        for nth in (1, 2):
            w = World(base, f"{name}{nth}", [{"calls": ["A", "B"]}, {"calls": ["C"]}, END])
            first = w.run("go", crash=f"{name}:{nth}")
            died = first[0] not in (0, "timeout") and "ALL-DONE" not in first[1]
            code, out = w.run("-")
            time.sleep(0.3)  # a tool that outlived the loop may still finish
            c = w.counts()
            say(f"killed at {name}, {nth}", died and "ALL-DONE" in out and all(v == 1 for v in c.values()) and not w.bad(), died=died, effects=c, never_ran=sorted(set("ABC") - set(c)), invalid_history=w.bad(), **({} if "ALL-DONE" in out else {"output": out}))
            w.close()

    # random kills from outside while three tools run side by side; go on until the plan is finished
    rnd = random.Random(7)
    rounds = KILLS * 2
    w = World(base, "random", [{"calls": [f"S{i}{k} 0.{rnd.randrange(0, 4)}" for k in "abc"]} for i in range(rounds)] + [END])
    kills, prompt, out, refused = 0, "go", "", 0
    t0 = time.time()
    while time.time() - t0 < 240:
        seen = len(w.requests())
        p = w.start(prompt)
        while kills < KILLS and p.poll() is None and len(w.requests()) == seen:
            time.sleep(0.02)
        try:
            out = p.communicate(timeout=rnd.random() * 0.6 if kills < KILLS else 100)[0]
            if "LOCKED" not in out:
                break
            refused += 1
            time.sleep(0.2)
        except subprocess.TimeoutExpired:
            p.kill(), p.wait()
            kills += 1
            prompt = "-"
    time.sleep(1)
    c = w.counts()
    say("random kills", "ALL-DONE" in out and kills == KILLS and max(c.values(), default=0) == 1 and not w.bad(), kills=kills, effects=len(c), more_than_once=[k for k, v in c.items() if v > 1], never_ran=3 * rounds - len(c), invalid_history=w.bad(), start_refused_by_lock=refused, seconds=round(time.time() - t0), **({} if "ALL-DONE" in out else {"output": out[-300:]}))
    w.close()

    # cancel while a tool runs: the tool and its children must die
    w = World(base, "cancel", [{"calls": ["LATE 3"]}, END])
    p = w.start("go")
    t0 = time.time()
    while not w.requests() and time.time() - t0 < 20:
        time.sleep(0.05)
    time.sleep(1)
    t0 = time.time()
    p.stdin.write("cancel\n"), p.stdin.flush()
    p.wait(20)
    took = round(time.time() - t0, 2)
    time.sleep(4)
    late = w.counts()
    out = w.run("something else")[1]
    say("cancel a running tool", not late and "ALL-DONE" in out and not w.bad(), seconds_to_stop=took, effect_after_cancel=late, **({} if "ALL-DONE" in out else {"output": out}))
    w.close()

    # what happens to a running tool when the loop itself is killed
    w = World(base, "orphan", [{"calls": ["ORPHAN 2"]}, END])
    p = w.start("go")
    t0 = time.time()
    while not w.requests() and time.time() - t0 < 20:
        time.sleep(0.05)
    time.sleep(1)
    p.kill(), p.wait()
    t0 = time.time()
    code, out = w.run("-")
    waited = round(time.time() - t0, 2)
    time.sleep(3)
    say("tool still running when the loop dies", None, tool_finished_anyway=bool(w.counts()), effects=w.counts(), next_start=out[-80:], next_start_seconds=waited)
    w.close()

    # a second process opens the same session
    w = World(base, "double", [{"calls": ["A 2"]}, END])
    p = w.start("go")
    t0 = time.time()
    while not w.requests() and time.time() - t0 < 20:
        time.sleep(0.05)
    second = w.run("-")[1]
    first = p.communicate(timeout=30)[0]
    say("second process on one session", "LOCKED" in second and "ALL-DONE" in first and w.counts() == {"A": 1}, second=second[-80:], effects=w.counts())
    w.close()

    # a new tool version in a running process
    code = """
import { mkdtempSync, mkdirSync, writeFileSync } from "node:fs"; import { join } from "node:path"; import { tmpdir } from "node:os"; import { pathToFileURL } from "node:url";
const d = mkdtempSync(join(tmpdir(), "hot ")); const seen = [];
for (const v of [1, 2, 3]) { mkdirSync(join(d, "v" + v)); writeFileSync(join(d, "v" + v, "tool.mjs"), "export default " + v); seen.push((await import(pathToFileURL(join(d, "v" + v, "tool.mjs")))).default); }
console.log(seen.join());"""
    p = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True)
    say("load a new tool version without a restart", p.stdout.strip() == "1,2,3", **({} if p.returncode == 0 else {"error": p.stderr[-300:]}))
