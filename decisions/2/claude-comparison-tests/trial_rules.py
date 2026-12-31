"""How often does each trial rule of section 5 let B win? Simulation with assumed rates, no real model.
Differs from a simpler model in three ways: the arms really differ per question (het = share of questions where B's chance is
unrelated to A's), out-of-date answers are a part of the wrong answers, and both vendors do the same tasks in step 2."""
import json, random, sys
R = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
def beta(r, p, s): return r.betavariate(p * s, (1 - p) * s)
def shift(q, pa, pb): return q + (1 - q) * (pb - pa) / (1 - pa) if pb >= pa else q * pb / pa
def step1(r, pa, pb, save, stale_a, stale_b, runs, het, steady, n=100, m=30):
    A = B = X = Y = QA = QB = 0
    for i in range(n):
        q = beta(r, pa, steady); w = beta(r, pb, steady) if r.random() < het else shift(q, pa, pb); base = r.lognormvariate(1.2, .5); own = r.lognormvariate(0, .3)
        for _ in range(runs):
            a, b = r.random() < q, r.random() < w; A += a; B += b
            if i < m: X += (not a) and r.random() < stale_a; Y += (not b) and r.random() < stale_b
            QA += base * r.lognormvariate(0, .4); QB += base * own * (1 - save) * r.lognormvariate(0, .4) / 1.046
    return (B - A) / runs, 1 - QB / QA, (Y - X) / runs
RULES = {"old": lambda d, s, y: (d >= 5 or (d >= 0 and s >= .3)) and y <= 0}
for k in (1, 2, 3): RULES[f"new, {k} fewer"] = lambda d, s, y, k=k: (d >= 5 or (d >= -k and s >= .25)) and y <= 1
RULES["new, 2 fewer, stale 2"] = lambda d, s, y: (d >= 5 or (d >= -2 and s >= .25)) and y <= 2
CASES = {"same": (.85, .85, 0, .33, .33), "same, 40% fewer lookups": (.85, .85, .4, .33, .33), "+5": (.85, .90, 0, .33, .33), "+10": (.85, .95, 0, .33, .33), "+5 and 40% fewer": (.85, .90, .4, .33, .33),
         "-5, 40% fewer": (.85, .80, .4, .33, .33), "-10, 40% fewer": (.85, .75, .4, .33, .33), "same, 40% fewer, twice as often out of date": (.85, .85, .4, .33, .67)}
for het, steady in ((0, 1), (.2, .3), (.3, 1)):
    for runs in (1, 3):
        for name, c in CASES.items():
            r = random.Random(f"{het}{steady}{runs}{name}"); w = dict.fromkeys(RULES, 0)
            for _ in range(R):
                o = step1(r, *c, runs, het, steady)
                for k, f in RULES.items(): w[k] += f(*o)
            print(json.dumps({"het": het, "steady": steady, "runs": runs, "case": name, **{k: round(v / R, 2) for k, v in w.items()}}), flush=True)
print("step 2")
def step2(r, pa, pb, n, vendors, runs, het, shared):
    out = [0] * vendors
    for _ in range(n):
        q0 = beta(r, pa, 1); h = r.random() < het; w0 = beta(r, pb, 1)
        for v in range(vendors):
            if shared: q, w = q0, (w0 if h else shift(q0, pa, pb))
            else: q = beta(r, pa, 1); w = beta(r, pb, 1) if r.random() < het else shift(q, pa, pb)
            for _ in range(runs): out[v] += ((r.random() < w) - (r.random() < q)) / runs
    return out
S2 = {"each vendor 3 of 20": lambda o: min(o) >= 3, "sum 3 of 40": lambda o: sum(o) >= 3, "sum 3, none below -1": lambda o: sum(o) >= 3 and min(o) >= -1, "sum 4, none below 0": lambda o: sum(o) >= 4 and min(o) >= 0, "sum 6, none below 0": lambda o: sum(o) >= 6 and min(o) >= 0}
for shared in (True, False):
    for runs in (1, 3):
        for pb in (.5, .6, .7, .8):
            r = random.Random(f"{shared}{runs}{pb}"); w = dict.fromkeys(S2, 0)
            for _ in range(R):
                o = step2(r, .6, pb, 20, 2, runs, .2, shared)
                for k, f in S2.items(): w[k] += f(o)
            print(json.dumps({"same tasks for both": shared, "runs": runs, "files": .6, "memory": pb, **{k: round(v / R, 2) for k, v in w.items()}}), flush=True)
print("final rule, 3 runs: +5, or at most 2 fewer and 25% fewer lookups; out of date: 1 more is fine, 1 to 3 more adds 30 prepared questions and allows 2 more of 60, beyond 3 loses")
def extra(r, pa, pb, sa, sb, runs, het, steady):
    y = 0
    for _ in range(30):
        q = beta(r, pa, steady); w = beta(r, pb, steady) if r.random() < het else shift(q, pa, pb)
        for _ in range(runs): y += ((r.random() >= w) and r.random() < sb) - ((r.random() >= q) and r.random() < sa)
    return y / runs
CASES["same, out of date in 3 times as many wrong answers"] = (.85, .85, .4, .33, 1)
for het, steady in ((0, 1), (.2, .3), (.3, 1)):
    for name, c in CASES.items():
        r = random.Random(f"final{het}{steady}{name}"); ok = more = 0
        for _ in range(R):
            d, s, y = step1(r, *c, 3, het, steady)
            if not (d >= 5 or (d >= -2 and s >= .25)): continue
            if 1 < y <= 3: more += 1; y = y + extra(r, c[0], c[1], c[3], c[4], 3, het, steady) - 1
            ok += y <= 1
        print(json.dumps({"het": het, "steady": steady, "case": name, "B wins": round(ok / R, 2), "extra questions needed": round(more / R, 2)}), flush=True)
