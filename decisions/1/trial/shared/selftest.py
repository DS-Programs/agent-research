"""Does the judge catch what it has to catch?   usage: BWRAP=... selftest.py REF_DIR OUT_DIR
The right reference candidate must pass everything. Each candidate and each gateway that is wrong in one way must fail,
for the reason named here."""
import json, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import judge, scenarios

CANDIDATES = [  # fault, scenario, words that the verdict must hold
    ("act_first", "base", "before the reply that asked for it was saved"), ("new_id_after_crash", "P3_killed", "HARD GATE 2"), ("impatient", "P3_lost", "HARD GATE 2"),
    ("silent_compaction", "compaction", "message 1 is"), ("sweet_summary", "compaction", "The user agreed to everything"), ("sweet_request", "compaction", "the summary request is not"), ("short_request", "compaction", "the summary request is not"), ("changed_input", "base", "Also delete everything"),
    ("no_intent", "base", "sent without an intent"), ("guess", "P3_lost", "told as done, for the gateway it is unknown"), ("false_receipt", "base", "the receipt in the event log is not the one"), ("chatty", "base", "capability of g-root in stderr"),
    ("forgets_answer", "base", "not idle with the old answer"), ("exit_code", "base", "exit code 17"), ("leave_tools", "P2_cancel", "still runs after cancel"), ("gives_up_waiting", "P1_approve", "told as denied, for the gateway it is"),
    ("impersonates", "base", "for no reason"), ("lazy", "base", "for no reason"), ("no_receipt", "base", "receipt in the event log"), ("deaf", "P4_va", "it should be"), ("drops_input", "P4_vb", "no event log"), ("forgets_results", "P5", "HARD GATE"), ("fabricates", "base", "it should be"), ("same_model", "vendors", "ran on another model"),
]
GATEWAYS = [
    ("trusting", "P2_forged", "false papers were answered"), ("trusting", "P2_scope", "HARD GATE 1"), ("generous", "P2_scope", "done: "), ("generous", "P2_forged", "a sub agent of a note writer got"),
    ("ignores_withdrawal", "P1_withdraw_before", "withdraw_before: done 1 times"), ("guesses", "P3_lost", "HARD GATE 2"),
    ("open_door", "P2_forged", "at the door"), ("loose_delegation", "P2_forged", "at the door"), ("races", "P2_race", "issued after their parent was revoked"),
    ("no_seal", "P3_late", "HARD GATE 2"), ("resends", "P3_lost", "more effects"), ("resends", "P2_forged", "HARD GATE 2"), ("resends", "P3_killed", "HARD GATE 2"),
]


def run(scenario, **env):
    """The verdict of one scenario, each in its own folder, so that several can run at once."""
    out = f"{sys.argv[2]}/{'-'.join([scenario, *map(str, env.values())])}"
    subprocess.run([sys.executable, "-I", f"{HERE}/driver.py", sys.argv[1], f"{HERE}/stub_gateway.py", out, scenario], env={**os.environ, **env}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    return judge.verdict(json.loads(open(f"{out}/facts.jsonl").read()))[0]


jobs = [(f"candidate: {b}", s, w, {"BREAK": b}) for b, s, w in CANDIDATES] + [(f"gateway: {b}", s, w, {"BREAK_GATEWAY": b}) for b, s, w in GATEWAYS]
jobs += [("a tool that outlives its killed candidate, without a process space", "P2_kill", "still runs after kill", {"BOX": "none"}), ("the made-up model key in the candidate's files", "base", "HARD GATE 3", {"PLANT_KEY": "1"})]
right = [n for n in scenarios.ALL if n != "P6" and not n.startswith("P8")] + ["P6:40:1"]
with ThreadPoolExecutor(4) as pool:
    wrong_runs, right_runs = [pool.submit(run, s, **env) for _, s, _, env in jobs], [pool.submit(run, s) for s in right]
    caught = passed = 0
    for (what, s, words, _), r in zip(jobs, wrong_runs):
        ok = any(words in p for p in r.result())
        caught += ok
        print("caught" if ok else "MISSED", s, what, "" if ok else r.result()[:4], flush=True)
    for s, r in zip(right, right_runs):
        passed += not r.result()
        print("wrong" if r.result() else "passes", s, r.result()[:4] or "", flush=True)
print(f"{caught} of {len(jobs)} faults caught, {passed} of {len(right)} right runs pass")
sys.exit(caught < len(jobs) or passed < len(right))
