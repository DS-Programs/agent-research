"""What each way of sharing files does when agents write at the same time. Stdlib + git, no model.

usage: python3 writers.py [WORKERS] [ROUNDS]
Every worker reads, waits for the others at a barrier (so the overlap is forced, not left to chance), then writes.
  shared     one folder, whole-file write, as an edit tool with no coordination does
  versioned  one folder, a write is refused when a file read earlier has changed; the worker re-reads and retries
  readset    like versioned, but refused when ANY file the worker had read has changed, not only the one it writes
  worktree   one git worktree per worker, merged one after another
work_gone = finished edits missing from the result, averaged per round; edits held back by a reported merge conflict are not counted.
refusals_or_conflicts = how often some worker or the merger was told. work_gone > 0 with 0 told is silent loss.
Cases: other-function = each worker edits its own function in one file; same-line = all edit one line;
rename = one worker renames a function while another adds a new caller of the old name in a different file.
"""
import json, os, random, re, shutil, subprocess, sys, tempfile, threading, time

N, ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 4, int(sys.argv[2]) if len(sys.argv) > 2 else 20
ENV = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}


def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], env=ENV, capture_output=True, text=True)


def read(p):
    with open(p) as f:
        return f.read()


def write(p, t):
    with open(p, "w") as f:
        f.write(t)


BASE = {"lib.py": "LIMIT = 0\n\n\n" + "\n\n".join(f"def f{i}():\n    # body of f{i}\n    x = {i}\n    return 0\n" for i in range(N)) + "\n\ndef price():\n    return 7\n",
        "app.py": "import lib\n\n\ndef total():\n    return lib.price()\n"}


def edits(case, i):
    """(file, function) pairs for worker i; each function maps old text to new text."""
    if case == "other-function":
        return [("lib.py", lambda t: t.replace(f"    x = {i}\n    return 0", f"    x = {i}\n    return {i + 1}"))]
    if case == "same-line":
        return [("lib.py", lambda t: re.sub(r"LIMIT = \d+", f"LIMIT = {i + 1}", t))]
    if i == 0:
        return [("lib.py", lambda t: t.replace("def price(", "def unit_price(")), ("app.py", lambda t: t.replace("lib.price(", "lib.unit_price("))]
    if i == 1:
        return [("report.py", lambda t, lib=BASE["lib.py"]: f"import lib\n\n\ndef report():\n    return lib.{'unit_price' if 'unit_price' in lib else 'price'}() * 2\n")]
    return []


def outcome(case, root):
    """Which finished work survived, and does the result run?"""
    lib = read(f"{root}/lib.py")
    if case == "other-function":
        kept = sum(f"return {i + 1}\n" in lib for i in range(N))
        want = N
    elif case == "same-line":
        kept, want = 1, N  # one line can hold one value; what matters is whether the other writers were told
    else:
        kept, want = ("unit_price" in lib) + os.path.exists(f"{root}/report.py"), 2
    code = "import sys; sys.path.insert(0,'.'); import app; app.total()\nimport os\nif os.path.exists('report.py'):\n import report; report.report()"
    runs = subprocess.run([sys.executable, "-B", "-c", code], cwd=root, capture_output=True).returncode == 0
    return want - kept, runs


def fresh(tmp):
    root = f"{tmp}/repo"
    os.makedirs(root)
    for f, t in BASE.items():
        write(f"{root}/{f}", t)
    return root


def run(mode, case):
    with tempfile.TemporaryDirectory() as tmp:
        root = fresh(tmp)
        barrier, lock, told = threading.Barrier(N), threading.Lock(), [0] * N
        if mode == "worktree":
            git(root, "init", "-q", "-b", "main"), git(root, "add", "."), git(root, "commit", "-qm", "base")

        def worker(i):
            for k in range(2):
                todo = edits(case, i)[k:k + 1]
                if mode == "worktree":
                    tree = f"{tmp}/w{i}"
                    if k == 0:
                        with lock:
                            git(root, "worktree", "add", "-q", "-b", f"w{i}", tree)
                    barrier.wait()
                    for f, fn in todo:
                        p = f"{tree}/{f}"
                        write(p, fn(read(p) if os.path.exists(p) else ""))
                    continue
                seen = [(f, fn, read(f"{root}/{f}") if os.path.exists(f"{root}/{f}") else "") for f, fn in todo]
                read_before = {f: read(f"{root}/{f}") for f in BASE}
                barrier.wait()
                time.sleep(random.random() / 100)  # who writes first is up to chance
                for f, fn, old in seen:
                    p = f"{root}/{f}"
                    if mode == "shared":
                        write(p, fn(old))
                        continue
                    if mode == "readset":
                        while True:
                            with lock:
                                now = {g: read(f"{root}/{g}") for g in BASE}
                                if now == read_before:
                                    cur = read(p) if os.path.exists(p) else ""
                                    write(p, fn(cur, now["lib.py"]) if f == "report.py" else fn(cur))
                                    break
                            told[i] += 1
                            read_before = now
                        continue
                    while True:
                        with lock:
                            now = read(p) if os.path.exists(p) else ""
                            if now == old:
                                write(p, fn(old))
                                break
                        told[i] += 1  # refused: the worker is told and starts again from the current text
                        old = now

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(N)]
        [t.start() for t in ts], [t.join() for t in ts]
        noticed = sum(told)
        if mode == "worktree":
            for i in range(N):
                git(f"{tmp}/w{i}", "add", "-A"), git(f"{tmp}/w{i}", "commit", "-qm", f"w{i}")
                if git(root, "merge", "-q", "--no-edit", f"w{i}").returncode:
                    noticed += 1
                    git(root, "merge", "--abort")
        lost, runs = outcome(case, root)
        return {"lost": max(0, lost - (noticed if mode == "worktree" else 0)), "noticed": noticed, "runs": runs}


for case in ("other-function", "same-line", "rename"):
    for mode in ("shared", "versioned", "readset", "worktree"):
        rs = [run(mode, case) for _ in range(ROUNDS)]
        print(json.dumps({"case": case, "mode": mode, "workers": N, "rounds": ROUNDS, "work_gone": sum(r["lost"] for r in rs) / ROUNDS,
                          "refusals_or_conflicts": sum(r["noticed"] for r in rs) / ROUNDS, "rounds_result_runs": sum(r["runs"] for r in rs)}))
