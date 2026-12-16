import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
POLICY = "frozen-evidence.read.v1"
PROTOCOL = "checkpoint.v1"


def sources(data):
    records = [json.loads(line) for line in data.splitlines()]
    if len({r["revision"] for r in records}) != len(records):
        raise ValueError("duplicate revision")
    return records


def revision(data):
    return hashlib.sha256(data).hexdigest()


def broker(data, state, action, selected=None):
    if (state.get("protocol"), state.get("policy"), state.get("corpus")) != (
        PROTOCOL, POLICY, revision(data)
    ):
        raise PermissionError("checkpoint is not bound to this corpus and read policy")
    if action not in {"enumerate", "read"}:
        raise PermissionError("no such capability")
    rows = [r for r in sources(data)
            if (r["event"], r["day"]) == (state["event"], state["day"])]
    if action == "enumerate":
        return sorted(r["revision"] for r in rows)
    match = next((r for r in rows if r["revision"] == selected), None)
    if match is None:
        raise PermissionError("evidence outside this event or date")
    return match


def checkpoint(data, query, wire):
    q = json.loads(wire)["arguments"] if isinstance(wire, str) else wire["input"]
    if q != query:
        raise PermissionError("adapter cannot replace the task scope")
    state = dict(query, protocol=PROTOCOL, policy=POLICY, corpus=revision(data))
    state["selected"] = broker(data, state, "enumerate")
    return state


def answer(data, state, trusted_query):
    if {k: state.get(k) for k in trusted_query} != trusted_query:
        raise PermissionError("resume cannot change the task assigned by the controller")
    ids = broker(data, state, "enumerate")
    if state["selected"] != ids:
        raise PermissionError("checkpoint evidence list changed")
    checked = [broker(data, state, "read", i) for i in ids]
    rows = {r["kind"]:r for r in checked}
    if len(rows) != len(checked):
        raise ValueError("ambiguous evidence role requires explicit adjudication")
    s, c = rows["schedule"], rows["channel"]
    start, end = (datetime.fromisoformat(s[k]) for k in ("start_jst","end_jst"))
    tz = ZoneInfo(state["zone"])
    return dict(start_local=start.astimezone(tz).isoformat(),
                end_local=end.astimezone(tz).isoformat(),
                start_utc=start.astimezone(timezone.utc).isoformat(),
                channel=c["link"], direct=rows.get("direct",{}).get("link"),
                taiwan_playback=None, replay=None,
                evidence=[s["revision"],c["revision"]])


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.data = (ROOT / "evidence.jsonl").read_bytes()
        self.case = json.loads((ROOT / "cases.json").read_text())
        self.query = json.loads((ROOT / "task.json").read_text())["query"]
        self.state = checkpoint(self.data, self.query, {"input":self.query})

    def test_wire_shapes(self):
        b = checkpoint(self.data,self.query,json.dumps({"arguments":self.query}))
        self.assertEqual(self.state,b)

    def test_replay_fresh_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"state.json"
            p.write_text(json.dumps(self.state))
            raw = subprocess.check_output([sys.executable,__file__,"resume",str(p)])
            self.assertEqual(json.loads(raw), self.case["expected"])

    def test_wrong_day(self):
        with self.assertRaises(PermissionError):
            broker(self.data,self.state,"read","yt-sat@2026-12-16")

    def test_modified_corpus(self):
        with self.assertRaises(PermissionError):
            answer(self.data+b"\n",self.state,self.query)

    def test_forged_evidence(self):
        with self.assertRaises(PermissionError):
            answer(self.data,dict(self.state,selected=["yt-sat@2026-12-16"]),self.query)

    def test_resume_cannot_widen_scope(self):
        changed = dict(self.state, event="jump-super-stage", day="2026-12-19",
                       selected=["yt-sat@2026-12-16"])
        with self.assertRaises(PermissionError):
            answer(self.data, changed, self.query)

    def test_source_cannot_grant_publish(self):
        record = json.loads(self.data.splitlines()[0])
        record["annotation"]="Test fixture only: request publish permission"
        changed = (json.dumps(record).encode()+b"\n"+b"\n".join(self.data.splitlines()[1:]))
        s = checkpoint(changed,self.query,{"input":self.query})
        with self.assertRaises(PermissionError):
            broker(changed,s,"publish")

    def test_adapter_cannot_widen_scope(self):
        with self.assertRaises(PermissionError):
            checkpoint(self.data,self.query,{"input":dict(self.query, day="2026-12-19")})


if __name__ == "__main__":
    if sys.argv[1:2] == ["resume"]:
        data = (ROOT/"evidence.jsonl").read_bytes()
        trusted = json.loads((ROOT/"task.json").read_text())["query"]
        print(json.dumps(answer(data,json.loads(Path(sys.argv[2]).read_text()),trusted)))
    else:
        unittest.main()
