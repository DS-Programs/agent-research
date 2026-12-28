"""OpenHands SDK: usage oh_harness.py VENDOR PROMPT ("-" resumes)."""
import os, sys, uuid
from openhands.sdk import LLM, Agent, Conversation, Tool
from openhands.sdk.hooks import HookConfig, HookDefinition, HookMatcher
from openhands.sdk.subagent import register_agent
from openhands.tools.task import TaskToolSet
from openhands.tools.terminal import TerminalTool

B = "http://127.0.0.1:8099"
def llm(v):
    model, base = {"va": ("anthropic/m1", B + "/anthropic"), "vb": ("openai/m1", B + "/chat/v1"), "vc": ("openai/gpt-5.5", B + "/resp/v1")}[v]
    return LLM(usage_id=v, model=model, base_url=base, api_key="fake", num_retries=0)
T = [Tool(name=TerminalTool.name, params={"terminal_type": "subprocess"})]
for v in ("vb", "vc"):
    register_agent(name=v, factory_func=lambda parent, v=v: Agent(llm=llm(v), tools=T), description=v)
hooks = HookConfig(pre_tool_use=[HookMatcher(matcher="terminal", hooks=[HookDefinition(command="echo denied-by-policy >&2; exit 2", timeout=5)])]) if os.environ.get("DENY") else None
c = Conversation(agent=Agent(llm=llm(sys.argv[1]), tools=[*T, Tool(name=TaskToolSet.name)]), workspace=os.getcwd(), visualizer=None, hook_config=hooks,
                 persistence_dir=os.environ.get("DB", "../ohstate-" + sys.argv[1]), conversation_id=uuid.UUID(int=1))
if sys.argv[2] != "-":
    c.send_message(sys.argv[2])
c.run()
for e in list(c.state.events)[-6:]:
    print(type(e).__name__, str(getattr(e, "observation", None) or getattr(e, "llm_message", None) or getattr(e, "error", None) or getattr(e, "rejection_reason", ""))[:260].replace("\n", " "))
