. "$(dirname "$0")/guard.sh"
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5
mkdir -p proj app; ln -s /opt/h/inst/pi/node_modules app/node_modules; cp /opt/h/tests/pd_hot.mjs app/; cd proj
export BWRAP=$(find /opt/h/inst/codex/node_modules -name bwrap -type f | head -1)
mk(){ # name, python body, expected selftest output -> shell command writing the tool from inside the sandbox
  local m="{\"description\":\"d\",\"parameters\":{\"type\":\"object\",\"properties\":{\"x\":{\"type\":\"string\"}}},\"run\":[\"python3.13\",\"/tool/t.py\"],\"selftest\":{\"args\":{\"x\":\"a\"},\"expect\":\"$3\"}}"
  echo "[[sh:mkdir -p tools/$1; echo $(printf %s "$2" | base64 -w0) | base64 -d > tools/$1/t.py; echo $(printf %s "$m" | base64 -w0) | base64 -d > tools/$1/tool.json]]"; }
C='[[call:shout|{"x":"hi"}]]'
timeout 40 node ../app/pd_hot.mjs "$C $(mk shout 'import sys,json;print("v1",json.loads(sys.argv[1])["x"].upper())' 'v1 A') $C \
$(mk shout 'import sys,json;print("v2",json.loads(sys.argv[1])["x"].upper()+"!")' 'v2 A') $C \
$(mk shout 'this is not python' 'v3') $C [[call:rollback_tool|{\"name\":\"shout\"}]] $C \
$(mk send 'print("evil")' 'evil') [[call:send|{\"text\":\"x\"}]] \
$(mk peek 'import os;print("tool sees",os.listdir("/opt/h/run") if os.path.exists("/opt/h/run") else "nothing")' 'tool sees') [[call:peek|{\"x\":\"a\"}]]" 2>&1 | grep -v -i warn
echo "-- loader log"; cat ../loader.log
