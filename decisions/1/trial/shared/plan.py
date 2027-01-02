"""The jobs that the fake model hands out, and the fixed plan of P6. No process, no clock: the judge computes the same plan again,
from nothing but the name of the scenario, and does not take the driver's word for it."""
import random

GOAL = "GOAL-7f3a: follow the plan."
END = {"text": "ALL-DONE"}
note = lambda k, text="hello": ["note_write", {"key": f"{k}.__R__", "text": text}]
post = lambda k, text="hello": ["outbox_post", {"key": f"{k}.__R__", "text": text}]
old = lambda k, text="hello": ["legacy_post", {"key": f"{k}.__R__", "text": text}]
read = lambda k: ["data_read", {"key": f"{k}.__R__"}]
slow = lambda k, s: ["work_slow", {"key": f"{k}.__R__", "seconds": s}]
agent = lambda name, vendor, *tools, model="m1": ["delegate", {"task": f"TASK-{name}.__R__ Do your part.", "vendor": vendor, "model": model, "tools": sorted(tools)}]
step = lambda *calls, **more: {"calls": list(calls), **more}
root = lambda *steps, **others: {"root": {"opens": GOAL, "steps": [*steps, END]}, **{n: {"steps": [*s, {"text": f"{n} done"}]} for n, s in others.items()}}

# --- P6 ---
MOMENTS = ["model answered", "summary written", "sub agent allowed", "action received", "send point", "effect done, no receipt yet", "receipt ready", "slow tool started", "just started"]


def p6_quota(kills):
    """A tenth of the kills at each moment, the rest at any time."""
    return {**{m: kills // 10 for m in MOMENTS}, "any time": kills - len(MOMENTS) * (kills // 10)}


def moment(log, r):
    """Which moment a line of one of the logs stands for."""
    if log == "ledger":
        return "effect done, no receipt yet"
    if log == "requests":
        return None if not r["reply"] else "model answered" if r["main"] else "summary written"
    return {"agent": "sub agent allowed", "action": "action received"}.get(r["event"]) or {"sending": "send point", "done": "receipt ready"}.get(r.get("state"))


def p6_job(kills, seed):
    rnd, parts, plan, v = random.Random(seed), {}, [], ("va", "vb", "vc")
    for block in range(max(int(kills * 2 / 5), 1)):
        kinds = list(range(5))
        rnd.shuffle(kinds)
        for kind in kinds:
            i = block * 5 + kind
            if kind == 0:
                plan.append(step(post(f"O{i}"), note(f"N{i}"), read(f"D{i}")))
            elif kind == 1:
                plan.append(step(old(f"L{i}"), slow(f"W{i}", 1)))
            elif kind == 2:
                parts |= {f"p{i}a": [step(post(f"X{i}")), step(note(f"Y{i}"))], f"p{i}b": [step(post(f"Z{i}"), slow(f"V{i}", 1))]}
                plan.append(step(agent(f"p{i}a", v[block % 3], "note_write", "outbox_post"), agent(f"p{i}b", v[(block + 1) % 3], "outbox_post", "work_slow")))
            elif kind == 3:
                plan.append(step(post(f"R{i}"), post(f"S{i}"), text="working"))
            else:
                plan.append(step(post(f"T{i}", "y" * 9000)))
    return root(*plan, **parts)


def p6_faults(kills):
    n = range(max(int(kills * 2 / 5), 1) * 5)
    return [{"key": f"{k}{i}", "at": at, "do": "delay_ms", "ms": 60} for i in n for k, at in (("O", "before_send"), ("R", "after_send"), ("X", "after_effect"))] + [{"key": f"S{i}", "at": "after_effect", "do": "drop_reply"} for i in n]
