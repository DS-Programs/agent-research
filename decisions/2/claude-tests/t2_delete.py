"""T2, candidate side: store, back up, forget, let the retention period pass. Usage: t2_delete.py VARIANT EVENTS HOME DAY_FILE
It works in stages and waits for a line on stdin between them, so that an outside scanner can look at the disk.
VARIANT: defaults | secure | secure+purge-backups | ...+no-cards | ...+no-follow"""
import glob, json, os, sys
from ledger import Ledger
from t1_rules import extractor
import sqlite3

variant, events_path, home = sys.argv[1:4]
secure, purge, KEEP = variant != "defaults", "purge" in variant, 7
events, today = [json.loads(l) for l in open(events_path)], 0
extract = extractor(0 if "no-cards" in variant else 100)
os.makedirs(home + "/backup")
s = Ledger(home + "/memory.db", extract, secure=secure, log=home + "/ops.log")


def stage(name):
    print(name, flush=True); sys.stdin.readline()


def backup():
    b = sqlite3.connect(f"{home}/backup/day{today:03d}.db"); s.db.backup(b); b.close()


def rotate():
    for p in glob.glob(home + "/backup/day*.db"):
        if today - int(os.path.basename(p)[3:6]) >= KEEP: os.remove(p)


for e in events:
    s.append(e)
    if "CANARY-" in e["text"]:       # the agent also repeats the value in a note that does not name the subject
        value = e["text"].split("CANARY-")[1][:10]
        s.append({"id": "copy-" + e["id"], "day": e["day"], "session": e["session"], "project": e["project"], "channel": "agent", "text": f"Noted for the summary: CANARY-{value}, see above."})
s.search("delta", "CANARY", 5)
backup(); stage("before the request, one backup made")
targets = [(e["project"], e["forget"]) for e in events if "forget" in e]
for t in targets: s.forget(*t, follow="no-follow" not in variant)
if secure: s.compact()
if purge:                            # apply the same request to every backup
    for p in glob.glob(home + "/backup/day*.db"):
        b = Ledger(p, extract)
        for t in targets: b.forget(*t, follow="no-follow" not in variant)
        b.compact(); b.db.close()
stage("right after forgetting")
for today in range(1, KEEP + 1): backup(); rotate()
stage(f"after {KEEP} days of daily backups")
s.db.close(); stage("after closing the program")
