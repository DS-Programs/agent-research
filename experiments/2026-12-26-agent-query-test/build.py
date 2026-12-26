#!/usr/bin/env python3
"""Build the same facts behind four interfaces, at two corpus sizes, plus the answer key.

usage: build.py OUT [KNOWLEDGE_DIR RESEARCH_DIR]
Writes OUT/SIZE-ARM/q, the only command an agent needs, and OUT/key.json, which it must not see.
Deterministic. Distractors are synthetic; the data itself doesn't say so.
"""
import json, random, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
out = Path(sys.argv[1]).resolve()
know, research = map(Path.resolve, map(Path, sys.argv[2:4] or (HERE / "../../knowledge", HERE / "../../research")))
REAL = [json.loads(l) for l in (know / "corpus.jsonl").read_text().splitlines() if l]
PER_TOPIC = 245

# Words are close to the real topics on purpose, so that searches return near misses.
WORDS = {
 "topic-retrieval": (["Sharded", "Two-stage", "Quantized", "Adaptive", "Streaming", "Federated", "Cached"],
   ["posting-list merge", "vector shortlist", "token-prefix index", "snapshot scan", "facet inventory", "rank calibration", "candidate pruning"],
   ["for multilingual text", "under memory limits", "with delayed updates", "for long documents", "over cold storage"]),
 "topic-evidence": (["Layered", "Signed", "Weighted", "Windowed", "Merkle-based", "Sampled", "Typed"],
   ["citation graph", "revision ledger", "claim clustering", "source freshness check", "provenance digest", "conflict tagging", "evidence compaction"],
   ["for news archives", "with partial history", "for code changes", "across mirrors", "for survey tables"]),
 "topic-harness": (["Scoped", "Tiered", "Isolated", "Delegated", "Audited", "Budgeted", "Pluggable"],
   ["tool manifest", "sandbox profile", "prompt cache", "sub-agent roster", "policy lint", "skill registry", "context budget"],
   ["for batch jobs", "with local models", "on shared hosts", "for reviewers", "during upgrades"]),
 "topic-execution": (["Leased", "Fenced", "Batched", "Hierarchical", "Speculative", "Paced", "Partitioned"],
   ["timer wheel", "worker queue", "log compaction", "heartbeat monitor", "schedule merge", "receipt archive", "retry pacing"],
   ["for nightly runs", "with many tenants", "over slow links", "for long workflows", "under rate limits"]),
}
CJK = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥"


def distractors():
    rng, rows = random.Random(20261226), []
    for topic, (a, b, c) in WORDS.items():
        combos = [(x, y, z) for x in a for y in b for z in c]
        rng.shuffle(combos)
        for i, (x, y, z) in enumerate(combos[:PER_TOPIC]):
            title = f"{x} {y} {z}"
            key = "-".join(title.lower().replace("-", " ").split())
            # Few match the filters that the questions use; most don't.
            status = "current" if topic == "topic-execution" and i % 12 == 0 else \
                rng.choice(["experimental", "historical"]) if topic == "topic-execution" else \
                rng.choice(["current", "experimental", "historical"])
            claim_status = "author_reported" if topic == "topic-evidence" and i % 13 == 0 else \
                rng.choice(["supported", "uncertain"]) if topic == "topic-evidence" else \
                rng.choice(["supported", "author_reported", "uncertain"])
            m, cl, ev, so = (f"{p}-{key}" for p in ("method", "claim", "evidence", "source"))
            gain, base = rng.randint(3, 38), rng.randint(40, 80)
            text = f"In its own test set, {title.lower()} changed the main metric from {base}.{i % 10}% to {base + gain % 19}.{(i * 7) % 10}%."
            rows += [
                {"record_type": "source", "id": so, "url": f"https://example.org/reports/{key}", "title": f"{title}: report",
                 "revision": f"report-v{rng.randint(1, 5)}", "published_at": "", "accessed_at": "2026-12-26"},
                {"record_type": "method", "id": m, "topic_id": topic, "title": title,
                 "aliases": ["".join(rng.sample(CJK, 2)), f"{x} {y}"],
                 "summary": f"Applies a {x.lower()} variant of {y} {z}.",
                 "implementation": [f"Partition the {y} input by tenant and revision", f"Measure the {x.lower()} path against a plain baseline", "Keep a rebuildable copy of the state"],
                 "tradeoffs": {"pros": [f"Lower cost {z}"], "cons": [f"The {y} step needs tuning", "Results come from one synthetic workload"]},
                 "scope": [f"Synthetic report on {y}"], "status": status, "claim_ids": [cl]},
                {"record_type": "claim", "id": cl, "method_id": m, "text": text, "scope": [f"Synthetic report on {y}"],
                 "version": "report-v1", "status": claim_status, "evidence_ids": [ev], "related_claim_ids": []},
                {"record_type": "evidence", "id": ev, "claim_id": cl, "source_id": so, "locator": f"Section {rng.randint(2, 7)}, Table {rng.randint(1, 6)}",
                 "summary": f"The report lists {base}.{i % 10}% as the baseline value.", "polarity": "supports"}]
    return rows


