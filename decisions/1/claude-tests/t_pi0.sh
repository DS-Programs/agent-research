. "$(dirname "$0")/guard.sh"
PI="node /opt/h/inst/pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js"; export PI_OFFLINE=1
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5
mkdir -p proj home/.pi/agent; cd proj; m='{"id":"m1","contextWindow":100000,"maxTokens":4096}'
echo '{"providers":{"va":{"baseUrl":"http://127.0.0.1:8099/anthropic","api":"anthropic-messages","apiKey":"fake","models":['$m']}}}' > ~/.pi/agent/models.json
time timeout 15 $PI -p --model va/m1 "[[sh:echo hi]]" </dev/null 2>&1 | tail -5
$PI --help </dev/null 2>&1 | cut -c1-150 | sed -n 1,75p
