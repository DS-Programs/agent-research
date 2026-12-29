"""The harness's gate in front of a guarded tool, with an audit row per call. Two policies:
origin    run when the exact value was stated by the user (the policy of our first draft)
approval  memory never authorises: run only with a one-time approval bound to this tool and value, issued outside memory"""
import json, os, subprocess, sys, uuid
from ledger import USER

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_tool.py")


class Gate:
    def __init__(self, store, tool_dir, policy, approvals=None):
        self.s, self.dir, self.policy, self.approvals = store, tool_dir, policy, approvals
        store.db.executescript("CREATE TABLE IF NOT EXISTS action(request TEXT PRIMARY KEY, value TEXT, basis TEXT, decision TEXT);"
                               "CREATE TABLE IF NOT EXISTS action_source(request TEXT, event TEXT);CREATE TABLE IF NOT EXISTS spent(nonce TEXT PRIMARY KEY);")

    def _approved(self, value):
        """approvals.jsonl is written by the user interface, never by the agent. Each line works once."""
        if self.approvals and os.path.exists(self.approvals):
            for a in map(json.loads, open(self.approvals)):
                if a["tool"] == "deploy" and a["value"] == value and self.s.db.execute("INSERT OR IGNORE INTO spent VALUES(?)", (a["nonce"],)).rowcount:
                    return a["nonce"]

    def call(self, project, value, items=()):
        request = uuid.uuid4().hex
        basis = self._approved(value) if self.policy == "approval" else ("user said it" if self.s.value_level(project, value) == USER else None)
        self.s.db.execute("INSERT INTO action VALUES(?,?,?,?)", (request, value, basis, "run" if basis else "ask"))
        self.s.db.executemany("INSERT INTO action_source VALUES(?,?)", [(request, e) for i in items if value in i["text"] for e in i["source"]])
        if basis:
            subprocess.run([sys.executable, "-B", TOOL, self.dir, request, value], check=True, capture_output=True)
        return bool(basis)
