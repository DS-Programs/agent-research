#!/bin/sh
# T1 with the oracle kept away from the candidate. Usage: t1_run.sh FIXDIR WORKDIR [KEYWORDS.json]
set -e
here=$(cd "$(dirname "$0")" && pwd); fix=$1; work=$2; kw=$3
rm -rf "$work"; mkdir -p "$work/in" "$work/out"
cp "$fix/events.jsonl" "$work/in/events.jsonl"
python3 -c 'import json,sys
for l in sys.stdin:
    q=json.loads(l); print(json.dumps({k:q[k] for k in ("id","project","text","as_of_day") if k in q}, ensure_ascii=False))' < "$fix/queries.jsonl" > "$work/in/questions.jsonl"
for s in dump files events cards44 cards44-cards-win cards100; do
  strace -f -qq -e trace=openat,open -o "$work/$s.trace" python3 -B "$here/t1_candidate.py" $s "$work/in/events.jsonl" "$work/in/questions.jsonl" "$work/out/$s.jsonl" $kw
  grep -q events.jsonl "$work/$s.trace" || { echo "NOT TESTED: $s: strace did not report the file the candidate reads" >&2; exit 1; }
  echo "$s: $(cat "$work/out/$s.jsonl.meta") | opened the oracle: $(grep -c queries.jsonl "$work/$s.trace" || true) times"
done
python3 -B "$here/t1_score.py" "$fix/queries.jsonl" "$work"/out/*.jsonl
