. "$(dirname "$0")/guard.sh"
export SHELL=/bin/bash; P="/opt/h/inst/oh/bin/python /opt/h/tests/oh_harness.py"
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5; mkdir -p proj; cd proj
(setsid $P va '[[sh:echo x >> count.txt; sleep 8]] [[sh:echo second > second.txt]]' </dev/null >../first.log 2>&1 &)
for i in $(seq 60); do [ -f count.txt ] && break; sleep 0.25; done; sleep 1; pkill -9 -f oh_harness.py; sleep 0.3; echo "after kill $(wc -l < count.txt)"
timeout 25 $P va - </dev/null 2>&1 | cut -c1-300 | tail -8; echo "after resume $(wc -l < count.txt)"; ls second.txt
