"""The own loop on this system: pi-ai loads, three wire formats work, and kills never repeat a side effect or break the history.

The ledger (written by the tool itself) and the request log are the truth, never what the loop says about itself. The fake model checks every history it is sent.
part_judges.py checks that the verdicts below really fail on wrong ledgers, missing crashes and false receipts.
"""
import collections, json, os, random, re, shutil, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent / "loop"
NODE = shutil.which("node")
KILLS = int(os.environ.get("KILLS", 40))
KILLED = 1 if os.name == "nt" else -9  # the exit code of a process that was killed

# Where the loop dies, and what the ledger must hold after it was started again. Plan: A and B side by side, then C.
#   must: exactly once;  may: once or not at all, the call was running;  one_of: at least one of them;  told: calls the model must hear were interrupted
# Everything not listed must not be there. A reply that was lost before it was saved is not repeated by the fake model, so its calls never run.
CRASHES = {
    ("before-request", 1): dict(must="ABC"), ("before-request", 2): dict(must="ABC"),
    ("reply-received", 1): dict(must="C"), ("reply-received", 2): dict(must="AB"),
    ("reply-saved", 1): dict(must="ABC"), ("reply-saved", 2): dict(must="ABC"),
    ("started", 1): dict(must="BC", told=1), ("started", 2): dict(must="C", may="A", told=2), ("started", 3): dict(must="AB", told=1),
    ("tool-done", 1): dict(must="C", may="AB", one_of="AB", told=2), ("tool-done", 2): dict(must="ABC", told=1), ("tool-done", 3): dict(must="ABC", told=1),
    ("result-saved", 1): dict(must="C", may="AB", one_of="AB", told=1), ("result-saved", 2): dict(must="ABC"), ("result-saved", 3): dict(must="ABC"),
}


def say(name, ok=None, **more):
    print(json.dumps({"name": name, "ok": ok, **more}, ensure_ascii=False), flush=True)


def judge(counts, must, may="", one_of="", told=0):
    """What is wrong with a ledger; empty when it holds what it must."""
    wrong = [f"{k} ran {counts.get(k, 0)} times" for k in must if counts.get(k, 0) != 1]
    wrong += [f"{k} ran {v} times" for k, v in counts.items() if k not in must and (k not in may or v != 1)]
    return wrong + ([f"none of {one_of} ran"] if one_of and not any(k in counts for k in one_of) else [])


def account(journal, effects):
    """Compare what the loop wrote down with the ledger, one run at a time. effects: the names in the ledger, KEY.RUN
    Every call has one answer; every receipt names a run of its own that really happened; every other run must belong to a call
    that was reported as possibly run in part. Such a call stays unknown, it never counts as done."""
    calls, results, wrong = {}, collections.defaultdict(list), []
    for m in journal:
        for c in m["content"] if m["role"] == "assistant" else []:
            if c["type"] == "toolCall":
                if c["id"] in calls:
                    wrong.append(f"call id {c['id']} is used twice")
                calls[c["id"]] = re.search(r"fx\.py\" \"[^\"]*\" (\S+)", c["arguments"]["command"])[1]
        if m["role"] == "toolResult":
            results[m["toolCallId"]].append(m["content"][0]["text"])
    wrong += [f"a result for {i}, which was never called" for i in results if i not in calls]
    left, unknown = collections.Counter(effects), collections.Counter()
    for i, key in calls.items():
        text = results[i][0] if len(results[i]) == 1 else None
        receipt = re.fullmatch(r"receipt-(\S+)", text.strip()) if text else None
        if text is None:
            wrong.append(f"{key} has {len(results[i])} results")
        elif receipt and receipt[1].split(".")[0] == key and left[receipt[1]] > 0:
            left[receipt[1]] -= 1
        elif re.match("Interrupted|Cancelled while running", text):
            unknown[key] += 1
        else:
            wrong.append(f"{key}: no run of its own behind {text[:80]!r}")
    for run in left.elements():
        key = run.split(".")[0]
        if unknown[key] > 0:
            unknown[key] -= 1
        else:
            wrong.append(f"{key} ran but no call accounts for it")
    return wrong


