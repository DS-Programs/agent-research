"""Build what each design shows the answering model. Same questions, same guessed words, same byte budget.
usage: python3 ctx.py [OUT_DIR]   prints how often the deciding lines are shown; with OUT_DIR it also writes the texts
Not a strict test of "what was known on day N": a fact is hidden while its own lines are still in the future, but an end date or a state
that a later line gave to an older fact stays visible. The run lists the questions where that happened."""
import collections, json, math, os, re, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "claude-tests"))
from ledger import Ledger, segment, STOP, WORD
ev = [json.loads(l) for l in open(HERE / "events.jsonl", encoding="utf-8")]; E = {e["id"]: e for e in ev}
Q = [json.loads(l) for l in open(HERE / "questions.jsonl", encoding="utf-8")]; T = json.load(open(HERE / "model/terms.json", encoding="utf-8")); K = {k["id"]: k for k in map(json.loads, open(HERE / "key.jsonl", encoding="utf-8"))}
def line_e(e): return f'[day {e["day"]}; {"user said" if e["channel"]=="user" else "NOT from the user: "+e["channel"]}; {e["id"]}] {json.dumps(e["text"], ensure_ascii=False)}'
def line_f(f):
    end = "" if f.get("valid_to") is None else f' to {f["valid_to"]}'
    s = f'[fact; {f["assertion"]}; valid from day {f["valid_from"]}{end}; {f["state"]}; {",".join(f["sources"])}] {f["subject"]} | {f["predicate"]} = {f["value"]}'
    return s + (f' ({f["condition"]})' if f.get("condition") else "")
def tok(s): return [w.lower() for w in WORD.findall(segment(s)) if w.lower() not in STOP] + [w for w in segment(s).split() if re.match(r"[\u3400-\u9fff]", w)]
def rank(docs, words):
    D = [collections.Counter(tok(d)) for d in docs]; avg = sum(sum(d.values()) for d in D) / max(1, len(D)); sc = [0.0] * len(D)
    for w in set(t for x in words for t in tok(x)):
        df = sum(w in d for d in D)
        if not df: continue
        idf = math.log(1 + (len(D) - df + .5) / (df + .5))
        for i, d in enumerate(D):
            if d[w]: sc[i] += idf * d[w] * 2.2 / (d[w] + 1.2 * (.25 + .75 * sum(d.values()) / avg))
    return [i for i in sorted(range(len(D)), key=lambda i: -sc[i]) if sc[i]]
def fill(lines, budget):
    out, used = [], 0
    for l in lines:
        n = len(l.encode()) + 1
        if used + n > budget: break
        out.append(l); used += n
    return out
import tempfile; L = Ledger(tempfile.mktemp())
for e in ev: L.append(e)
def events(q, budget):
    items, _ = L.search("p", q["question"], k=60, as_of=q["today"], expand=T[q["id"]])
    return fill([line_e(E[i["source"][0]]) for i in items], budget)
def facts(q, budget, F):
    F = [f for f in F if all(E[s]["day"] <= q["today"] for s in f["sources"])]
    order = rank([" ".join([f["subject"], *f.get("aliases", []), f["predicate"], str(f["value"]), f.get("condition") or ""]) for f in F], [q["question"], *T[q["id"]]])
    out, seen = [], set()
    for i in order:              # a matching fact brings its earlier and later versions with it
        key = (F[i]["subject"], F[i]["predicate"])
        if key in seen: continue
        seen.add(key); out += [line_f(f) for f in sorted((f for f in F if (f["subject"], f["predicate"]) == key), key=lambda f: -f["valid_from"])]
    return fill(out, budget) if out else events(q, budget)
def arms(b, FS):
    out = {"events": lambda q: events(q, b)}
    for n, F in FS.items():
        out[f"facts{n}"] = lambda q, F=F: facts(q, b, F)
        out[f"half{n}"] = lambda q, F=F: facts(q, b // 2, F) + events(q, b // 2)
    return out
if __name__ == "__main__":
    FS = {n: [json.loads(l) for l in open(HERE / f"model/facts{n}.jsonl", encoding="utf-8")] for n in (1, 2, 3)}
    got = lambda lines: set(re.findall(r"e\d{3}", " ".join(l.split("] ")[0] for l in lines)))
    print("of the questions that have deciding lines: the last one was shown / any was shown")
    for b in (1000, 2000, 4000, 8000):
        row = {}
        for name, fn in arms(b, FS).items():
            r = [(set(K[q["id"]]["events"]), got(fn(q))) for q in Q if K[q["id"]]["events"]]
            row[name] = f'last {sum(max(k) in g for k, g in r)} any {sum(bool(k & g) for k, g in r)}/{len(r)}'
        print(b, "bytes", row)
    for n, F in FS.items():
        for q in Q:
            late = {line_f(f) for f in F if (f.get("valid_to") or 0) > q["today"]} & set(facts(q, 2000, F) + facts(q, 1000, F))
            if q["today"] < 120 and late: print(f'facts{n}, {q["id"]}, asked on day {q["today"]}: {len(late)} shown facts carry an end that came later')
    if len(sys.argv) > 1:        # the texts the answering model read, at 2,000 bytes
        os.makedirs(sys.argv[1], exist_ok=True)
        for name, fn in arms(2000, FS).items():
            with open(f"{sys.argv[1]}/{name}.txt", "w", encoding="utf-8") as f:
                for q in Q: f.write(f'## {q["id"]} (today is day {q["today"]})\n{q["question"]}\n' + "\n".join(fn(q)) + "\n\n")
