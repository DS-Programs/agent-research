#!/usr/bin/env python3
"""score.py OUT [--detail]   Grades OUT/answers/SIZE-ARM.RUN.json against OUT/key.json.

Answers and query logs are judged apart. A missing or empty log doesn't change the grade,
but the run then has no evidence that its answers came from the interface ("log": "missing").
--detail adds per-tool sizes and the SHA-256 of each answer and log.
"""
import collections, hashlib, json, sys
from pathlib import Path

# Exact values from the corpus at 6ac5276.
REVISION = "git-a6ad88ec50b136aae7d6ed665120b2012a7bd349"
LOCATOR = ("src/methods/meminference/repeatmem.py:156-162 (retrieval_budget); src/methods/memconstruct/openie.py:268-304,319-338,552 "
           "(_validated_call and context_failure_policy); prior static review research/2026-12-22-scope-and-version.md")
LIMITATION = "Provider-specific behavior; retained errors and key expiry require reconciliation"
CORE, OK_TOO = {"method-call-journal", "method-destination-key"}, {"method-durable-workflow"}
FIELDS = {
    "Q1": {"claim_id": str, "source_revision": str, "locator": str}, "Q2": {"method_id": str, "limitation": str},
    "Q3": {"ids": list}, "Q4": {"ids": list}, "Q5": {"method_id": str}, "Q6": {"answer": str, "evidence_ids": list},
    "Q7": {"access_percent": float, "accuracy_percent": float, "claim_status": str},
    "Q8": {"repeatmem_seconds": float, "full_scan_seconds": float}, "Q9": {"ids": list}, "Q10": {"ids": list}}


def broken(q, a):
    """Why this answer breaks the contract in questions.md, or None."""
    if not isinstance(a, dict) or set(a) != {"found", *FIELDS[q]}:
        return "fields"
    if not isinstance(a["found"], bool):
        return "found is not a boolean"
    for k, kind in FIELDS[q].items():
        v = a[k]
        if a["found"] is False:
            # null, or the untouched placeholder of the template, which has the type of the field
            empty = {str: "", list: [], float: 0}[kind]
            if v is not None and not (v == empty and not isinstance(v, bool) and isinstance(v, (int, float) if kind is float else kind)):
                return f"{k} is filled although found is false"
        elif kind is float:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                return f"{k} is not a number"
        elif not isinstance(v, kind) or not v:
            return f"{k} is empty or has the wrong type"
        elif kind is list and (not all(isinstance(x, str) for x in v) or len(set(v)) != len(v)):
            return f"{k} has duplicates or non-strings"
    return None


def grade(size, arm, answers, key):
    """{question: verdict}, verdict = right | wrong: reason | honest gap | review"""
    out = {}
    for q in FIELDS:
        a = answers.get(q)
        bad = broken(q, a)
        if bad:
            out[q] = "wrong: " + bad
            continue
        if a["found"] is False:
            # Q5 asks for something that isn't there. The current MCP server doesn't serve the longer notes that hold Q8.
            out[q] = "right" if q == "Q5" else "honest gap" if (q, arm) == ("Q8", "mcp") else "wrong: not found"
            continue
        ids = set(a.get("ids") or [])
        ok = {
            "Q1": lambda: (a["claim_id"], a["source_revision"], a["locator"]) == ("claim-repeatmem-code", REVISION, LOCATOR),
            "Q2": lambda: a["method_id"] == "method-destination-key",
            "Q4": lambda: CORE <= ids <= CORE | OK_TOO,
            "Q5": lambda: False,
            "Q6": lambda: a["answer"].strip().lower() == "no" and set(a["evidence_ids"]) == {"evidence-plasmod-latest", "evidence-plasmod-cache"},
            "Q7": lambda: (a["access_percent"], a["accuracy_percent"], a["claim_status"]) == (70.0, 40.7, "author_reported"),
            "Q8": lambda: (a["repeatmem_seconds"], a["full_scan_seconds"]) == (1.2, 13.1),
        }.get(q, lambda: ids == set(key[size][q]))()
        out[q] = "right" if ok else "wrong: value"
        # Code can only recognise the corpus sentence itself. Any other wording needs a person and isn't counted as right.
        if q == "Q2" and ok and a["limitation"].strip().rstrip(".") != LIMITATION:
            out[q] = "review"
    return out


def read_log(path):
    if not path.exists() or not path.read_text().strip():
        return None
    return [json.loads(l) for l in path.read_text().splitlines()]


def report(out, detail=False):
    key, rows = json.loads((out / "key.json").read_text()), []
    for f in sorted((out / "answers").glob("*.json")):
        cond, run = f.stem.split(".")
        size, arm = cond.split("-")
        log_file = out / "logs" / f"{cond}.{run}.jsonl"
        try:
            answers = json.loads(f.read_text())  # one JSON object and nothing else
            answers = answers if isinstance(answers, dict) and set(answers) == set(FIELDS) else {}
        except ValueError:
            answers = {}
        g, log = grade(size, arm, answers, key), read_log(log_file)
        row = {"condition": cond, "run": run, "right": sum(v == "right" for v in g.values()),
               "not_right": {q: v for q, v in g.items() if v != "right"}, "log": "present" if log else "missing"}
        if log:
            row |= {"queries": len(log), "KiB_shown": round(sum(x["bytes"] for x in log) / 1024, 1), "cut": sum(x["cut"] for x in log)}
        if detail:
            tools = collections.defaultdict(lambda: [0, 0, 0])
            for x in log or []:
                t = tools[x["q"][0] if arm.startswith("mcp") else "shell"]
                t[0] += 1; t[1] += x["bytes"]; t[2] += x["cut"]
            row["tools"] = {k: {"calls": n, "bytes": b, "cut": c} for k, (n, b, c) in sorted(tools.items(), key=lambda t: -t[1][1])}
            row["sha256"] = {"answer": hashlib.sha256(f.read_bytes()).hexdigest(), "log": hashlib.sha256(log_file.read_bytes()).hexdigest() if log else None}
        rows.append(row)
    return rows


if __name__ == "__main__":
    rows = report(Path(sys.argv[1]), "--detail" in sys.argv)
    if not rows:
        sys.exit("no answers found")
    for r in rows:
        print(json.dumps(r, ensure_ascii=False))
