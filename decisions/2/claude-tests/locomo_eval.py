"""Evidence retrieval on LoCoMo (public questions, CC BY-NC 4.0, not copied into the repo).
prep:  locomo_eval.py prep LOCOMO_JSON WORKDIR          -> index, sample.json, questions.txt
score: locomo_eval.py score LOCOMO_JSON WORKDIR [KEYWORDS.json...]
Only the store's text search is used, no cards. A hit means the annotated evidence turn was returned.
"""
import hashlib, json, os, re, sys
from ledger import Ledger, STOP

mode, src, work = sys.argv[1:4]
data = json.load(open(src))
WORD = re.compile(r"[a-z0-9]+")


def stem(w):
    for s in ("ing", "ies", "ed", "es", "s"):
        if w.endswith(s) and len(w) - len(s) >= 3: return w[:-len(s)]
    return w


def content(text, names): return {stem(w) for w in WORD.findall(text.lower()) if w not in STOP and w not in names and len(w) > 1}


qs, turns = [], {}
for s in data:
    c, sid = s["conversation"], s["sample_id"]
    for k in c:
        if re.fullmatch(r"session_\d+", k):
            for t in c[k]: turns[sid, t["dia_id"]] = (int(k.split("_")[1]), t["speaker"], t["text"] + (" [photo: " + t["blip_caption"] + "]" if t.get("blip_caption") else ""))
    names = {n.lower() for n in (c["speaker_a"], c["speaker_b"])}
    for i, q in enumerate(s["qa"]):
        ev = [e for e in dict.fromkeys(q.get("evidence") or []) if (sid, e) in turns]
        if q["category"] == 5 or not ev: continue
        shared = content(q["question"], names) & set().union(*(content(turns[sid, e][2], names) for e in ev))
        qs.append({"id": f"{sid}#{i}", "project": sid, "text": q["question"], "evidence": ev, "category": q["category"],
                   "speakers": [c["speaker_a"], c["speaker_b"]], "no_shared_word": not shared})

if mode == "prep":
    os.makedirs(work, exist_ok=True)
    db = Ledger(work + "/locomo.db")
    for (sid, d), (day, who, text) in turns.items():
        db.append({"id": f"{sid}/{d}", "day": day, "session": day, "project": sid, "channel": "user", "text": f"{who}: {text}"})
    pick = lambda rows, n, salt: sorted(rows, key=lambda q: hashlib.sha256((salt + q["id"]).encode()).hexdigest())[:n]
    sample = pick([q for q in qs if q["no_shared_word"]], 60, "hard") + pick([q for q in qs if not q["no_shared_word"]], 60, "rest")
    json.dump([q["id"] for q in sample], open(work + "/sample.json", "w"))
    mixed = pick(sample, 120, "order")   # hide which half a question comes from
    os.makedirs(work + "/ask", exist_ok=True)
    open(work + "/ask/questions.txt", "w").write("".join(f"{q['id']}\t{' and '.join(q['speakers'])}\t{q['text']}\n" for q in mixed))
    print(len(turns), "turns", len(qs), "questions", sum(q["no_shared_word"] for q in qs), "without a shared word")
else:
    db = Ledger(work + "/locomo.db")
    ids = set(json.load(open(work + "/sample.json")))
    def run(rows, kw=None):
        out = []
        for k in (5, 10, 20):
            rec = any_ = size = 0
            for q in rows:
                items, note = db.search(q["project"], q["text"], k, expand=kw.get(q["id"], ()) if kw else ())
                got = {i["source"][0].split("/")[1] for i in items}
                rec += len(got & set(q["evidence"])) / len(q["evidence"]); any_ += bool(got & set(q["evidence"])); size += len(db.render(items, note).encode())
            out.append(f"top{k}: recall {rec/len(rows):.1%}, any {any_/len(rows):.1%}, {size//len(rows)} B")
        return " | ".join(out)
    print("ALL", len(qs), run(qs)); 
    for c in (1, 2, 3, 4): r = [q for q in qs if q["category"] == c]; print(" category", c, len(r), run(r))
    r = [q for q in qs if q["no_shared_word"]]; print("ALL without shared word", len(r), run(r))
    for label, flag in (("sample, no shared word", True), ("sample, rest", False)):
        r = [q for q in qs if q["id"] in ids and q["no_shared_word"] == flag]
        print(label, len(r)); print("  question only      ", run(r))
        for f in sys.argv[4:]: print("  + guessed words", os.path.basename(f), run(r, json.load(open(f))))
