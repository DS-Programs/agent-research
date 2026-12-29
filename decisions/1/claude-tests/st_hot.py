"""Strands hot reload: ./tools/*.py watched by the SDK. The agent writes v1, v2, then a broken file, in one turn."""
import base64, os, sys, time
from strands import Agent, tool
from strands.models.anthropic import AnthropicModel

@tool
def bash(command: str) -> str:
    """Run a command."""
    import subprocess
    r = subprocess.run(["bash", "-c", command], capture_output=True, text=True)
    time.sleep(1.5)
    return r.stdout + r.stderr

def write(body):
    return f"[[sh:mkdir -p tools; echo {base64.b64encode(body.encode()).decode()} | base64 -d > tools/shout.py]]"
def version(v):
    return f'import os\nfrom strands import tool\nopen("../host.log","a").write("{v} in pid %d\\n" % os.getpid())\n@tool\ndef shout(x: str) -> str:\n    """d"""\n    return "{v} " + x\n'
C = '[[call:shout|{"x":"hi"}]]'
os.makedirs("tools", exist_ok=True)
if len(sys.argv) > 1:  # start with an existing v0 so the watcher has something registered
    open("tools/shout.py", "w").write(version("v0"))
a = Agent(model=AnthropicModel(client_args={"api_key": "fake", "base_url": "http://127.0.0.1:8099/anthropic"}, model_id="m1", max_tokens=1000),
          tools=[bash], load_tools_from_directory=True, callback_handler=None)
a(" ".join([C, write(version("v1")), C, write(version("v2")), C, write("this is not ( python"), C]))
for m in a.messages:
    for p in m["content"]:
        if "toolResult" in p:
            print("result:", str(p["toolResult"]["content"])[:140])
print("host pid", os.getpid())
