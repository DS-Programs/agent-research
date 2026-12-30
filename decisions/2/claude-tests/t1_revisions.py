"""Extra probe, written by us and not part of the shared fixture: one fact is changed 30 times and also mentioned in passing.
Is the current value among the 5 returned items, with and without cards? Usage: t1_revisions.py WORKDIR"""
import hashlib, os, shutil, sys
from ledger import Ledger
from t1_rules import extractor
work = sys.argv[1]; shutil.rmtree(work, ignore_errors=True); os.makedirs(work)
num = lambda *a: int(hashlib.sha256(repr(a).encode()).hexdigest(), 16)
SAY = ["Deploy {s} with the command {v}.", "部署 {s} 要用 {v} 這個指令。", "Deploy {s} with the command {v}."]
LOOSE = ["After yesterday's incident review we agreed that from now on {s} goes out with {v}, the older way is retired.", "{s}: {v} from today."]
NOISE = ["{s} was slow this morning.", "Looked at {s}, nothing to do.", "{s} deploy command question came up again in the meeting."]
for mix in ("template sentences only", "half loose sentences"):
    for name, cover, newest in (("events, best text match first", 0, False), ("events, newest first for a named subject", 0, True), ("cards from 44%", 44, True), ("cards from 100% of template sentences", 100, True)):
        s = Ledger(f"{work}/{num(mix, name) % 10**6}.db", extractor(cover)); s.newest_first = newest; good = stale = 0
        s.db.execute("PRAGMA synchronous=OFF")
        truth = {}
        for day in range(1, 31):
            for j in range(20):
                subj, v = f"busy-{j}", f"ship-{num('v', j, day) % 16**8:08x}"
                form = LOOSE[num(j, day) % 2] if mix.startswith("half") and num("m", j, day) % 2 else SAY[num(j, day) % 3]
                truth.setdefault(subj, []).append(v)
                s.append({"id": f"{j}-{day}", "day": day, "session": day, "project": "p", "channel": "user", "text": form.format(s=subj, v=v)})
                if num("n", j, day) % 2: s.append({"id": f"{j}-{day}n", "day": day, "session": day, "project": "p", "channel": "user", "text": NOISE[num(j, day) % 3].format(s=subj)})
        for subj, vals in truth.items():
            items, _ = s.search("p", f"What command deploys {subj}?", 5)
            text = [i for i in items if "ship-" in i["text"]]
            good += any(vals[-1] in i["text"] for i in items)
            stale += bool(text) and vals[-1] not in max(text, key=lambda i: i["day"])["text"]
        print(f"{mix}; {name}: current value returned {good}/20, newest item shown is an old value {stale}/20")
