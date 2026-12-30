"""Table of section 4.1: joins the blind verdicts with the label-to-arm maps and counts the lookups."""
import collections, json
from pathlib import Path
M = Path(__file__).resolve().parent / "model"
load = lambda f: [json.loads(l) for l in open(M / f, encoding="utf-8")]
for verdicts, labels in (("verdicts.jsonl", "map.json"), ("verdicts2.jsonl", "map2.json")):
    arm, rows, count = json.load(open(M / labels, encoding="utf-8")), load(verdicts), collections.defaultdict(collections.Counter)
    assert len({r["id"] for r in rows}) == len(rows) == len(arm) == 48
    for r in rows:
        assert len(set(arm[r["id"]].values())) == len(arm[r["id"]])
        for label, name in arm[r["id"]].items():
            assert r[label] in ("right", "wrong", "unknown"), r
            count[name][r[label]] += 1
    print(verdicts, {k: dict(count[k]) for k in sorted(count)})
print("lookups", {f.stem[4:]: len(load(f.name)) for f in sorted(M.glob("log-*.jsonl"))})
