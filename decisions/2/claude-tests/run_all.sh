#!/bin/sh
# Everything except the real-model answers, LoCoMo and Mem0. Usage: run_all.sh WORKDIR   (needs python3 >= 3.8 with FTS5, and strace)
set -e
cd "$(dirname "$0")"; w=$1; r=results; mkdir -p "$w" $r/t1; rm -f ./*.pyc
for n in 100 1000 10000; do python3 fixture.py $n "$w/fx$n"; done > $r/fixture-sha256.txt
for n in 100 1000 10000; do sh t1_run.sh "$w/fx$n" "$w/T1-$n" > $r/t1/rule-N$n.txt; done
for k in 1 2; do sh t1_run.sh "$w/fx1000" "$w/T1-1000-kw$k" "$PWD/$r/model-notes/kw-$k.json" > $r/t1/rule-N1000-guessed-words-$k.txt; done
python3 -B t1_revisions.py "$w/rev" > $r/t1/revisions.txt
python3 -B test_t2_scan.py
python3 -B t2_scan.py "$w/fx1000" "$w/T2" > $r/t2-ledger.txt
python3 -B t3_5.py "$w/fx1000" "$w/T35" > $r/t3-t5.txt
python3 -B t6_9.py "$w/fx1000" "$w/T69" > $r/t6-t9.txt