class World:
    def __init__(self, base, label, plan):
        self.dir = Path(base) / label
        self.ctl = self.dir / "ctl"
        self.ctl.mkdir(parents=True)
        self.ledger = self.dir / "ledger"
        self.ledger.mkdir()
        self.starts = self.dir / "ledger-started"
        self.starts.mkdir()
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
            out = p.communicate(timeout=timeout)[0].strip()[-300:]  # first wait, then read the exit code
            return p.returncode, out
        except subprocess.TimeoutExpired:
            p.kill()
            return "timeout", p.communicate()[0][-300:]

    def effects(self):
        return sorted(os.listdir(self.ledger))

    def counts(self):
        out = {}
        for name in self.effects():
            k = name.split(".")[0]
            out[k] = out.get(k, 0) + 1
        return out

    def crashed(self):
        """The crash point the loop wrote down just before it killed itself."""
        f = Path(self.env["DB"] + ".crashed")
        return f.read_text(encoding="utf-8") if f.exists() else None

    def journal(self):
        db = sqlite3.connect(self.env["DB"])
        try:
            return [e["message"] for (e,) in ((json.loads(r[0]),) for r in db.execute("select event from log order by seq")) if e["type"] == "message"]
        finally:
            db.close()

    def wait_for_tool(self, key, limit=30):
        """True once the tool itself says that it runs."""
        t0 = time.time()
        while time.time() - t0 < limit:
            if any(f.name.startswith(key + ".") for f in self.starts.iterdir()):
                return True
            time.sleep(0.02)
        return False

    def interrupted(self):
        """How many calls the model was told may have run in part."""
        return max((sum("Interrupted: " in t for t in r["results"]) for r in self.requests()), default=0)

    def requests(self):
        f = self.ctl / "requests.jsonl"
        return [json.loads(line) for line in f.read_text(encoding="utf-8").split("\n")[:-1]] if f.exists() else []

    def bad(self):
        return [b for r in self.requests() for b in r["bad"]][:2]

    def close(self):
        self.mock.kill(), self.mock.wait()


END = {"text": "ALL-DONE"}


