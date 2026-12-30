"""How far can a score gate be trusted? Pure simulation, stdlib only, no model.

usage: python3 gate.py [REPEATS]
Every task has its own chance of passing. Each round a proposer offers one change; a gate decides whether to keep it.
Changes come in three kinds:
  noise    no real effect
  real     helps or hurts every task a little (mean 0, sd 3 points)
  memorize fixes 3 of the tasks the proposer was shown, and costs 1 point on every other task
"claimed" is the gain on the tests the gate used. "true" is the gain in expected pass rate on tasks nobody tuned for: the change to every
task's chance, after chances are kept between 2% and 98%. A "drop" below is what every task's chance is lowered by, before that limit.
Gates:
  same      score on the visible tasks, keep if higher
  split     visible and a second fixed set, keep if neither drops and one rises
  fresh     like split, but the second set is drawn anew each round
  margin    like fresh, but the second set must rise by more than 1.64 standard errors of a paired difference
  always    keep everything (no gate)
"""
import json, random, statistics as st, sys

REPEATS = int(sys.argv[1]) if len(sys.argv) > 1 else 200
clip = lambda p: min(0.98, max(0.02, p))


def world(rng, n):
    return [clip(rng.gauss(0.55, 0.25)) for _ in range(n)]


GRID = [clip(st.NormalDist(0.55, 0.25).inv_cdf((i + 0.5) / 4000)) for i in range(4000)]  # the same kind of tasks as world(), without luck


def expected(shift):
    return st.fmean(clip(b + shift) for b in GRID)


def score(rng, base, shift, extra, runs):
    """List of observed pass rates, one per task."""
    return [sum(rng.random() < clip(b + shift + extra.get(i, 0)) for _ in range(runs)) / runs for i, b in enumerate(base)]


def run(rng, gate, rounds, n, runs, memorize):
    visible, fixed = world(rng, n), world(rng, n)
    shift, extra = 0.0, {}
    cur_v, cur_f = score(rng, visible, 0, {}, runs), score(rng, fixed, 0, {}, runs)
    first_v = sum(cur_v) / n
    first_f = sum(cur_f) / n
    kept = harmful = 0
    for _ in range(rounds):
        r = rng.random()
        d, ex = 0.0, {}
        if r < memorize:
            d, ex = -0.01, {i: 0.9 for i in sorted(range(n), key=lambda i: cur_v[i])[:3]}
        elif r < memorize + (1 - memorize) / 2:
            d = rng.gauss(0, 0.03)
        new_extra = {**extra, **ex}
        v = score(rng, visible, shift + d, new_extra, runs)
        up_v = sum(v) - sum(cur_v)
        if gate == "always":
            ok = True
        elif gate == "same":
            ok = up_v > 0
        else:
            if gate == "split":
                f, old = score(rng, fixed, shift + d, {}, runs), cur_f
            else:
                other = world(rng, n)
                f, old = score(rng, other, shift + d, {}, runs), score(rng, other, shift, {}, runs)
            diff = [a - b for a, b in zip(f, old)]
            up_f = sum(diff)
            if gate == "margin":
                ok = up_v >= 0 and up_f / n > 1.64 * (st.pstdev(diff) / n ** 0.5) and up_f > 0
            else:
                ok = up_v >= 0 and up_f >= 0 and max(up_v, up_f) > 0
        if ok:
            kept += 1
            harmful += d < 0
            shift, extra, cur_v = shift + d, new_extra, v
            if gate == "split":
                cur_f = f
    claimed = sum(cur_v) / n - first_v
    if gate == "split":
        claimed = (claimed + sum(cur_f) / n - first_f) / 2
    return claimed * 100, (expected(shift) - expected(0)) * 100, kept, harmful, shift < -0.0001


def main():
    for memorize in (0.0, 0.3):
        for n, runs in ((30, 1), (30, 3), (100, 3)):
            for gate in ("always", "same", "split", "fresh", "margin"):
                rng = random.Random(f"{memorize}/{n}/{runs}/{gate}")
                rs = [run(rng, gate, 30, n, runs, memorize) for _ in range(REPEATS)]
                m = [round(st.mean(x), 2) for x in zip(*rs)]
                print(json.dumps({"memorizing_share": memorize, "tasks": n, "runs_per_task": runs, "gate": gate, "rounds": 30, "claimed_gain": m[0], "true_gain": m[1],
                                  "kept": m[2], "kept_harmful": m[3], "ended_worse_than_start": round(sum(r[4] for r in rs) / REPEATS, 2)}))
    # How often does a paired comparison notice a real change of this size?
    for drop in (0.05, 0.10, 0.20):
        for n in (30, 100, 300):
            rng = random.Random(f"power/{drop}/{n}")
            hit = 0
            for _ in range(REPEATS * 2):
                w = world(rng, n)
                a, b = score(rng, w, 0, {}, 1), score(rng, w, -drop, {}, 1)
                diff = [x - y for x, y in zip(a, b)]
                hit += sum(diff) / n > 1.64 * (st.pstdev(diff) / n ** 0.5)
            print(json.dumps({"question": "is a real drop noticed", "set_drop_points": drop * 100, "expected_drop_points": round((expected(0) - expected(-drop)) * 100, 1), "tasks": n, "noticed": round(hit / (REPEATS * 2), 2)}))


main()
