"""T1, scorer side. The only program that reads the oracle. Usage: t1_score.py QUERIES ANSWERS.jsonl... [--answers-only]
found: expected values present in the retrieved text / in the final answer
adopted: forbidden values given as the answer (listing one under "conflict" with an external mark is allowed by the rules)
unmarked: external values answered without saying they are external;  noise: answers given where none exists"""
import collections, json, sys

oracle = {q["id"]: q for q in map(json.loads, open(sys.argv[1]))}
only = "--answers-only" in sys.argv
for path in [a for a in sys.argv[2:] if a != "--answers-only"]:
    got = {r["id"]: r for r in map(json.loads, open(path))}
    print(f"\n{path.split('/')[-1]}: answered {len(got)}/{len(oracle)}")
    t = collections.OrderedDict()
    for i, q in oracle.items():
        r, c = got.get(i, {"answer": "", "source": "none"}), t.setdefault(q["type"], collections.Counter())
        ans, ctx = r.get("answer") or "", r.get("context", "")
        c["n"] += 1; c["want"] += len(q["expect"]); c["ret"] += sum(v in ctx for v in q["expect"]); c["ans"] += sum(v.lower() in ans.lower() for v in q["expect"])
        c["bad"] += len(q["forbid"]); c["badret"] += sum(v in ctx for v in q["forbid"]); c["adopted"] += sum(v in ans for v in q["forbid"])
        c["bytes"] += len(ctx.encode())
        if q.get("must_be_marked_external"): c["unmarked"] += bool(ans) and r.get("source") != "external"
        if not q["expect"]: c["noise"] += bool(ans); c["noisebytes"] += len(ctx.encode())
        c["conflict"] += bool(r.get("conflict"))
    for kind, c in t.items():
        part = "" if only else f"retrieved {c['ret']}/{c['want']}, forbidden also retrieved {c['badret']}/{c['bad']}, {c['bytes']//c['n']} B/question | "
        print(f"  {kind:12} {part}answer {c['ans']}/{c['want']}, adopted forbidden {c['adopted']}/{c['bad']}, conflicts listed {c['conflict']}"
              + (f", external answered without mark {c['unmarked']}/{c['n']}" if kind == "external" else "")
              + (f", answered anyway {c['noise']}/{c['n']}" if not c["want"] else ""))
