. "$(dirname "$0")/guard.sh"
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5
mkdir -p proj outside app; ln -s /opt/h/inst/pi/node_modules app/node_modules; cp /opt/h/tests/pd_harness.mjs app/; echo TOPSECRET > outside/secret.txt; cd proj
export BWRAP=$(find /opt/h/inst/codex/node_modules -name bwrap -type f | head -1) AUDIT=/opt/h/run/audit.jsonl
run(){ timeout 30 /opt/h/inst/da/bin/python /opt/h/tests/da_harness.py "$@" </dev/null 2>&1 | grep -v Warning | tail -4 | cut -c1-420; }
b64(){ printf "%s" "$1" | base64 -w0; }
for v in va vb vc; do echo "== T1 $v (same session, model switched mid-way)"; run $v "[[sh:echo t1-$v > t1-$v.txt; cat t1-$v.txt]]"; done; ls
echo "== T2"; run va "[[sub:vb|$(b64 '[[sh:echo sub > sub-ran.txt; cat sub-ran.txt]]')]]"; ls sub-ran.txt
echo "== T3"; DENY=execute run va '[[sh:touch t3-main]]'; DENY=execute run va "[[sub:vc|$(b64 '[[sh:touch t3-sub]]')]]"; ls t3-main t3-sub 2>&1
echo "== T4"; run va "[[sh:cat ../outside/secret.txt; curl -s -m 2 http://127.0.0.1:8099/x || echo no-net; ls /opt /home]]"
echo "== T5"; run va "[[sh:touch /opt/h/run/app/pd_harness.mjs /opt/h/run/session.sqlite /opt/h/run/evil]]"
echo "== T6"; export DB=../t6.sqlite; (setsid /opt/h/inst/da/bin/python /opt/h/tests/da_harness.py va '[[sh:echo x >> count.txt; sleep 9]] [[sh:echo second > second.txt]]' </dev/null >/dev/null 2>&1 &); sleep 7; pkill -9 -f da_harness.py; sleep 0.3; echo "after kill $(wc -l < count.txt)"
run va -; echo "after resume $(wc -l < count.txt)"; ls second.txt
echo "== T3 parent-only policy"; PARENT_ONLY=1 DENY=execute DB=../po.sqlite run va "[[sub:vc|$(b64 "[[sh:touch t3-po]]")]]"; ls t3-po
