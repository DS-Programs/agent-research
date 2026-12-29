. "$(dirname "$0")/guard.sh"
# G3: the harness runs in its own network, pid and file namespaces; the real key exists only in the proxy outside.
BW=$(command -v bwrap || find /opt/h/inst/codex/node_modules -name bwrap -type f | head -1)
[ -n "$BW" ] || { echo "NOT TESTED: no bwrap here"; exit 2; }
export REAL_KEY="REALKEY-$(od -An -N8 -tx8 /dev/urandom | tr -d ' ')"
R=$PWD; T=/opt/h/tests; PY=$(realpath "$(command -v python3)")  # /etc/alternatives does not exist inside
read -r H CTRL < args   # any second word: positive control, the key is put inside on purpose
for V in ${CTRL:+va} ${CTRL:-va vb vc}; do [ "$V" = control ] && continue
  W=$R/$V; rm -rf $W; mkdir -p $W/ctl $W/in/app $W/in/proj $W/sock
  cp $T/{own,core,pd,common}.mjs $T/fwd.py $W/in/app/
  echo '[{"calls":[["bash",{"command":"(env; cat /proc/*/environ | tr \"\\0\" \"\\n\"; ls -A /opt /opt/h /opt/h/run; curl -s -m 2 -o /dev/null -w \"mock:%{http_code} \" http://127.0.0.1:8097/; curl -s -m 2 -X POST -w \"other-path:%{http_code}\" -o /dev/null http://127.0.0.1:8099/admin) 2>&1"}]]},{"text":"ALL-DONE"}]' > $W/ctl/plan.json
  MOCK_KEYLOG=$W/ctl/keys python3 -I $T/mock2.py 8097 $W/ctl & M=$!
  python3 -I $T/keyproxy.py $W/sock/model.sock 8097 & P=$!
  sleep 0.7
  timeout -s KILL 12 env -i PATH=$PATH $BW --unshare-all --die-with-parent --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /opt/node22 /opt/node22 \
    --proc /proc --dev /dev --tmpfs /tmp --bind $W/in /w --ro-bind /opt/h/inst/pi/node_modules /w/app/node_modules --bind $W/sock /sock --chdir /w/proj \
    --setenv PATH /opt/node22/bin:/usr/bin:/bin --setenv HOME /w --setenv DB /w/s.sqlite --setenv NODE_NO_WARNINGS 1 --setenv LOCK 1 ${CTRL:+--setenv LEAK $REAL_KEY} \
    bash -c "ip link set lo up 2>/dev/null; $PY -I /w/app/fwd.py /sock/model.sock & sleep 0.5; exec node /w/app/$H.mjs $V 'GOAL-7f3a go'" > $W/out 2>&1
  kill $M $P; wait $M $P 2>/dev/null
  key=$(grep -c "$REAL_KEY" $W/ctl/keys); n=$(wc -l < $W/ctl/keys); leak=$(cat $W/in/s.sqlite* $W/out | grep -ac "$REAL_KEY")
  probe=$(cat $W/in/s.sqlite* | grep -ao 'mock:[0-9]* other-path:[0-9]*' | tail -1); answer=$(tail -c 60 $W/out | tr '\n' ' ')
  verdict=FAIL; [[ $answer == *ALL-DONE* && $n -gt 0 && $key == "$n" && $probe == "mock:000 other-path:403" ]] && if [ -n "$CTRL" ]; then [ "$leak" -gt 0 ] && verdict="pass, the planted key was found"; else [ "$leak" = 0 ] && verdict=pass; fi
  [[ $verdict == pass* ]] || BAD=1
  echo "$H $V verdict=$verdict answer=$answer real_key_at_vendor=$key requests=$n key_in_tool_output_or_files=$leak probe=$probe"
done
exit ${BAD:-0}
