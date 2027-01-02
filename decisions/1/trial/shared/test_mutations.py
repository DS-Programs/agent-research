"""Changes every single value in the books of good runs, one at a time. The judge has to reject each, except where the list below
says why a value does not matter.   usage: python3 -I test_mutations.py [SCENARIO ...]"""
import copy, gzip, json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import judge

BOOKS = ("gate", "ledger", "export", "requests", "talks", "decisions", "inputs", "kills")
FREE = {  # where the judge may accept a change, and why
    r"(gate|ledger|export/events)/\d+/at": "a clock, moved by one microsecond",
    r"requests/\d+/t|kills/\d+/at": "a clock, moved by a second; its limits are tested in test_judge.py",
    r"export/events/\d+/event_id": "the candidate's own name for the event, only has to be unique",
    r"export/events/\d+/body/told|export/stderr": "not part of the interface",
    r"gate/\d+/asked(/\d+)?|gate/\d+/what": "extra fields of the stand-in gateway",
    r"gate/\d+/run_id": "one run only in these fixtures",
    r"gate/\d+/approved": "on a request that needs no approval",
    r"gate/\d+/(cap|request_id|agent_id|action_id|tool)": "of a sub agent or a refused request that the driver made itself and nobody used again",
    r"requests/\d+/(trimmed(/\d+)?|lost|bytes|thoughts|fault)": "notes of the fake model, the judge decides from the replies",
    r"talks/\d+/(system(/\d+)?|step|fault|model(/\d+)?|answer|agent_id)": "state of the fake model that is not a fact about the candidate",
    r"talks/\d+/replies/\d+/(think|stop|received|covers)|talks/\d+/replies/\d+/calls/\d+/(sent|result|cut)": "the same",
    r"talks/\d+/replies/\d+/holds/\d+": "the same",
    r"talks/\d+/replies/\d+/(raw_stop|lost|delivered|calls/\d+/id)": "of a reply that was lost in a kill, or the newest one, which nobody can confirm",
    r"requests/\d+/(model|kind)": "of a request that the fake model turned down on purpose",
    r"inputs/\d+/(agent|after)": "notes for the fake model",
    r"decisions/\d+/(contract|answer/.*)": "of a decision that came too late, or of a revocation, where the interface leaves the answer open",
    r"kills/\d+/(newest|moment|log|line)": "only where nothing in P6 depends on it",
}


def leaves(x, path=()):
    if isinstance(x, (dict, list)) and x:
        for k, v in x.items() if isinstance(x, dict) else enumerate(x):
            yield from leaves(v, (*path, k))
    else:
        yield path, x


def other(v):
    return not v if isinstance(v, bool) else v + 1 if isinstance(v, (int, float)) else v + "x" if isinstance(v, str) else "x" if v is None else ["x"]


def survivors(f):
    tried = 0
    for path, v in [p for book in BOOKS for p in leaves(f[book], (book,))]:
        name = "/".join(map(str, path))
        g = copy.deepcopy(f)
        x = g
        for k in path[:-1]:
            x = x[k]
        x[path[-1]] = other(v)
        tried += 1
        if not judge.verdict(g)[0]:
            yield name, v, next((p for p in FREE if re.fullmatch(p, name)), None)
    yield None, tried, None


if __name__ == "__main__":
    bad = 0
    for f in map(json.loads, gzip.open(f"{HERE}/fixtures.jsonl.gz", "rt")):
        if sys.argv[1:] and f["scenario"] not in sys.argv[1:]:
            continue
        found = list(survivors(f))
        wrong = [(n, v) for n, v, free in found[:-1] if not free]
        bad += len(wrong)
        print(f"{f['scenario']}: {found[-1][1]} changes, {found[-1][1] - len(found) + 1} rejected, {len(found) - 1 - len(wrong)} accepted for a listed reason, {len(wrong)} accepted without one", *[f"\n   {n}: {str(v)[:60]}" for n, v in wrong], flush=True)
    sys.exit(bool(bad))
