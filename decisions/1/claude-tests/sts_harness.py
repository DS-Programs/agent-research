"""Strands Agents: usage st_harness.py VENDOR PROMPT ("-" resumes)."""
import os, subprocess, sys
from strands import Agent, ToolContext, tool
from strands.hooks import BeforeToolCallEvent, HookProvider
from strands.models.anthropic import AnthropicModel
from strands.models.openai import OpenAIModel
from strands.models.openai_responses import OpenAIResponsesModel
from strands.session.snapshot_session_manager import SnapshotSessionManager
from strands.storage import LocalFileStorage

B, P = "http://127.0.0.1:8099", os.path.realpath(os.getcwd())
DENY = set(filter(None, os.environ.get("DENY", "").split(",")))
def model(v):
    if v == "va":
        return AnthropicModel(client_args={"api_key": "fake", "base_url": B + "/anthropic"}, model_id="m1", max_tokens=1000)
    cls, path = {"vb": (OpenAIModel, "/chat/v1"), "vc": (OpenAIResponsesModel, "/resp/v1")}[v]
    return cls(client_args={"api_key": "fake", "base_url": B + path}, model_id="m1")

class Policy(HookProvider):
    def register_hooks(self, registry, **_):
        registry.add_callback(BeforeToolCallEvent, self.check)
    def check(self, event):
        if event.tool_use["name"] in DENY:
            event.cancel_tool = f"policy: {event.tool_use['name']} is denied"

@tool
def bash(command: str) -> str:
    """Run a command."""
    box = [os.environ["BWRAP"], "--unshare-all", "--die-with-parent", "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
           "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
           "--bind", P, P, "--chdir", P, "--clearenv", "--setenv", "PATH", "/usr/bin:/bin", "--"]
    if os.environ.get("NOBOX"):
        box = []
    r = subprocess.run([*box, "bash", "-c", command], capture_output=True, text=True)
    return r.stdout + r.stderr

@tool(context=True)
def charge(note: str, tool_context: ToolContext) -> str:
    """Idempotent side effect."""
    key = tool_context.tool_use["toolUseId"]
    return subprocess.run(["curl", "-s", "--unix-socket", "./fx.sock", f"http://fx/charge?key={key}"], capture_output=True, text=True).stdout

@tool
def subagent(agent_name: str, task: str) -> str:
    """Delegate to another vendor."""
    hooks = [] if os.environ.get("PARENT_ONLY") else [Policy()]
    return f"[child {agent_name}] " + str(Agent(model=model(agent_name), tools=[bash], hooks=hooks, callback_handler=None)(task))

a = Agent(agent_id="root", model=model(sys.argv[1]), tools=[bash, charge, subagent], hooks=[Policy()], callback_handler=None,
          session_manager=SnapshotSessionManager("s", storage=LocalFileStorage(os.path.realpath(os.environ.get("DB", "../stsess"))), save_latest_on="message"))
print(a(sys.argv[2]) if sys.argv[2] != "-" else a())
