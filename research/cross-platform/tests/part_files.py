"""Locks, crashes and replacing files. Real processes, no model."""
import json, os, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path

WRITER = """
import sqlite3, sys
db = sqlite3.connect(sys.argv[1], isolation_level=None)
db.execute("pragma journal_mode=wal"); db.execute("pragma synchronous=full")
db.execute("create table if not exists log(n integer primary key, t text)")
while True:
    cur = db.execute("insert into log(t) values(?)", ("x" * 3000,))
    print(cur.lastrowid, flush=True)
"""
HOLDER = """
import sqlite3, sys, time
db = sqlite3.connect(sys.argv[1], isolation_level=None); db.execute("begin exclusive"); print("held", flush=True); time.sleep(60)
"""


def say(name, ok=None, **more):
    print(json.dumps({"name": name, "ok": ok, **more}, ensure_ascii=False), flush=True)


def child(code, *args):
    return subprocess.Popen([sys.executable, "-c", code, *map(str, args)], stdout=subprocess.PIPE, text=True)


def take(path):
    db = sqlite3.connect(path, timeout=0, isolation_level=None)
    try:
        db.execute("begin exclusive")
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        db.close()


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
    d = Path(d)
    # 1. one process per session: the lock holds, and dies with its owner
    p = child(HOLDER, d / "lock")
    p.stdout.readline()
    refused = not take(d / "lock")
    p.kill(), p.wait()
    t0 = time.time()
    while not (free := take(d / "lock")) and time.time() - t0 < 10:
        time.sleep(0.02)
    say("session lock", refused and free, second_process_refused=refused, free_after_kill=free, seconds_until_free=round(time.time() - t0, 2))

    # 2. kill a writer 15 times: nothing it reported as saved may be missing
    lost = broken = saved = 0
    for i in range(15):
        p = child(WRITER, d / "log.sqlite")
        last = int(p.stdout.readline())
        time.sleep(0.02 * (i % 5))
        p.kill()
        for line in p.stdout.read().split("\n")[:-1]:
            last = int(line)
        p.wait()
        db = sqlite3.connect(d / "log.sqlite")
        broken += db.execute("pragma integrity_check").fetchone()[0] != "ok"
        top, n = db.execute("select max(n), count(*) from log").fetchone()
        db.close()
        lost += top < last or n != top
        saved = top
    say("kill a database writer", not lost and not broken, kills=15, rows=saved, times_a_saved_row_was_missing=lost, damaged=broken, note="process killed, power never cut")

    # 3. replace a file while somebody reads it
    a, b = d / "a", d / "b"
    a.write_text("old"), b.write_text("new")
    with open(a) as f:
        try:
            os.replace(b, a)
            result = "replaced, the reader keeps " + f.read()
        except OSError as e:
            result = f"refused: {type(e).__name__}"
    say("replace a file that is open", None, result=result)
    if b.exists():
        os.replace(b, a)
    say("replace a file that is closed", a.read_text() == "new")

    # 4. rename a folder while a file in it is open
    (d / "v1").mkdir(), (d / "v1" / "tool").write_text("1")
    with open(d / "v1" / "tool"):
        try:
            os.rename(d / "v1", d / "v2")
            result = "renamed"
        except OSError as e:
            result = f"refused: {type(e).__name__}"
    say("rename a folder with an open file", None, result=result)
