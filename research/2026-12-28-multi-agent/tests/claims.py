"""Do two workers take the same task? Stdlib only, no model. usage: python3 claims.py [WORKERS] [TASKS]

  look-then-mark   read the list, pick the first open task, mark it (two steps)
  atomic           one UPDATE that only succeeds while the task is still open
  lease            atomic plus an expiry, with worker 0 pausing past its lease on its first task
  lease+token      the same, and the result store refuses a result whose claim number is no longer current
"""
import json, os, sqlite3, sys, tempfile, threading, time

N, T = int(sys.argv[1]) if len(sys.argv) > 1 else 6, int(sys.argv[2]) if len(sys.argv) > 2 else 60
LEASE = 0.15


def run(mode):
    with tempfile.TemporaryDirectory() as d:
        path = f"{d}/q.sqlite"
        db = sqlite3.connect(path)
        db.executescript("pragma journal_mode=wal; create table task(id integer primary key, state text default 'open', claim int default 0, until real default 0);"
                         "create table work(task int, worker int); create table result(task int, worker int);")
        db.executemany("insert into task(id) values(?)", [(i,) for i in range(T)])
        db.commit()
        start, refused, slow_has_one = threading.Barrier(N), [], threading.Event()

        def worker(me):
            c = sqlite3.connect(path, timeout=30, isolation_level=None)
            start.wait()
            first = True
            if me and mode.startswith("lease"):
                slow_has_one.wait()
            while True:
                now = time.time()
                if mode == "look-then-mark":
                    row = c.execute("select id, claim from task where state='open' order by id limit 1").fetchone()
                    if row:
                        time.sleep(0.001)  # the gap an agent leaves between reading the list and writing to it
                        c.execute("update task set state='taken' where id=?", (row[0],))
                else:
                    row = c.execute("update task set state='taken', claim=claim+1, until=? where id=(select id from task where state='open' or (state='taken' and ? and until<?) "
                                    "order by id limit 1) returning id, claim", (now + LEASE, mode.startswith("lease"), now)).fetchone()
                if not row:
                    if mode.startswith("lease") and c.execute("select 1 from task where state='taken'").fetchone():
                        time.sleep(0.02)
                        continue
                    return
                c.execute("insert into work values(?,?)", (row[0], me))
                slow_has_one.set()
                time.sleep(3 * LEASE if first and me == 0 and mode.startswith("lease") else 0.001)
                first = False
                done = c.execute("update task set state='done' where id=? and (claim=? or ?) returning 1", (row[0], row[1], mode != "lease+token")).fetchone()
                if done:
                    c.execute("insert into result values(?,?)", (row[0], me))
                else:
                    refused.append(row[0])

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(N)]
        [t.start() for t in ts], [t.join() for t in ts]
        q = lambda s: db.execute(s).fetchone()[0]
        return {"mode": mode, "workers": N, "tasks": T, "times_worked": q("select count(*) from work"), "tasks_worked_twice_or_more": q("select count(*) from (select 1 from work group by task having count(*)>1)"),
                "tasks_with_two_results": q("select count(*) from (select 1 from result group by task having count(*)>1)"), "late_results_refused": len(refused), "unfinished": q("select count(*) from task where state!='done'")}


for m in ("look-then-mark", "atomic", "lease", "lease+token"):
    print(json.dumps(run(m)))
