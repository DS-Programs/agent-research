. "$(dirname "$0")/guard.sh"
IFS=' ' read -r H CASES < /opt/h/run/args
for c in $CASES; do
  case $c in *:*) python3 -I /opt/h/tests/pilot.py $H ${c%:*} ${c#*:} || BAD=1;; *) python3 -I /opt/h/tests/pilot.py $H $c || BAD=1;; esac
done
exit ${BAD:-0}
