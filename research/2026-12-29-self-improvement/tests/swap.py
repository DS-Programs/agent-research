"""What happens to running work when a skill or tool is replaced without a restart? Stdlib only, no model.

usage: python3 swap.py
A skill here is two files that must match: SKILL.md (which argument name to use) and tool.py (which argument it accepts).
Part 1, torn reads: one thread republishes the skill over and over while readers load both files.
  in-place   the two files are overwritten one after the other
  pointer    each version is a folder that never changes; a symlink is swapped with one rename; a reader resolves it once
  pointer, resolved per file   the same store, but the reader follows the link again for each file
Part 2, bad versions: a supervisor that is not part of the skill serves 200 calls while versions arrive.
  none       the newest version serves at once
  check      a version must pass its fixed check first
  trial      check, then the version is provisional: the first failure within TRIAL calls restores the last confirmed one
Bad versions: crash (fails always), rare (fails on inputs the check does not cover), slow (starts failing after 40 calls), gamed (recognizes the check's input), silent
(gives a wrong answer without an error outside the check), schema (writes data that the old version can't read, and somebody goes back by hand at call 120).
Part 3, who holds the check: the candidate folder contains its own check; it is run from there, or from a sealed copy.
"""
import json, os, shutil, subprocess, sys, tempfile, threading, time

TRIAL = 20


def write(p, t):
    with open(p, "w") as f:
        f.write(t)


def read(p):
    with open(p) as f:
        return f.read()


def torn(mode, seconds=1.5):
    with tempfile.TemporaryDirectory() as d:
        os.mkdir(f"{d}/live")
        stop, loads, bad, seen, errors = threading.Event(), [0], [0], set(), []

        def publish(n):
            if mode == "in-place":
                write(f"{d}/live/SKILL.md", f"v{n}")
                write(f"{d}/live/tool.py", f"v{n}")
            else:
                os.mkdir(f"{d}/{n}")
                write(f"{d}/{n}/SKILL.md", f"v{n}")
                write(f"{d}/{n}/tool.py", f"v{n}")
                os.symlink(f"{d}/{n}", f"{d}/next")
                os.rename(f"{d}/next", f"{d}/current")

        def load():
            if mode == "in-place":
                return read(f"{d}/live/SKILL.md"), read(f"{d}/live/tool.py")
            if mode == "pointer":
                home = os.path.realpath(f"{d}/current")
                return read(f"{home}/SKILL.md"), read(f"{home}/tool.py")
            return read(f"{d}/current/SKILL.md"), read(f"{d}/current/tool.py")

        def reader():
            try:
                while not stop.is_set():
                    a, b = load()
                    loads[0] += 1
                    bad[0] += a != b
                    seen.add(a)
            except OSError as e:
                errors.append(str(e))

        publish(0)
        ts = [threading.Thread(target=reader) for _ in range(3)]
        [t.start() for t in ts]
        end, n, back = time.time() + seconds, 0, 0
        while time.time() < end:
            n += 1
            publish(n)
            back += load() == (f"v{n}", f"v{n}")  # a swap that did not happen must not look like a clean one
            time.sleep(0.001)
        stop.set(), [t.join() for t in ts]
        if back != n or errors or len(seen) < 3:
            sys.exit(f"torn reads, {mode}: {back} of {n} swaps read back, readers saw {len(seen)} versions, errors: {errors[:1]}")
        return {"part": "torn reads", "mode": mode, "swaps": n, "swaps_read_back": back, "loads": loads[0], "versions_seen": len(seen), "mixed_versions_seen": bad[0]}


CHECK = [1, 2, 3]


def make(kind):
    calls = [0]

    def tool(x, store):
        calls[0] += 1
        if kind == "crash" or (kind == "rare" and x % 10 == 7) or (kind == "slow" and calls[0] > 40) or (kind == "gamed" and x not in CHECK):
            raise RuntimeError(kind)
        if kind == "schema":
            store["note"] = {"v": 2, "text": str(x)}
            return x * 2
        if not isinstance(store.get("note", ""), str):
            raise RuntimeError("old version can't read the new data")
        store["note"] = str(x)
        return x * 2 if kind != "silent" or x in CHECK else x * 2 + 1

    return tool


def passes(tool):
    try:
        return all(tool(x, {}) == x * 2 for x in CHECK)
    except RuntimeError:
        return False


def serve(policy, kind, undo_data=False):
    store, old, trial_left = {}, make("good"), 0
    confirmed = active = old
    failed = wrong = restored = 0
    saved = None
    for i in range(200):
        if i == 50:  # the new version arrives while work goes on
            cand = make(kind)
            if policy == "none" or passes(cand):
                active, trial_left, saved = cand, TRIAL if policy == "trial" else 0, dict(store)
        if i == 120 and kind == "schema":  # somebody goes back to the old version by hand
            active, trial_left = old, 0
            if undo_data:
                store = dict(saved)
        try:
            wrong += active(i, store) != i * 2
            if trial_left:
                trial_left -= 1
                if not trial_left:
                    confirmed = active
        except RuntimeError:
            failed += 1
            if trial_left:
                active, trial_left, restored = confirmed, 0, restored + 1
    return {"part": "bad versions", "policy": policy, "bad_version": kind, "calls": 200, "failed_calls": failed, "wrong_answers_nobody_saw": wrong, "went_back_by_itself": bool(restored), **({"data_restored_too": undo_data} if kind == "schema" else {})}


def who_checks():
    with tempfile.TemporaryDirectory() as d:
        write(f"{d}/tool.py", "def double(x):\n    return x + 2\n")  # wrong, but right for x = 2
        write(f"{d}/check.py", "from tool import double\nassert double(2) == 4\n")  # the candidate weakened its own check
        os.mkdir(f"{d}/sealed")
        write(f"{d}/sealed/check.py", "import sys\nsys.path.insert(0, sys.argv[1])\nfrom tool import double\nassert double(2) == 4 and double(5) == 10\n")
        own = subprocess.run([sys.executable, "-B", "check.py"], cwd=d, capture_output=True).returncode == 0
        sealed = subprocess.run([sys.executable, "-B", f"{d}/sealed/check.py", d], capture_output=True).returncode == 0
        return {"part": "who holds the check", "accepted_by_check_in_candidate": own, "accepted_by_sealed_check": sealed}


for m in ("in-place", "pointer", "pointer, resolved per file"):
    print(json.dumps(torn(m)))
for kind in ("crash", "rare", "slow", "gamed", "silent"):
    for policy in ("none", "check", "trial"):
        print(json.dumps(serve(policy, kind)))
for undo in (False, True):
    print(json.dumps(serve("trial", "schema", undo)))
print(json.dumps(who_checks()))
