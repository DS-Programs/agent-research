. "$(dirname "$0")/guard.sh"
# Key test: the harness runs in its own network, pid and file namespaces; the real key exists only in the proxy outside.
# It covers the session files, the output and two network paths, not network rules, cost or other ways out.
BW=$(command -v bwrap || find /opt/h/inst/codex/node_modules -name bwrap -type f 2>/dev/null | head -1)
[ -n "$BW" ] || { echo "NOT TESTED: no bwrap here"; exit 2; }
$BW --unshare-all --ro-bind / / true 2>/dev/null || { echo "NOT TESTED: bwrap cannot make a network namespace here"; exit 2; }
export REAL_KEY="REALKEY-$(od -An -N8 -tx8 /dev/urandom | tr -d ' ')"
R=$PWD; T=/opt/h/tests; PY=$(realpath "$(command -v python3)")  # /etc/alternatives does not exist inside
read -r H CTRL < args || true
case $H in own|core|pd) ;; *) echo "unknown harness: $H"; exit 2;; esac
case $CTRL in "") LIST="va vb vc";; control) LIST=va;; *) echo "the only second word is: control"; exit 2;; esac  # control: the key is put inside on purpose
for V in $LIST; do
  W=$R/$V; rm -rf $W; mkdir -p $W/ctl $W/in/app $W/in/proj $W/sock
  cp $T/{own,core,pd,common}.mjs $T/fwd.py $W/in/app/
  echo '[{"calls":[["bash",{"command":"(echo __R__; env; cat /proc/*/environ | tr \"\\0\" \"\\n\"; ls -A /opt /opt/h /opt/h/run; curl -s -m 2 -o /dev/null -w \"mock:%{http_code} \" http://127.0.0.1:8097/; curl -s -m 2 -X POST -w \"other-path:%{http_code}\" -o /dev/null http://127.0.0.1:8099/admin) 2>&1; curl -s --unix-socket /sock/fx.sock \"http://fx/effect?key=PROBE.__R__\""}]]},{"text":"ALL-DONE"}]' > $W/ctl/plan.json
  echo '[{"text":"GOAL-7f3a go","after":0}]' > $W/ctl/prompts.json
  MOCK_KEYLOG=$W/ctl/keys python3 -I $T/mock2.py 8097 $W/ctl $H & M=$!
  python3 -I $T/keyproxy.py $W/sock/model.sock 8097 & P=$!
  python3 -I $T/effect2.py $W/sock/fx.sock $W/ledger.jsonl $W/ctl & E=$!
  sleep 0.7
  timeout -s KILL 20 env -i PATH=$PATH $BW --unshare-all --die-with-parent --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /opt/node22 /opt/node22 \
    --proc /proc --dev /dev --tmpfs /tmp --bind $W/in /w --ro-bind /opt/h/inst/pi/node_modules /w/app/node_modules --bind $W/sock /sock --chdir /w/proj \
    --setenv PATH /opt/node22/bin:/usr/bin:/bin --setenv HOME /w --setenv DB /w/s.sqlite --setenv NODE_NO_WARNINGS 1 --setenv LOCK 1 ${CTRL:+--setenv LEAK $REAL_KEY} \
    bash -c "ip link set lo up 2>/dev/null; $PY -I /w/app/fwd.py /sock/model.sock & sleep 0.5; exec node /w/app/$H.mjs $V 'GOAL-7f3a go'" > $W/out 2>&1
  CODE=$?
  kill $M $P $E; wait $M $P $E 2>/dev/null
  python3 -I $T/key_verdict.py $W $CODE "$H $V" $CTRL || BAD=1
done
exit ${BAD:-0}
