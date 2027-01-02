. "$(dirname "$0")/guard.sh"
IFS=' ' read -r H CASES < /opt/h/run/args
[ -n "${CASES// }" ] || { echo "nothing to run: args needs a harness and at least one case"; exit 2; }
rm -f facts.jsonl; N=0; BAD=0
for c in $CASES; do
  N=$((N + 1)); v=; case $c in *:*) v=${c#*:};; esac
  python3 -I /opt/h/tests/pilot.py "$H" "${c%%:*}" $v || BAD=$((BAD + 1))
done
echo "$H: $((N - BAD)) of $N cases pass"
[ "$BAD" = 0 ]
