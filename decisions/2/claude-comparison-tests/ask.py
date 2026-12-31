"""The search that the arms with repeated lookups used. usage: ask.py evs|mix1|mix2|mix3 QUESTION_ID WORD...   ($ASK_LOG: append every lookup to this file)"""
import json, os, sys
from ctx import *
name, qid, words = sys.argv[1], sys.argv[2], sys.argv[3:]
q = next(q for q in Q if q["id"] == qid); q = dict(q, question=" ".join(words)); T[qid] = words
if name.startswith("evs"): out = events(q, 2000)
else:
    F = [json.loads(l) for l in open(HERE / f"model/facts{name[-1]}.jsonl", encoding="utf-8")]; out = facts(q, 1000, F) + events(q, 1000)
if os.environ.get("ASK_LOG"): open(os.environ["ASK_LOG"], "a", encoding="utf-8").write(json.dumps({"q": qid, "w": words, "bytes": sum(len(l.encode()) for l in out)}, ensure_ascii=False) + "\n")
print("\n".join(out) or "nothing found")