def key(rows):
    by = {r["id"]: r for r in rows}
    kind = lambda k: [r for r in rows if r["record_type"] == k]
    topic = lambda claim: by[by[claim["method_id"]]["topic_id"]]["id"]
    return {
        "Q3": sorted(m["id"] for m in kind("method") if m["topic_id"] == "topic-execution" and m["status"] == "current"),
        "Q9": sorted({e["claim_id"] for e in kind("evidence") if e["source_id"] == "source-plasmod-docs"}),
        "Q10": sorted(c["id"] for c in kind("claim") if c["status"] == "author_reported" and topic(c) == "topic-evidence"),
    }


def notes(rows, root):
    """One page per method, an index per topic and the longer research notes, linked."""
    by = {r["id"]: r for r in rows}
    deep = {"method-repeatmem": "2026-12-22-scope-and-version.md", "method-tmem": "2026-12-22-scope-and-version.md",
            "method-sakana-loop": "2026-12-17-sakana-code.md", "method-call-journal": "2026-12-18-durable-call-journal.md"}
    shutil.copytree(research, root / "deep")
    top = ["# Knowledge notes", "", "One page per method. Start from a topic index. Longer reviews are in `deep/`.", ""]
    for t in (r for r in rows if r["record_type"] == "topic"):
        ms = sorted((r for r in rows if r["record_type"] == "method" and r["topic_id"] == t["id"]), key=lambda r: r["id"])
        d = root / t["id"]
        d.mkdir(parents=True)
        top.append(f"- [{t['title']}]({t['id']}/INDEX.md): {t['description']} {len(ms)} methods. Coverage: {t['coverage']}. {t['coverage_note']}")
        lines = [f"# {t['title']}", ""]
        for m in ms:
            lines.append(f"- [{m['id']}]({m['id']}.md) ({m['status']}): {m['title']}. Aliases: {', '.join(m['aliases'])}")
            p = [f"# {m['title']}", "", f"- id: {m['id']}", f"- topic: {t['id']}", f"- status: {m['status']}",
                 f"- aliases: {', '.join(m['aliases'])}", f"- scope: {'; '.join(m['scope'])}", "", m["summary"], "", "## Implementation", ""]
            p += [f"- {x}" for x in m["implementation"]] + ["", "## Tradeoffs", ""]
            p += [f"- pro: {x}" for x in m["tradeoffs"]["pros"]] + [f"- con: {x}" for x in m["tradeoffs"]["cons"]] + ["", "## Claims", ""]
            for c in map(by.get, m["claim_ids"]):
                p += [f"### {c['id']}", "", c["text"], "", f"- claim status: {c['status']}", f"- version: {c['version']}", f"- scope: {'; '.join(c['scope'])}"]
                for e in map(by.get, c["evidence_ids"]):
                    s = by[e["source_id"]]
                    p += [f"- evidence {e['id']} ({e['polarity']}): {e['summary']}",
                          f"  - locator: {e['locator']}", f"  - source {s['id']}: [{s['title']}]({s['url']}), revision {s['revision']}"]
                p.append("")
            if deep.get(m["id"]):
                p += ["## Longer review", "", f"[{deep[m['id']]}](../deep/{deep[m['id']]})", ""]
            (d / f"{m['id']}.md").write_text("\n".join(p))
        (d / "INDEX.md").write_text("\n".join(lines) + "\n")
    (root / "INDEX.md").write_text("\n".join(top) + "\n")


(out / "logs").mkdir(parents=True)
(out / "answers").mkdir()
keys = {}
for size, rows in (("S", REAL), ("L", REAL + distractors())):
    keys[size] = key(rows)
    for arm in ("mcp", "mcpplus", "grep", "notes"):
        d = out / f"{size}-{arm}"
        (d / "data").mkdir(parents=True)
        corpus = out / f"corpus-{size}.jsonl"
        if arm == "mcp":
            corpus.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
            subprocess.run([sys.executable, know / "kb.py", "--corpus", corpus, "--db", out / f"index-{size}.sqlite", "build"], check=True, stdout=subprocess.DEVNULL)
        elif arm == "mcpplus":
            pass  # same corpus and index as mcp
        elif arm == "grep":
            shutil.copy(corpus, d / "data/corpus.jsonl")
            shutil.copy(know / "corpus.schema.json", d / "data")
            shutil.copytree(research, d / "data/research")
        else:
            notes(rows, d / "data")
        mcp = arm.startswith("mcp")
        server = [know / "mcp_server.py"] if arm == "mcp" else [HERE / "mcp_plus.py", "--knowledge", know, "--notes", research]
        cfg = {"arm": "mcp" if mcp else "file", "data": d / "data", "server": server, "corpus": corpus, "db": out / f"index-{size}.sqlite",
               "log": out / "logs" / d.name, "limit": 100000 if mcp else 30000}
        (d / "cfg.json").write_text(json.dumps(cfg, default=str))
        (d / "q").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{HERE / "q.py"}" "{d / "cfg.json"}" "$@"\n')
        (d / "q").chmod(0o755)
    print(size, len(rows), "records", {k: len(v) for k, v in keys[size].items()})
(out / "key.json").write_text(json.dumps(keys, indent=1) + "\n")
