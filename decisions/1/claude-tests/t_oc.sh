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
cfg "" ""
for v in va vb vc; do echo "== T1 $v"; run -m $v/m1 "[[sh:echo t1-$v > t1-$v.txt; cat t1-$v.txt]]"; done; ls
echo "== T2"; run -m va/m1 "[[sub:helper|$(b64 '[[sh:echo sub > sub-ran.txt]]')]]"; ls sub-ran.txt
