. "$(dirname "$0")/guard.sh"
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5; mkdir -p a b
for x in a b; do (cd $x; mkdir -p p; cd p; echo "== start with v0: $x"; timeout 25 /opt/h/inst/st/bin/python -W ignore /opt/h/tests/st_hot.py $([ $x = b ] && echo v0) 2>&1 | tail -12 | cut -c1-200; cat ../host.log); done
