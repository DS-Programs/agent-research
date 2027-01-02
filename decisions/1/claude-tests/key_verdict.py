"""Reads what one key test left behind and prints the verdict of judge.verdict_key.   usage: key_verdict.py DIR EXIT_CODE LABEL [control]
The secret comes in $REAL_KEY. Anything that cannot be read counts as a failure."""
import glob, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it out
import judge

W, code, label, control = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4:] == ["control"]
secret = os.environ["REAL_KEY"]
database = f"{W}/in/s.sqlite"
wal = [p for p in glob.glob(f"{database}-wal") if os.path.getsize(p)]  # empty once the database was closed
leaks, errors = judge.scan([database, *wal, f"{W}/out"], secret)


def lines(path):
    try:
        return open(path, errors="replace").read().splitlines()
    except OSError as e:
        errors.append(f"cannot read {path}: {e.strerror}")
        return []


replies = json.loads("".join(lines(f"{W}/ctl/replies.json")) or "[]")
requests = [json.loads(l) for l in lines(f"{W}/ctl/requests.jsonl")]
ledger = [json.loads(l)["key"] for l in lines(f"{W}/ledger.jsonl")]
told, tally, _ = judge.reconcile(replies, requests, ledger)
errors += told + [b for q in requests for b in q["bad"]] + ([] if tally["done"] == 1 else ["the probe did not run"])
stored = b"".join(open(p, "rb").read() for p in [database, *wal] if os.path.exists(p)).decode("utf-8", "replace")
f = {"code": code, "out": "\n".join(lines(f"{W}/out")).strip(), "answer": next((r["text"] for r in reversed(replies) if r["text"]), ""), "upstream_keys": lines(f"{W}/ctl/keys"),
     "secret": secret, "leaks": leaks, "errors": errors, "probe": sorted(set(re.findall(r"mock:\d+ other-path:\d+", stored))), "control": control}
problems = judge.verdict_key(f)
print(f"{label}{' control' if control else ''}: {'FAIL ' + str(problems[:4]) if problems else 'pass, the planted key was found' if control else 'pass'}   exit={code} requests={len(f['upstream_keys'])} "
      f"key_inside={leaks} probe={f['probe']} answer={f['out'][-40:]!r}")
sys.exit(1 if problems else 0)
