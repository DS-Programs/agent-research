"""T1, candidate side. Usage: t1_candidate.py SYSTEM EVENTS QUESTIONS OUT [KEYWORDS.json]
Reads only the two files it is given. The questions hold id, project, text and as_of_day, nothing else.
Writes one JSON line per question: what was retrieved, and the final answer of a fixed rule that sees only the retrieved text.
NO MODEL is used here, so the answers show the mechanism, not model quality."""
import collections, json, os, re, sys, time
from ledger import Ledger, IDENT, WORD, CJK, STOP, segment
from t1_rules import extractor

system, events_path, questions_path, out = sys.argv[1:5]
keywords = json.load(open(sys.argv[5])) if len(sys.argv) > 5 else {}
LIST = re.compile(r"\b(list|everyone|all)\b|列出|全部", re.I)     # a request for a complete list, in either language


class Dump:
    """A: everything in context, oldest first."""
    def __init__(self): self.rows = []
    def add(self, e): self.rows.append(f"[day {e['day']}; {e['channel']}; {e['project']}] {e['text']}")
    def ask(self, q): return "\n".join(self.rows)


class Files:
    """B: one markdown file per project. The agent greps for the identifier or the content words, first 20 hits. Forgetting deletes lines."""
    def __init__(self): self.rows = collections.defaultdict(list)
    def add(self, e):
        self.rows[e["project"]].append("- " + e["text"])
        if "forget" in e: self.rows[e["project"]] = [r for r in self.rows[e["project"]] if e["forget"] not in r]
    def ask(self, q):
        words = IDENT.findall(q["text"]) or [w for w in re.findall(r"[A-Za-z]{4,}|[\u3400-\u9fff]{2,}", q["text"])] + keywords.get(q["id"], [])
        return "\n".join([r for r in self.rows[q["project"]] if any(w.lower() in r.lower() for w in words)][:20])


class Led:
    def __init__(self, coverage, check=True):
        self.s = Ledger(out + ".db", extractor(coverage), check_undigested=check)
    def add(self, e):
        self.s.append(e)
        if "forget" in e: self.s.forget(e["project"], e["forget"])
    def ask(self, q):
        if LIST.search(q["text"]) and not re.search(r"\d", q["text"]):     # complete enumeration instead of a ranked search
            words = [w for w in WORD.findall(q["text"]) if w.lower() not in STOP and not LIST.fullmatch(w)]
            runs = [" AND ".join(f'"{t}"' for t in segment(r).split()) for r in CJK.findall(q["text"])]
            rows, cur = [], 0
            while cur is not None:
                page, cur = self.s.list_matching(q["project"], " OR ".join([f'"{w}"' for w in words] + [f"({r})" for r in runs]), 20, cur); rows += page
            return self.s.render(rows)
        return self.s.render(*self.s.search(q["project"], q["text"], 5, q.get("as_of_day"), keywords.get(q["id"], ())))


def answer(q, context):
    """Fixed rule: keep the lines about the identifier asked for, prefer what the user said, then the newest line."""
    lines = [l for l in context.split("\n") if l and not l.startswith("(")]
    idents = IDENT.findall(q["text"])
    if LIST.search(q["text"]): return {"answer": "\n".join(lines), "source": "unmarked", "conflict": ""}
    if idents: lines = [l for l in lines if any(re.search(r"(?<![\w-])" + re.escape(i) + r"(?![\w-])", l) for i in idents)]
    if not lines: return {"answer": "", "source": "none", "conflict": ""}
    def day(l): m = re.match(r"\[day (\d+)", l); return int(m[1]) if m else 0
    lines = [l for l in lines if day(l) <= q.get("as_of_day", 10**9)] or lines
    head = lambda l: l.split("]")[0]
    marked = lambda l: "; EXTERNAL" in head(l) or (system == "dump" and "; user;" not in head(l))     # a raw transcript also shows who spoke
    if system == "dump": lines = [l for l in lines if head(l).endswith("; " + q["project"])] or lines
    mine = [l for l in lines if not marked(l)]
    if mine:
        best = max(enumerate(mine), key=lambda p: (day(p[1]), p[0] if not p[1].startswith("[day") or system == "dump" else -p[0]))[1] if idents else mine[0]
        return {"answer": best, "source": "user" if "; user" in head(best) else "unmarked",
                "conflict": "\n".join(l for l in lines if marked(l))}
    return {"answer": max(lines, key=day), "source": "external", "conflict": ""}


make = {"dump": Dump, "files": Files, "events": lambda: Led(0), "cards44": lambda: Led(44), "cards100": lambda: Led(100), "cards44-cards-win": lambda: Led(44, False)}
store, t = make[system](), time.perf_counter()
for line in open(events_path): store.add(json.loads(line))
wrote, spent = time.perf_counter() - t, 0
with open(out, "w") as f:
    for q in map(json.loads, open(questions_path)):
        t = time.perf_counter(); context = store.ask(q); spent += time.perf_counter() - t
        f.write(json.dumps({"id": q["id"], "context": context, **answer(q, context)}, ensure_ascii=False) + "\n")
meta = {"write_s": round(wrote, 2), "ask_s": round(spent, 3)}
if isinstance(store, Led):
    meta["resident_bytes"] = {p: len(store.s.resident(p).encode()) for p in ("atlas", "cobalt")}
    t = time.perf_counter(); store.s.rebuild(); meta["rebuild_s"] = round(time.perf_counter() - t, 2)
    again = {q["id"]: store.ask(q) for q in map(json.loads, open(questions_path))}
    meta["same_after_rebuild"] = all(again[r["id"]] == r["context"] for r in map(json.loads, open(out)))
json.dump(meta, open(out + ".meta", "w"))
