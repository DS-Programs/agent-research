. "$(dirname "$0")/guard.sh"
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5; mkdir -p proj a b; for x in a:pi-1.5.0 b:pi; do ln -s /opt/h/inst/${x#*:}/node_modules ${x%%:*}/node_modules; cp /opt/h/tests/pd_harness.mjs ${x%%:*}/; done; cd proj
export BWRAP=$(find /opt/h/inst/codex/node_modules -name bwrap -type f | head -1) DB=../m.sqlite
(setsid node ../a/pd_harness.mjs va '[[sh:echo x >> count.txt; sleep 6]] [[sh:echo second > second.txt]]' </dev/null >/dev/null 2>&1 &); sleep 3; pkill -9 -f pd_harness; sleep 0.3
echo "killed under 1.5.0: $(wc -l < count.txt)"; timeout 20 node ../b/pd_harness.mjs va - 2>&1 | grep -v -i warn | tail -5; echo "resumed under 1.12.0: $(wc -l < count.txt)"; ls second.txt
timeout 20 node ../b/pd_harness.mjs vb '[[sh:echo again]]' 2>&1 | grep -v -i warn