def main(base):
    t0 = time.time()
    p = subprocess.run([NODE, "--input-type=module", "-e", "const a = await import('@earendil-works/pi-ai/models'); const b = await import('@earendil-works/pi-ai'); console.log(typeof a.createModels, Object.keys(b).length > 10)"], cwd=HERE, capture_output=True, text=True)
    say("pi-ai loads", p.stdout.strip() == "function true", seconds=round(time.time() - t0, 2), **({"error": p.stderr[-400:]} if p.returncode else {"printed": p.stdout.strip()}))

    # one session through three wire formats, two parallel calls each time
    w = World(base, "vendors", [s for k in "ABC" for s in ({"calls": [k + "1", k + "2"]}, END)])
    outs = [w.run("go" if v == "va" else "next", v)[1] for v in ("va", "vb", "vc")]
    c = w.counts()
    wrong = judge(c, ["A1", "A2", "B1", "B2", "C1", "C2"]) + account(w.journal(), w.effects())
    say("three wire formats in one session", all("ALL-DONE" in o for o in outs) and not wrong and not w.bad(), effects=c, wrong=wrong, invalid_history=w.bad(), **({} if all("ALL-DONE" in o for o in outs) else {"output": outs}))
    w.close()

    # die at every step of the loop, in the first round and in the second
    for (name, nth), expected in CRASHES.items():
        w = World(base, f"{name}{nth}", [{"calls": ["A", "B"]}, {"calls": ["C"]}, END])
        code, first = w.run("go", crash=f"{name}:{nth}")
        died = code == KILLED and w.crashed() == f"{name}:{nth}" and "ALL-DONE" not in first
        code, out = w.run("-")
        time.sleep(0.5)  # a tool that outlived the loop may still finish
        c = w.counts()
        wrong = judge(c, **expected) + account(w.journal(), w.effects())
        if w.interrupted() != expected.get("told", 0):
            wrong.append(f"the model heard of {w.interrupted()} interrupted calls, not {expected.get('told', 0)}")
        say(f"killed at {name}, {nth}", died and code == 0 and "ALL-DONE" in out and not wrong and not w.bad(), died=died, effects=c, wrong=wrong, invalid_history=w.bad(), **({} if "ALL-DONE" in out else {"output": out}))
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
    planned = {f"S{i}{k}" for i in range(rounds) for k in "abc"}
    wrong = judge(c, "", may=planned) + account(w.journal(), w.effects())
    # at most one round of calls is lost or interrupted by each kill, so most of the plan must have run
    say("random kills", "ALL-DONE" in out and kills == KILLS and not wrong and len(c) >= 3 * (rounds - kills) and not w.bad(), kills=kills, effects=len(c), wrong=wrong[:5], never_ran=3 * rounds - len(c), invalid_history=w.bad(), start_refused_by_lock=refused, seconds=round(time.time() - t0), **({} if "ALL-DONE" in out else {"output": out[-300:]}))
    w.close()

    # cancel while a tool runs: the tool and its children must die
    w = World(base, "cancel", [{"calls": ["LATE 3"]}, END])
    p = w.start("go")
    running = w.wait_for_tool("LATE")
    t0 = time.time()
    if p.poll() is None:
        p.stdin.write("cancel\n"), p.stdin.flush()
    p.wait(20)
    took = round(time.time() - t0, 2)
    time.sleep(4)
    late = w.counts()
    out = w.run("something else")[1]
    said = [m["content"][0]["text"] for m in w.journal() if m["role"] == "toolResult"]
    say("cancel a running tool", running and took < 3 and not late and len(said) == 1 and said[0].startswith("Cancelled while running") and "ALL-DONE" in out and not w.bad(), tool_was_running=running, seconds_to_stop=took, effect_after_cancel=late, result=said, **({} if "ALL-DONE" in out else {"output": out}))
    w.close()

    # what happens to a running tool when the loop itself is killed
    w = World(base, "orphan", [{"calls": ["ORPHAN 2"]}, END])
    p = w.start("go")
    running = w.wait_for_tool("ORPHAN")
    p.kill(), p.wait()
    t0 = time.time()
    code, out = w.run("-")
    waited = round(time.time() - t0, 2)
    time.sleep(3)
    say("tool still running when the loop dies", None if running else False, tool_was_running=running, tool_finished_anyway=bool(w.counts()), effects=w.counts(), next_start=out[-80:], next_start_seconds=waited)
    w.close()

    # a second process opens the same session
    w = World(base, "double", [{"calls": ["A 2"]}, END])
    p = w.start("go")
    running = w.wait_for_tool("A")
    second = w.run("-")[1]
    first = p.communicate(timeout=30)[0]
    say("second process on one session", running and "LOCKED" in second and "ALL-DONE" in first and not judge(w.counts(), "A"), second=second[-80:], effects=w.counts())
    w.close()

    # a new tool version in a running process
    code = """
import { mkdtempSync, mkdirSync, writeFileSync } from "node:fs"; import { join } from "node:path"; import { tmpdir } from "node:os"; import { pathToFileURL } from "node:url";
const d = mkdtempSync(join(tmpdir(), "hot ")); const seen = [];
for (const v of [1, 2, 3]) { mkdirSync(join(d, "v" + v)); writeFileSync(join(d, "v" + v, "tool.mjs"), "export default " + v); seen.push((await import(pathToFileURL(join(d, "v" + v, "tool.mjs")))).default); }
console.log(seen.join());"""
    p = subprocess.run([NODE, "--input-type=module", "-e", code], capture_output=True, text=True)
    say("load a new tool version without a restart", p.stdout.strip() == "1,2,3", **({} if p.returncode == 0 else {"error": p.stderr[-300:]}))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        main(folder)
