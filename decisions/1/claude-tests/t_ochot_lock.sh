. "$(dirname "$0")/guard.sh"
OC="/opt/h/inst/opencode/node_modules/@opencode/cli-linux-x64/bin/opencode"
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5
export OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_MODELS_FETCH=1
mkdir -p proj/.opencode/plugins home/.config/opencode; cd proj; git init -q .
cat > ~/.config/opencode/opencode.json <<J
{"model":"va/m1","policies":[{"action":"plugin.use","resource":"*","effect":"deny"},{"action":"tool.use","resource":"webfetch:*","effect":"deny"}],"providers":{"va":{"name":"va","package":"@opencode/ai/providers/anthropic-compatible","settings":{"baseURL":"http://127.0.0.1:8099/anthropic/v1","apiKey":"fake"},"models":{"m1":{"name":"m1","capabilities":{"tools":true,"input":["text"],"output":["text"]},"limit":{"context":100000,"output":4096}}}}}}
J
pl(){ printf %s "export default { id: \"hot\", async setup(ctx) { require(\"fs\").appendFileSync(\"../host.log\", \"$1 loaded in pid \"+process.pid+\"\\n\"); await ctx.tool.transform((e) => { e.add({ name: \"shout\", options: { codemode: false }, description: \"d\", input: { type: \"object\", properties: { x: { type: \"string\" } }, required: [\"x\"], additionalProperties: false }, execute: async (i) => ({ structured: {}, content: \"$1 \" + i.x }) }) }) } }"; }
w(){ echo "[[sh:mkdir -p .opencode/plugins/hot; echo $(printf %s "$1" | base64 -w0) | base64 -d > .opencode/plugins/hot/index.ts; sleep 3]]"; }
C='[[call:shout|{"x":"hi"}]]'
timeout 45 $OC run --standalone -m va/m1 "$(w "$(pl v1)") $C $(w "$(pl v2)") $C $(w 'this is not ( typescript') $C" </dev/null 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | grep -v '^$\|^> build\|base64 -d' | cut -c1-240
echo "-- host.log"; cat ../host.log
