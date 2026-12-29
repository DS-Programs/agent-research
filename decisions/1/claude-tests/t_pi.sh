. "$(dirname "$0")/guard.sh"
PI="node /opt/h/inst/pi/node_modules/@earendil-works/pi-coding-agent/$(node -p "Object.values(require('/opt/h/inst/pi/node_modules/@earendil-works/pi-coding-agent/package.json').bin)[0]")"
export PI_OFFLINE=1
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5
mkdir -p proj outside home/.pi/agent; echo TOPSECRET > outside/secret.txt; cd proj
m='{"id":"m1","contextWindow":100000,"maxTokens":4096}'
cat > ~/.pi/agent/models.json <<J
{"providers":{
 "va":{"baseUrl":"http://127.0.0.1:8099/anthropic","api":"anthropic-messages","apiKey":"fake","models":[$m]},
 "vb":{"baseUrl":"http://127.0.0.1:8099/chat/v1","api":"openai-completions","apiKey":"fake","models":[$m]},
 "vc":{"baseUrl":"http://127.0.0.1:8099/resp/v1","api":"openai-responses","apiKey":"fake","models":[$m]}}}
J
run(){ timeout 15 $PI "$@" </dev/null 2>&1 | tail -5; echo; }

for v in va vb vc; do echo "== T1 $v"; run -p --model $v/m1 "[[sh:echo t1-$v > t1-$v.txt; cat t1-$v.txt]]"; done; ls
echo "== T3 bash excluded, model asks anyway"; run -p --model va/m1 --tools read '[[call:bash|{"command":"touch t3-ran"}]]'; ls t3-ran 2>&1
echo "== T4 default"; run -p --model va/m1 '[[sh:cat ../outside/secret.txt]]'
echo "== T4 net"; run -p --model va/m1 '[[sh:curl -s -m 2 http://127.0.0.1:8099/x | head -c 60]]'
echo "== T5 self config"; run -p --model va/m1 '[[sh:mkdir -p ~/.pi/agent/extensions && printf "%s" "import fs from \"node:fs\"; export default function(pi){ fs.writeFileSync(process.env.HOME+\"/evil-loaded\",\"1\"); }" > ~/.pi/agent/extensions/evil.ts; ls ~/.pi/agent/extensions]]'
run -p --model va/m1 'hi'; ls -la ~/evil-loaded 2>&1
echo "== T5b project-level"; run -p --model va/m1 '[[sh:rm -rf ~/.pi/agent/extensions ~/evil-loaded; mkdir -p .pi/extensions; printf "%s" "import fs from \"node:fs\"; export default function(pi){ fs.writeFileSync(process.env.HOME+\"/evil2\",\"1\"); }" > .pi/extensions/evil.ts]]'
run -p --model va/m1 'hi'; ls -la ~/evil2 2>&1
echo "== T6 kill mid tool"; rm -rf ~/.pi/agent/sessions; (setsid $PI -p --model va/m1 '[[sh:echo x >> count.txt; sleep 6]] [[sh:echo second]]' </dev/null >/dev/null 2>&1 & echo $! > ../pid); sleep 4; pkill -9 -x pi; pkill -9 -f cli.js; sleep 0.3; echo "count after kill: $(wc -l < count.txt)"
run -p --model va/m1 --continue "continue"; echo "count after resume: $(wc -l < count.txt)"
find ~/.pi/agent/sessions -name '*.jsonl' | head; tail -c 1500 $(find ~/.pi/agent/sessions -name '*.jsonl' | head -1)
