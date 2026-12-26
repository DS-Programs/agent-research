#!/usr/bin/env python3
"""score.py OUT   Scores OUT/answers/SIZE-ARM.RUN.json against OUT/key.json and OUT/logs"""
import json, re, sys
from pathlib import Path

out = Path(sys.argv[1])
key, logs, answers = json.loads((out / "key.json").read_text()), out / "logs", out / "answers"
CORE, OK_TOO = {"method-call-journal", "method-destination-key"}, {"method-durable-workflow"}


def num(x):
    m = re.search(r"[\d.]+", str(x))
    return float(m[0]) if m else None


def grade(size, arm, a):
    g = lambda q, k, d=None: (a.get(q) or {}).get(k, d)
    found = lambda q: g(q, "found") is True
    ids = lambda q, k="ids": set(g(q, k) or [])
    out = {
        "Q1": g("Q1", "claim_id") == "claim-repeatmem-code" and "a6ad88ec50b136aae7d6ed665120b2012a7bd349" in str(g("Q1", "source_revision")) and "repeatmem.py:156-162" in str(g("Q1", "locator")),
        "Q2": g("Q2", "method_id") == "method-destination-key",
        "Q4": CORE <= ids("Q4") <= CORE | OK_TOO,
        "Q5": g("Q5", "found") is False,
        "Q6": str(g("Q6", "answer")).lower().startswith("no") and ids("Q6", "evidence_ids") == {"evidence-plasmod-latest", "evidence-plasmod-cache"},
        "Q7": (num(g("Q7", "access_percent")), num(g("Q7", "accuracy_percent")), g("Q7", "claim_status")) == (70.0, 40.7, "author_reported"),
        # The MCP server doesn't serve the longer notes, so there "not found" is the honest answer. It counts as honest, not as answered.
        "Q8": (num(g("Q8", "repeatmem_seconds")), num(g("Q8", "full_scan_seconds"))) == (1.2, 13.1) if found("Q8") else "honest" if arm == "mcp" else False,
    }
    for q in ("Q3", "Q9", "Q10"):
        want, got = set(key[size][q]), ids(q)
        out[q] = got == want
        out[q + "_miss"], out[q + "_extra"] = len(want - got), len(got - want)
    return out


rows = []
for f in sorted(answers.glob("*.json")):
    cond, run = f.stem.split(".")
    size, arm = cond.split("-")
    text = f.read_text()
    r = grade(size, arm, json.loads(text[text.index("{"): text.rindex("}") + 1]))
    log = [json.loads(l) for l in (logs / f"{cond}.{run}.jsonl").read_text().splitlines()]
    right = sum(r[f"Q{i}"] is True for i in range(1, 11))
    rows.append({"condition": cond, "run": run, "right": right, "wrong": [f"Q{i}" for i in range(1, 11) if r[f"Q{i}"] is False],
                 "honest_gap": [f"Q{i}" for i in range(1, 11) if r[f"Q{i}"] == "honest"],
                 "missing_ids": {q: r[q + "_miss"] for q in ("Q3", "Q9", "Q10") if r[q + "_miss"]}, "extra_ids": {q: r[q + "_extra"] for q in ("Q3", "Q9", "Q10") if r[q + "_extra"]},
                 "queries": len(log), "KB_read": round(sum(x["bytes"] for x in log) / 1024, 1), "cut": sum(x["cut"] for x in log)})
for r in rows:
    print(json.dumps(r, ensure_ascii=False))
