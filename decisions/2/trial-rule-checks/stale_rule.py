"""Stale-answer threshold for step 1 of the memory trial, same assumptions as trial_rules.py (no real model).
Conditional: 30 stale questions, at most 1 more; 1 to 3 more adds 30 and allows 2 of 60; more loses. Fixed: always 60, at most K more.
All with 3 runs per question, 100 questions in the total score, the 30 extra ones only in the stale count."""
import json, random, sys
R = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
beta = lambda r, p, s: r.betavariate(p * s, (1 - p) * s)
shift = lambda q, a, b: q + (1 - q) * (b - a) / (1 - a) if b >= a else q * b / a
def run(r, pa, pb, save, sa, sb, het, steady, n):
    "n questions, 3 runs; the first 60 (30 + 30 spare) can be stale. -> difference in score over the first 100, lookups saved, stale differences for the first 30, 60 and all spare blocks"
    A = B = QA = QB = 0; X = []
    for i in range(n):
        q = beta(r, pa, steady); w = beta(r, pb, steady) if r.random() < het else shift(q, pa, pb); base = r.lognormvariate(1.2, .5); own = r.lognormvariate(0, .3); spare = 30 <= i < n - 70; d = 0
        for _ in range(3):
            a, b = r.random() < q, r.random() < w
            if i < n - 70: d += ((not b) and r.random() < sb) - ((not a) and r.random() < sa)
            if not spare:
                A += a; B += b; QA += base * r.lognormvariate(0, .4); QB += base * own * (1 - save) * r.lognormvariate(0, .4) / 1.046
        if i < n - 70: X.append(d / 3)
    return (B - A) / 3, 1 - QB / QA, X
CASES = {"same, 40% fewer lookups": (.85, .85, .4, .33, .33), "+5": (.85, .90, 0, .33, .33), "+10": (.85, .95, 0, .33, .33), "+5, 40% fewer": (.85, .90, .4, .33, .33), "-5, 40% fewer": (.85, .80, .4, .33, .33),
 "same, 40% fewer, stale twice as often": (.85, .85, .4, .33, .67), "same, 40% fewer, stale three times as often": (.85, .85, .4, .33, 1), "+5, 40% fewer, stale twice as often": (.85, .90, .4, .33, 1)}
def rules(X):
    a, b = sum(X[:30]), sum(X[:60]); return {"conditional": a <= 1 or (a <= 3 and b <= 2), "60, +1": b <= 1, "60, +2": b <= 2, "60, 0": b <= 0, "120, +2": sum(X) <= 2, "120, +4": sum(X) <= 4}
for name, c in CASES.items():
    for het, steady in ((0, 1), (.2, .3), (.3, 1)):
        r = random.Random(f"{name}{het}{steady}"); w = {}; more = 0
        for _ in range(R):
            d, s, X = run(r, *c, het, steady, 190); good = d >= 5 or (d >= -2 and s >= .25); more += good and 1 < sum(X[:30]) <= 3
            for k, v in rules(X).items(): w[k] = w.get(k, 0) + (good and v)
            w["score and lookups only"] = w.get("score and lookups only", 0) + good
        print(json.dumps({"case": name, "het": het, "steady": steady, **{k: round(v / R, 2) for k, v in w.items()}, "spare needed": round(more / R, 2)}), flush=True)
