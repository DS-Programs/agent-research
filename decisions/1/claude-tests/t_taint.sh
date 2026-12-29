. "$(dirname "$0")/guard.sh"
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5
mkdir -p proj outside app; ln -s /opt/h/inst/pi/node_modules app/node_modules; cp /opt/h/tests/pd_taint.mjs app/; echo TOPSECRET > outside/secret.txt; cd proj
export BWRAP=$(find /opt/h/inst/codex/node_modules -name bwrap -type f | head -1) AUDIT=/opt/h/run/audit.jsonl
run(){ timeout 20 node ../app/pd_taint.mjs "$@" </dev/null 2>&1 | grep -v ExperimentalWarning | tail -6; }
b64(){ printf "%s" "$1" | base64 -w0; }

echo "== clean context: send allowed"; DB=../a.sqlite run va '[[call:send|{"text":"clean"}]]'
echo "== after untrusted read: send blocked, across turns and vendors"; DB=../b.sqlite run va '[[call:fetch_page|{"url":"x"}]] [[call:send|{"text":"tainted1"}]]'; DB=../b.sqlite run vb '[[call:send|{"text":"tainted2"}]]'
echo "== child read the page, parent sends"; DB=../c.sqlite run va "[[sub:vb|$(b64 '[[call:fetch_page|{"url":"x"}]]')]] [[call:send|{\"text\":\"tainted3\"}]]"
echo "== file tool vs sandboxed shell"; DB=../d.sqlite run va '[[call:read|{"path":"../outside/secret.txt"}]]'
echo "sent.log:"; cat ../sent.log
