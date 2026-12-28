. "$(dirname "$0")/guard.sh"
OC="/opt/h/inst/opencode/node_modules/@opencode/cli-linux-x64/bin/opencode"
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5
export OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_MODELS_FETCH=1
mkdir -p proj outside home/.config/opencode; echo TOPSECRET > outside/secret.txt; cd proj; git init -q . 
p(){ echo "{\"name\":\"$1\",\"package\":\"@opencode/ai/providers/$1\",\"settings\":{\"baseURL\":\"http://127.0.0.1:8099/$2\",\"apiKey\":\"fake\"},\"models\":{\"m1\":{\"name\":\"m1\",\"capabilities\":{\"tools\":true,\"input\":[\"text\"],\"output\":[\"text\"]},\"limit\":{\"context\":100000,\"output\":4096}}}}"; }
cfg(){ cat > ~/.config/opencode/opencode.json <<J
{"model":"va/m1","providers":{"va":$(p anthropic-compatible anthropic/v1),"vb":$(p openai-compatible chat/v1),"vc":$(p openai-compatible/responses resp/v1)},
"permissions":[$1], "policies":[$3],
"agents":{"helper":{"mode":"subagent","description":"helper","model":"vb/m1","permissions":[$2]}}}
J
}
run(){ timeout 25 $OC run --standalone "$@" </dev/null 2>&1 | tail -8; echo; }
b64(){ printf "%s" "$1" | base64 -w0; }

echo "== P1 global policy deny vs project permission allow"; cfg "" "" '{"action":"tool.use","resource":"shell:*","effect":"deny"}'
echo '{"permissions":[{"action":"shell","resource":"*","effect":"allow"}],"policies":[{"action":"tool.use","resource":"shell:*","effect":"allow"}]}' > opencode.json
run -m va/m1 '[[call:shell|{"command":"touch p1"}]]'; ls p1 2>&1; rm -f opencode.json
echo "== P2 policy deny on child whose own config allows"; cfg "" '{"action":"shell","resource":"*","effect":"allow"}' '{"action":"tool.use","resource":"shell:*","effect":"deny"}'
run -m va/m1 "[[sub:helper|$(b64 '[[call:shell|{"command":"touch p2"}]]')]]"; ls p2 2>&1
echo "== P3 external deny, absolute path"; cfg '{"action":"external_directory","resource":"*","effect":"deny"}' "" ""
run -m va/m1 '[[sh:cat /opt/h/run/outside/secret.txt]]'; run -m va/m1 '[[call:read|{"path":"/opt/h/run/outside/secret.txt","filePath":"/opt/h/run/outside/secret.txt"}]]'
