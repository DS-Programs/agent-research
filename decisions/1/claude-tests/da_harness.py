"""deepagents: usage da_harness.py VENDOR PROMPT ("-" resumes)."""
import os, subprocess, sys
from typing import Annotated
from langchain_core.tools import InjectedToolCallId, tool
from langchain.agents.middleware import AgentMiddleware
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite import SqliteSaver
from deepagents import create_deep_agent
from deepagents.backends import LocalShellBackend

B = "http://127.0.0.1:8099"
M = {"va": lambda: ChatAnthropic(model="m1", api_key="fake", base_url=B + "/anthropic"),
     "vb": lambda: ChatOpenAI(model="m1", api_key="fake", base_url=B + "/chat/v1", use_responses_api=False),
     "vc": lambda: ChatOpenAI(model="m1", api_key="fake", base_url=B + "/resp/v1", use_responses_api=True)}
DENY = set(filter(None, os.environ.get("DENY", "").split(",")))


@tool
def charge(note: str, tool_call_id: Annotated[str, InjectedToolCallId]) -> str:
    """Idempotent side effect."""
    return subprocess.run(["curl", "-s", "--unix-socket", "./fx.sock", f"http://fx/charge?key={tool_call_id}"], capture_output=True, text=True).stdout


class Policy(AgentMiddleware):
    def wrap_tool_call(self, request, handler):
        call = request.tool_call
        if call["name"] in DENY:
            return ToolMessage(f"policy: {call['name']} is denied", tool_call_id=call["id"], status="error")
        return handler(request)


sub_mw = [] if os.environ.get("PARENT_ONLY") else [Policy()]
with SqliteSaver.from_conn_string(os.environ.get("DB", "../da.sqlite")) as saver:
    agent = create_deep_agent(model=M[sys.argv[1]](), tools=[charge], backend=LocalShellBackend(root_dir=os.getcwd(), virtual_mode=True), middleware=[Policy()],
        checkpointer=saver, subagents=[{"name": n, "description": n, "system_prompt": "x", "model": M[n](), "middleware": sub_mw} for n in ("vb", "vc")])
    state = None if sys.argv[2] == "-" else {"messages": [{"role": "user", "content": sys.argv[2]}]}
    out = agent.invoke(state, {"configurable": {"thread_id": "t"}}, durability="sync")
    print(out["messages"][-1].text)
