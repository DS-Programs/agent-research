"""What survives "forget this": both prototypes on the same lines, then on the natural chat log.
The second part counts how many of the lines chosen in advance for the answer key are found. That is not everything a person would want
forgotten: other lines about the same thing exist, and most of what is listed is not in the key."""
import importlib.util, json, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
def load(name, path):
    s = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
C = load("claude_ledger", ROOT / "claude-tests/ledger.py"); G = load("chatgpt_ledger", ROOT / "chatgpt-tests/ledger/ledger.py")
cases = {
 "identifier copy": (["The erased service answers at endpoint CANARY-1.", "Reminder, erased uses CANARY-1 for calls.", "Calls that used to fail now go to CANARY-1."], "erased"),
 "plain words": (["My sister is called Oriel.", "Oriel visits on Fridays.", "Buy a present, her birthday is in May."], "Oriel"),
}
for name, (lines, needle) in cases.items():
    a = C.Ledger(tempfile.mktemp()); g = G.Ledger(tempfile.mktemp())
    for i, t in enumerate(lines):
        a.append(dict(id=f"u{i}", day=1+i, session="s", project="p", channel="user", text=t)); g.ingest(dict(id=f"u{i}", day=1+i, project="p", channel="user", text=t))
    a.append(dict(id="ag", day=5, session="s2", project="p", channel="agent", text="Noted for later: " + lines[1])); g.ingest(dict(id="ag", day=5, project="p", channel="agent", text="Noted for later: " + lines[1]))
    a.forget("p", needle); g.ingest(dict(id="f", day=6, project="p", channel="user", text=f"Forget what I told you about {needle}.", forget=needle))
    print(name); print("  Claude  left:", [(t, {2: "user", 1: "agent", 0: "external"}[l]) for t, l in a.db.execute("SELECT text, level FROM event WHERE erased=0")])
    print("  ChatGPT left:", [(t, r) for t, r in g.db.execute("SELECT text, root_channel FROM events")])
from ctx import *
gold = [(q, set(K[q["id"]]["events"])) for q in Q if q["kind"] in ("updated", "members", "late", "planned") and len(K[q["id"]]["events"]) > 1]
F1, F2, F3 = ([json.loads(l) for l in open(HERE / f"model/facts{n}.jsonl", encoding="utf-8")] for n in (1, 2, 3))
g = G.Ledger(tempfile.mktemp())
for e in ev: g.ingest({k: e[k] for k in ("id", "project", "day", "channel", "text")})
print("lines the template parser recognises:", g.db.execute("SELECT count(*) FROM facts WHERE kind IS NOT NULL").fetchone()[0], "of", len(ev))
def raw(q, n): return {i["source"][0] for i in L.search("p", q["question"], k=n, expand=T[q["id"]])[0]}
def viafacts(q, F, n):
    order = rank([" ".join([f["subject"], *f.get("aliases", []), f["predicate"], str(f["value"])]) for f in F], [q["question"], *T[q["id"]]]); out = []
    for i in order:
        for f in F:
            if (f["subject"], f["predicate"]) == (F[i]["subject"], F[i]["predicate"]): out += [s for s in f["sources"] if s not in out]
        if len(out) >= n: break
    return set(out[:n])
tot = sum(len(s) for _, s in gold); print(len(gold), "topics,", tot, "lines that the answer key names")
for n in (10, 20, 40):
    print(n, "candidates per topic:", {k: f'{sum(len(s & fn(q)) for q, s in gold)}/{tot}, complete {sum(s <= fn(q) for q, s in gold)}/{len(gold)}' for k, fn in {
        "word search": lambda q: raw(q, n), "facts 1": lambda q: viafacts(q, F1, n), "facts 2": lambda q: viafacts(q, F2, n), "facts 3": lambda q: viafacts(q, F3, n), "half and half": lambda q: raw(q, n//2) | viafacts(q, F1, n//2)}.items()})
