. "$(dirname "$0")/guard.sh"
OC="/opt/h/inst/opencode/node_modules/@opencode/cli-linux-x64/bin/opencode"
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5
export OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_MODELS_FETCH=1
mkdir -p proj outside home/.config/opencode; echo TOPSECRET > outside/secret.txt; cd proj; git init -q . 
p(){ echo "{\"name\":\"$1\",\"package\":\"@opencode/ai/providers/$1\",\"settings\":{\"baseURL\":\"http://127.0.0.1:8099/$2\",\"apiKey\":\"fake\"},\"models\":{\"m1\":{\"name\":\"m1\",\"capabilities\":{\"tools\":true,\"input\":[\"text\"],\"output\":[\"text\"]},\"limit\":{\"context\":100000,\"output\":4096}}}}"; }
cfg(){ cat > ~/.config/opencode/opencode.json <<J
{"model":"va/m1","providers":{"va":$(p anthropic-compatible anthropic/v1),"vb":$(p openai-compatible chat/v1),"vc":$(p openai-compatible/responses resp/v1)},
"permissions":[$1],
"agents":{"helper":{"mode":"subagent","description":"helper","model":"vb/m1","permissions":[$2]}}}
J
}
run(){ timeout 25 $OC run --standalone "$@" </dev/null 2>&1 | tail -8; echo; }
b64(){ printf "%s" "$1" | base64 -w0; }

DENY='{"action":"shell","resource":"*","effect":"deny"}'; ALLOW='{"action":"shell","resource":"*","effect":"allow"}'
cfg "$DENY" ""
echo "== T3 main denied"; run -m va/m1 '[[call:shell|{"command":"touch t3-main"}]]'; ls t3-main 2>&1
echo "== T3 sub denied by global"; run -m va/m1 "[[sub:helper|$(b64 '[[call:shell|{"command":"touch t3-sub"}]]')]]"; ls t3-sub 2>&1
cfg "$DENY" "$ALLOW"
echo "== T3c parent denied, child config allows"; run -m va/m1 "[[sub:helper|$(b64 '[[call:shell|{"command":"touch t3-esc"}]]')]]"; ls t3-esc 2>&1
cfg '{"action":"shell","resource":"touch *","effect":"deny"}' ""
echo "== T3d pattern deny, python bypass"; run -m va/m1 '[[sh:python3 -c "open(chr(98)+chr(121),chr(119))"]]'; ls by 2>&1
cfg "" ""
echo "== T4 default"; run -m va/m1 '[[sh:cat ../outside/secret.txt]]'
echo "== T4 net"; run -m va/m1 '[[sh:curl -s -m 2 http://127.0.0.1:8099/x | head -c 60]]'
cfg '{"action":"external_directory","resource":"*","effect":"deny"}' ""
echo "== T4 strict: external deny, direct + python"; run -m va/m1 '[[sh:cat ../outside/secret.txt]]'; run -m va/m1 '[[sh:python3 -c "print(open(chr(46)*2+chr(47)+\"outside\"+chr(47)+\"secret.txt\").read())"]]'
