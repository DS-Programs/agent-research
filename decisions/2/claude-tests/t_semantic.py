"""Can a real model bridge the wording gap by guessing search words? Usage: t_semantic.py FIXDIR DB KEYWORDS.json..."""
import json, re, sys
from ledger import Ledger
s = Ledger(sys.argv[2])
qs = [q for q in map(json.loads, open(sys.argv[1] + "/queries.jsonl")) if q["type"] == "semantic"]
for f in sys.argv[3:]:
    kw = json.load(open(f))
    for k in (5, 10, 20):
        hit, size, miss = 0, 0, []
        for q in qs:
            got = s.render(*s.search(q["project"], "", k, expand=kw[q["id"]]))
            ok = q["expect"][0] in got; hit += ok; size += len(got.encode()); miss += [] if ok else [q["id"]]
        print(f.split("/")[-1], f"top {k}: {hit}/{len(qs)}, {size//len(qs)} bytes/question, missed {miss}")
