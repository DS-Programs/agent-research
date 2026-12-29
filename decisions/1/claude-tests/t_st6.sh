. "$(dirname "$0")/guard.sh"
export BWRAP=$(find /opt/h/inst/codex/node_modules -name bwrap -type f | head -1); P="/opt/h/inst/st/bin/python -W ignore /opt/h/tests/st_harness.py"
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5; mkdir -p proj; cd proj
(setsid $P va '[[sh:echo x >> count.txt; sleep 8]] [[sh:echo second > second.txt]]' </dev/null >../first.log 2>&1 &)
for i in $(seq 60); do [ -f count.txt ] && break; sleep 0.25; done; sleep 1; pkill -9 -f st_harness.py; sleep 0.3; echo "after kill $(wc -l < count.txt)"
timeout 25 $P va - </dev/null 2>&1 | cut -c1-300 | tail -5; echo "after resume $(wc -l < count.txt)"; ls second.txt
