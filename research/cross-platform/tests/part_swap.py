"""Changing a tool version without a restart: which way of pointing at the current version works on every system? No model.

A version is a folder with two files that must match; it never changes after it is published. Three readers load both files all the time.
Every swap is read back, no reader may go back to an older version, and every reader must end on the last one.
  link       a symbolic link to the folder is replaced (the way used in the self-improvement tests)
  file       a small text file holds the name of the current folder and is replaced
  database   the name is one row in SQLite
"""
import errno, json, os, sqlite3, tempfile, threading, time
from pathlib import Path

SECONDS = 2
WINDOWS = os.name == "nt"


def say(name, ok=None, **more):
    print(json.dumps({"name": name, "ok": ok, **more}, ensure_ascii=False), flush=True)


def patient(f, limit=5):
    """Windows refuses to replace or open a file for a moment while another process uses it: try again.
    Only for its codes 5 (access denied, what replacing an open file gives), 32 and 33 (in use, locked). Python's open() there reports
    the same refusals as errno EACCES without such a code. Any other refusal is an error at once."""
    t0, again = time.monotonic(), 0
    while True:
        try:
            return f(), again
        except PermissionError as e:
            code = getattr(e, "winerror", None)
            busy = code in (5, 32, 33) or (WINDOWS and code is None and e.errno == errno.EACCES)
            if not busy or time.monotonic() - t0 > limit:
                raise
            again += 1
            time.sleep(0.001)


def trial(mode, d):
    stop, lock = threading.Event(), threading.Lock()
    s = {"loads": 0, "mixed": 0, "older": 0, "retries": 0, "seen": set(), "last": [], "errors": []}

    def folder(n):
        v = d / f"v{n}"
        v.mkdir()
        (v / "SKILL.md").write_text(str(n)), (v / "tool.py").write_text(str(n))

    db = sqlite3.connect(d / "db", isolation_level=None, timeout=10)
    db.execute("pragma journal_mode=wal"), db.execute("create table p(id integer primary key, v text)")

    def point(n):
        if mode == "link":
            os.symlink(d / f"v{n}", d / "next", target_is_directory=True)
            return patient(lambda: os.replace(d / "next", d / "current"))[1]
        if mode == "file":
            (d / "next").write_text(f"v{n}")
            return patient(lambda: os.replace(d / "next", d / "current"))[1]
        db.execute("insert or replace into p values(1, ?)", (f"v{n}",))
        return 0

    def load(c):
        """What a user of the current version gets: the text of both files."""
        if mode == "link":
            home, again = patient(lambda: Path(os.path.realpath(d / "current", strict=True)))
        elif mode == "file":
            text, again = patient(lambda: (d / "current").read_text())
            home = d / text
        else:
            home, again = d / c.execute("select v from p").fetchone()[0], 0
        return (home / "SKILL.md").read_text(), (home / "tool.py").read_text(), again

    def reader():
        try:
            c, before, more = sqlite3.connect(d / "db", timeout=10), 0, True
            while more:
                more = not stop.is_set()  # one last load after the writer stopped
                a, b, again = load(c)
                with lock:
                    s["loads"] += 1
                    s["mixed"] += a != b
                    s["older"] += int(a) < before
                    s["retries"] += again
                    s["seen"].add(int(a))
                before = int(a)
            c.close()
            with lock:
                s["last"].append(before)
        except Exception as e:
            with lock:
                s["errors"].append(f"{type(e).__name__}: {str(e)[:120]}")

    folder(0), point(0)
    ts = [threading.Thread(target=reader) for _ in range(3)]
    [t.start() for t in ts]
    n, confirmed, retries, t0, error = 0, 0, 0, time.monotonic(), None
    try:
        while time.monotonic() - t0 < SECONDS:
            folder(n + 1)
            retries += point(n + 1)
            n += 1
            confirmed += load(db)[:2] == (str(n), str(n))
            time.sleep(0.001)
    except OSError as e:
        error = f"{type(e).__name__}: {str(e)[:160]}"
    stop.set(), [t.join() for t in ts], db.close()
    fine = n > 0 and not error and not s["errors"] and not s["mixed"] and not s["older"] and confirmed == n and s["last"] == [n] * 3 and len(s["seen"]) > 2
    # the link is only information: it is known to need special rights on some Windows machines
    say(f"swap by {mode}", None if mode == "link" else fine, works=fine, swaps=n, swaps_read_back=confirmed, loads=s["loads"], versions_seen_by_readers=len(s["seen"]), last_version_seen=s["last"], mixed_versions=s["mixed"], went_back=s["older"], writer_retries=retries, reader_retries=s["retries"], writer_error=error, reader_errors=s["errors"][:1])


if __name__ == "__main__":
    for mode in ("link", "file", "database"):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            try:
                trial(mode, Path(d))
            except OSError as e:
                say(f"swap by {mode}", None if mode == "link" else False, works=False, error=f"{type(e).__name__}: {str(e)[:160]}")
