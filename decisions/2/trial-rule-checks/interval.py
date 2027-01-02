"""What if a step up also needed a 95% paired interval above zero? Same assumptions as trial_rules.py; intervals per question, runs averaged first."""
import random, statistics as st
beta = lambda r, p, s: r.betavariate(p * s, (1 - p) * s); shift = lambda q, a, b: q + (1 - q) * (b - a) / (1 - a) if b >= a else q * b / a
R = 4000
for pb in (.85, .90, .95):
    for het, steady in ((0, 1), (.2, .3), (.3, 1)):
        r = random.Random(f"{pb}{het}"); thr = both = 0; W = []
        for _ in range(R):
            d = []
            for _ in range(100):
                q = beta(r, .85, steady); w = beta(r, pb, steady) if r.random() < het else shift(q, .85, pb); d.append(sum((r.random() < w) - (r.random() < q) for _ in range(3)) / 3)
            m, s = st.mean(d) * 100, st.stdev(d) / 10 * 100; W.append(1.96 * s); thr += m >= 5; both += m >= 5 and m - 1.96 * s > 0
        print(f"true gain {round((pb-.85)*100)}, het {het}: at least 5 more {thr/R:.0%}, and interval above zero {both/R:.0%}, half width {st.mean(W):.1f}")
print("one strike on n answers with a 5% stale rate per answer:", {n: round(1 - .95 ** n, 2) for n in (15, 30, 45, 60, 180)})
