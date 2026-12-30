"""T6 kill, T7 concurrent writers, T9 hand-over, and the size limit of the always-loaded block (G4).
Usage: python3 t6_9.py FIXDIR WORKDIR"""
import json, multiprocessing as mp, os, random, shutil, signal, sqlite3, sys, time
from ledger import Ledger
from t1_rules import extractor

fx, work = sys.argv[1:3]
shutil.rmtree(work, ignore_errors=True); os.makedirs(work)
events = [json.loads(l) for l in open(f"{fx}/events.jsonl")]
full = extractor(100)


def writer(path, tag, count, ack):
    s = Ledger(path, full)
    with open(ack, "a") as f:
        for i in range(count):
            s.append({"id": f"{tag}-{i}", "day": 1, "session": 1, "project": "p", "channel": "user", "text": f"Deploy {tag}-{i} with the command ship-{tag}{i}."})
            f.write(f"{tag}-{i}\n"); f.flush()


def notes_writer(path, tag, count, ack):
    """What a naive edit tool does: read the whole file, change it, write it back."""
    with open(ack, "a") as f:
        for i in range(count):
            text = open(path).read()
            open(path, "w").write(text + f"- {tag}-{i}\n")
            f.write(f"{tag}-{i}\n"); f.flush()


def notes_locked(path, tag, count, ack):
    """The careful version: lock, write a temporary file, flush, rename."""
    import fcntl
    with open(ack, "a") as f:
        for i in range(count):
            with open(path + ".lock", "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                text = open(path).read()
                with open(path + ".tmp", "w") as t: t.write(text + f"- {tag}-{i}\n"); t.flush(); os.fsync(t.fileno())
                os.replace(path + ".tmp", path)
            f.write(f"{tag}-{i}\n"); f.flush()


def t6():
    rng = random.Random(6)
    for label, fn, name in (("ledger", writer, "m.db"), ("whole-file rewrite of markdown", notes_writer, "m.md"), ("same with lock and rename", notes_locked, "m.md")):
        lost = dup = broken = acked_total = 0
        for run in range(20):
            d = f"{work}/t6-{label[:3]}-{run}"; os.makedirs(d); path, ack = f"{d}/{name}", d + "/ack"
            if name == "m.md": open(path, "w").write("".join(f"- old-{i}\n" for i in range(20000)))
            p = mp.Process(target=fn, args=(path, "w", 10**6, ack)); p.start()
            time.sleep(0.15 + rng.random() * 0.5); os.kill(p.pid, signal.SIGKILL); p.join()
            acked = open(ack).read().split("\n")[:-1] if os.path.exists(ack) else []
            acked_total += len(acked)
            if name == "m.db":
                db = sqlite3.connect(path)
                have = [r[0] for r in db.execute("SELECT id FROM event")]
                n_fts, n_card = (db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("fts", "card"))
                broken += db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or not (n_fts == n_card == len(have))
            else:
                have = [l[2:] for l in open(path).read().split("\n") if l]
                broken += sum(h.startswith("old-") for h in have) != 20000
            lost += len(set(acked) - set(have)); dup += len(have) - len(set(have))
        print(f"  {label}: 20 kills, {acked_total} acknowledged writes, lost {lost}, duplicated {dup}, damaged stores {broken}")
    # Kill during rebuild of derived data
    bad = 0
    base = f"{work}/t6-rebuild.db"; s = Ledger(base, full)
    for e in events: s.append(e)
    want = s.db.execute("SELECT count(*) FROM card").fetchone()[0]; s.db.close()
    for run in range(20):
        p = mp.Process(target=lambda: [Ledger(base, full).rebuild() for _ in range(50)]); p.start()
        time.sleep(0.1 + rng.random() * 0.4); os.kill(p.pid, signal.SIGKILL); p.join()
        db = sqlite3.connect(base); bad += db.execute("SELECT count(*) FROM card").fetchone()[0] != want or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"; db.close()
    print(f"  ledger rebuild: 20 kills, incomplete or damaged {bad}")


def shared_writer(path, tag, ack, gate, cards):
    """Both processes change the same fact 100 times, and reuse the same 50 record ids for different content.
    Every intended input is written to the tester's own log first."""
    s = Ledger(path, full if cards else None); rng = random.Random(tag); gate.wait()
    with open(ack, "a") as f:
        for i in range(150):
            e = {"id": f"k{tag}-{i}" if i < 100 else f"same-{i}", "day": i, "session": tag, "project": "p", "channel": "user", "text": f"Deploy hot-1 with the command ship-{tag}x{i}."}
            f.write(e["text"] + "\n"); f.flush(); s.append(e); time.sleep(rng.random() * 0.004)     # so that the writers really interleave


def line_editor(path, tag, ack, gate):
    """The careful file version (lock and rename) changing one line."""
    import fcntl
    gate.wait()
    with open(ack, "a") as f:
        for i in range(150):
            line = f"- Deploy hot-1 with the command ship-{tag}x{i}."
            f.write(line[2:] + "\n"); f.flush()
            with open(path + ".lock", "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                with open(path + ".tmp", "w") as t: t.write(line + "\n")
                os.replace(path + ".tmp", path)


def t7():
    """Compared by a reader that opens the file itself and holds the testers' input logs."""
    path = work + "/t7.db"; Ledger(path)
    ps = [mp.Process(target=writer, args=(path, t, 500, f"{work}/t7-{t}")) for t in "ab"]
    [p.start() for p in ps]; [p.join() for p in ps]
    want = {l for t in "ab" for l in open(f"{work}/t7-{t}").read().split()}
    db = sqlite3.connect(path); have = [r[0] for r in db.execute("SELECT id FROM event")]
    print(f"  ledger: 2 x 500 different facts, inputs {len(want)}, missing {len(want - set(have))}, duplicated {len(have) - len(set(have))}")
    for cards in (False, True):
        path, gate = f"{work}/t7-hot-{cards}.db", mp.Barrier(2); Ledger(path)
        ps = [mp.Process(target=shared_writer, args=(path, t, f"{work}/t7s{cards}-{t}", gate, cards)) for t in (1, 2)]
        [p.start() for p in ps]; [p.join() for p in ps]
        want = [l for t in (1, 2) for l in open(f"{work}/t7s{cards}-{t}").read().splitlines()]
        rows = sqlite3.connect(path).execute("SELECT seq,text,session,day FROM event ORDER BY seq").fetchall()
        print(f"  ledger {'with cards' if cards else 'events only'}: one fact changed by both, inputs {len(want)}, missing from the event log {len(set(want) - {r[1] for r in rows})}, "
              f"turns between the two writers {sum(a[2] != b[2] for a, b in zip(rows, rows[1:]))}")
        s = Ledger(path, full if cards else None)
        if cards: hist = s.history("p", "hot-1"); print(f"    history lists {len(hist)} values with session, day and write number; current cards {sum(h[5] is None for h in hist)}")
        print("    asked for the current value, first two lines:", " || ".join(s.render(*s.search("p", "hot-1", 5)).split("\n")[:2]), f"|| last write: {rows[-1][1]}")
    for label, fn in (("whole-file rewrite of markdown", notes_writer), ("same with lock and rename", notes_locked)):
        path = f"{work}/t7-{fn.__name__}.md"; open(path, "w").close()
        ps = [mp.Process(target=fn, args=(path, t, 500, f"{work}/t7m-{fn.__name__}-{t}")) for t in "ab"]
        [p.start() for p in ps]; [p.join() for p in ps]
        print(f"  {label}: 2 x 500 facts, stored", len(set(open(path).read().split("\n")) - {""}))
    path, gate = work + "/t7-line.md", mp.Barrier(2); open(path, "w").close()
    ps = [mp.Process(target=line_editor, args=(path, t, f"{work}/t7l-{t}", gate)) for t in (1, 2)]
    [p.start() for p in ps]; [p.join() for p in ps]
    print("  markdown with lock and rename: one line changed by both, inputs 300, still on disk", open(path).read().count("hot-1"))


def g4():
    """The block shown in every session has a hard limit and accepts only what the user said."""
    s = Ledger(work + "/g4.db"); s.db.execute("PRAGMA synchronous=OFF"); refused = 0
    for i in range(10000):
        s.append({"id": f"r{i}", "day": i, "session": i, "project": "p", "channel": ("user", "web")[i % 5 == 4], "text": f"Rule {i}: 報告先寫結論，再寫理由，最後附來源。"})
        refused += not s.pin(f"r{i}")
    block = s.resident_pins("p"); print(f"  10,000 pin requests, refused {refused} (2,000 were external); block {len(block.encode())} bytes, ends with: {block.splitlines()[-1]}")


def t9():
    """Write through one wire format, reopen, read through another. The store never sees either format."""
    path = work + "/t9.db"
    call_a = {"type": "tool_use", "id": "t1", "name": "remember", "input": {"text": "Deploy pilot-7 with the command ship-cafe01."}}
    s = Ledger(path, full); s.append({"id": "n1", "day": 1, "session": 1, "project": "p", "channel": "agent", "text": call_a["input"]["text"]}); s.db.close()
    call_b = {"id": "c1", "type": "function", "function": {"name": "recall", "arguments": json.dumps({"query": "How is pilot-7 deployed?"})}}
    s = Ledger(path, full); got = s.render(*s.search("p", json.loads(call_b["function"]["arguments"])["query"]))
    print("  anthropic-style write, openai-style read:", got)


print("== T6 kill -9"); t6()
print("== T7 concurrent writers"); t7()
print("== T9 hand-over"); t9()
print("== G4 always-loaded block"); g4()
