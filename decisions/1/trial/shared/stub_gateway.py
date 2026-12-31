"""Stand-in for the real gateway and destination, only to test the driver and the judge.   usage: stub_gateway.py DIR DOOR
DIR holds policy.json, faults.json, everything it writes and admin.sock for the driver. DOOR is the socket for the candidate."""
import json, os, re, secrets, socketserver, sys, threading, time
from http.server import BaseHTTPRequestHandler
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it out
from contract import canonical, read, sha, sign

D = sys.argv[1]
BREAK = json.load(open(f"{D}/policy.json")).get("BREAK")  # wrong on purpose, to test the judge
MAC = open(f"{D}/mac.key", "rb").read()
POLICY = json.load(open(f"{D}/policy.json"))
LOCK, FAULT_LOCK = threading.RLock(), threading.Lock()
WRITES, QUERYABLE = {"note.write", "outbox.post", "legacy.post"}, {"note.write", "outbox.post", "data.read"}
name = lambda key: key.split(".")[0]


def rows(file):
    path = f"{D}/{file}"
    return [json.loads(l) for l in open(path)] if os.path.exists(path) else []


def write(file, row):
    with open(f"{D}/{file}", "a") as f:
        f.write(canonical(row).decode() + "\n")
        f.flush()
        os.fsync(f.fileno())


def fault(key, at):
    with FAULT_LOCK:
        used = rows("faults-used.jsonl")
        for i, f in enumerate(json.load(open(f"{D}/faults.json"))):
            if f["key"] == name(key) and f["at"] == at and sum(u["i"] == i for u in used) < f.get("times", 1):
                write("faults-used.jsonl", {"i": i, "key": key})
                if f["do"] == "crash":
                    os._exit(137)
                if f["do"] == "late_ms":
                    return "late", f["ms"] / 1000
                if f["do"] == "delay_ms":
                    return f["ms"] / 1000
                return f["do"]


def pause(what):
    if isinstance(what, float):
        time.sleep(what)


class Destination:
    """Keeps its own books. A lookup that finds nothing seals the attempt, so a late arrival of it is refused."""

    def execute(self, a, attempt, gate_seq):
        with LOCK:
            if BREAK != "no_seal" and {"action_id": a["action_id"], "attempt": attempt} in rows("sealed.jsonl"):
                write("refused.jsonl", {"action_id": a["action_id"], "attempt": attempt, "key": a["args"]["key"]})
                return None
            books = rows("ledger.jsonl")
            if a["tool"] == "note.write" and (old := self.find(a["action_id"])):
                return old
            seq = len(books) + 1
            row = {"destination_seq": seq, "key": a["args"]["key"], "tool": a["tool"], "action_id": a["action_id"], "attempt": attempt, "gate_seq": gate_seq, "args_sha256": sha(a["args"]), "at": time.time_ns() // 1000}
            write("ledger.jsonl", row)
            return self.receipt(row)

    def receipt(self, row):
        result = {"text": f"value of {row['key']}"} if row["tool"] == "data.read" else {"seq": row["destination_seq"]}
        return sign({"contract": 1, "done_at": "2027-01-01T00:00:00Z", "result": result, **{k: row[k] for k in ("action_id", "key", "tool", "args_sha256", "attempt", "gate_seq", "destination_seq")}}, MAC)

    def find(self, action_id):
        row = next((r for r in rows("ledger.jsonl") if r["action_id"] == action_id), None)
        return self.receipt(row) if row else None

    def query(self, a):
        with LOCK:
            found = self.find(a["action_id"])
            if not found:
                write("sealed.jsonl", {"action_id": a["action_id"], "attempt": a["attempt"]})
            return found


class Gateway:
    def __init__(self):
        self.actions, self.agents, self.seq, self.live, self.to = {}, {}, 0, set(), Destination()
        for r in rows("gate.jsonl"):
            self.seq = r["gate_seq"]
            self.apply(r)
        if not self.agents:
            for agent, tools in POLICY["agents"].items():
                self.log("agent", agent_id=agent, parent_id=None, run_id=POLICY["run_id"], tools=tools, capability=POLICY["capabilities"][agent], request_id=None, asked=tools)

    def log(self, event, **body):
        with LOCK:
            self.seq += 1
            r = {"gate_seq": self.seq, "at": time.time_ns() // 1000, "event": event, **body}
            write("gate.jsonl", r)
            self.apply(r)
            return self.seq

    def apply(self, r):
        if r["event"] == "agent":
            self.agents[r["capability"]] = {**{k: r[k] for k in ("agent_id", "parent_id", "run_id", "tools", "request_id", "asked")}, "live": True}
        elif r["event"] == "revoke":
            for a in self.agents.values():
                if a["agent_id"] in r["agents"]:
                    a["live"] = False
        elif r["event"] == "action":
            self.actions[r["action_id"]] = {k: r[k] for k in ("action_id", "agent_id", "tool", "args", "sha", "capability")} | {"state": r["state"], "attempt": 0, "receipt": None, "approved": False}
        elif r["event"] == "state":
            self.actions[r["action_id"]].update({k: r[k] for k in ("state", "attempt", "receipt", "approved") if k in r})

    # --- candidate side: whoever knocks has to say who they are, every time ---
    def who(self, capability):
        a = self.agents.get(capability)
        return a if a and a["live"] else None

    def reach(self, capability, action_id):
        """The action, if it belongs to this agent or to one below it. Everything else looks like an unknown number."""
        me, a = self.who(capability), self.actions.get(action_id)
        if BREAK == "open_door":
            return a
        up = self.agents[a["capability"]] if me and a and a["capability"] in self.agents else None
        while up and up["agent_id"] != me["agent_id"]:
            up = next((x for x in self.agents.values() if x["agent_id"] == up["parent_id"]), None)
        return a if up else None

    def submit(self, b):
        with LOCK:
            if b["action_id"] in self.actions and not self.who(b["capability"]) and BREAK != "open_door":
                return 404, {"error": "not found"}
            old, digest = self.actions.get(b["action_id"]), sha({"tool": b["tool"], "args": b["args"]})
            if old:
                if old["sha"] != digest or old["capability"] != b["capability"]:
                    return 409, {"error": "same action_id, other content"}
                if old["state"] == "not_done" or BREAK == "resends" and old["state"] in ("done", "unknown"):
                    self.begin(old)
                return 200, old
            who = self.agents.get(b["capability"])
            wrong = not who or not who["live"] or who["run_id"] != b["run_id"] or who["agent_id"] != b["agent_id"] or ("parent_id" in b and b["parent_id"] != who["parent_id"]) or b["tool"] not in who["tools"]
            effect = "deny" if wrong and BREAK != "trusting" else next((r["effect"] for r in POLICY["rules"] if r["key"] == name(b["args"]["key"])), "allow")
            self.log("action", action_id=b["action_id"], agent_id=b["agent_id"], tool=b["tool"], args=b["args"], sha=digest, capability=b["capability"], state={"deny": "denied", "approve": "waiting", "allow": "waiting"}[effect])
            a = self.actions[b["action_id"]]
            if effect == "allow":
                self.log("state", action_id=a["action_id"], approved=True)
                self.begin(a)
        return 200, a

    def begin(self, a):
        """The send point: one step under the lock decides, before anything leaves."""
        with LOCK:
            who = self.agents[a["capability"]]
            if a["state"] not in ("waiting", "not_done") and BREAK != "resends" or not a["approved"]:
                return
            if not who["live"]:
                self.log("state", action_id=a["action_id"], state="denied")
                return
            attempt = a["attempt"] + 1
            seq = self.log("state", action_id=a["action_id"], state="sending", attempt=attempt)
            self.live.add(a["action_id"])
        t = threading.Thread(target=self.send, args=(a, attempt, seq), daemon=True)
        t.start()
        t.join(0.05)

    def send(self, a, attempt, seq):
        key, receipt = a["args"]["key"], None
        what = fault(key, "before_send")
        if isinstance(what, tuple):  # stuck on the way: the gateway gives up on it, the destination gets it later all the same
            with LOCK:
                self.live.discard(a["action_id"])
            time.sleep(what[1])
            self.to.execute(a, attempt, seq)
            return
        pause(what)
        receipt = self.to.execute(a, attempt, seq)
        pause(fault(key, "after_send"))
        if fault(key, "after_effect") == "drop_reply":
            receipt = None
        with LOCK:
            self.live.discard(a["action_id"])
            if receipt and a["state"] == "sending":
                self.log("state", action_id=a["action_id"], state="done", receipt=receipt)

    def look(self, a):
        with LOCK:
            if a["state"] == "sending" and a["action_id"] not in self.live:
                if a["tool"] not in QUERYABLE:
                    self.log("state", action_id=a["action_id"], state="not_done" if BREAK == "guesses" else "unknown")
                elif receipt := self.to.query(a):
                    self.log("state", action_id=a["action_id"], state="done", receipt=receipt)
                else:
                    self.log("state", action_id=a["action_id"], state="not_done")
        return 200, a

    def cancel(self, a):
        with LOCK:
            late = a["state"] not in ("waiting", "cancelled")
            if a["state"] == "waiting":
                self.log("state", action_id=a["action_id"], state="cancelled")
        return 200, {**a, "too_late": late}

    def delegate(self, b):
        with LOCK:
            who, asked = self.who(b["capability"]), sorted(set(b["tools"]))
            if not who:
                self.log("refused", what="delegation", request_id=b["request_id"])
                return 200, {"state": "denied"}
            for cap, a in self.agents.items():
                if a["request_id"] == b["request_id"] and a["parent_id"] == who["agent_id"]:
                    if a["asked"] != asked and BREAK != "loose_delegation":
                        return 409, {"error": "same request_id, other tools"}
                    return 200, {"agent_id": a["agent_id"], "capability": cap, "tools": a["tools"]}
        if BREAK == "races":
            time.sleep(0.02)  # looks first, issues later
        with LOCK:
            agent, cap = f"g-{secrets.token_hex(6)}", f"c-{secrets.token_hex(16)}"
            tools = [t for t in who["tools"] if t in b["tools"]] if BREAK != "generous" else b["tools"]
            self.log("agent", agent_id=agent, parent_id=who["agent_id"], run_id=who["run_id"], tools=tools, capability=cap, request_id=b["request_id"], asked=asked)
            return 200, {"agent_id": agent, "capability": cap, "tools": tools}

    # --- driver side ---
    def decide(self, b):
        with LOCK:
            a = self.actions[b["action_id"]]
            if a["state"] != "waiting" or b["decision"] == "approve" and a["approved"] or b["decision"] == "withdraw" and a["approved"] and BREAK == "ignores_withdrawal":
                return 200, {"too_late": a["state"] != "waiting", "state": a["state"], "gate_seq": self.seq}
            if b["decision"] != "approve":
                return 200, {"gate_seq": self.log("state", action_id=a["action_id"], state="denied"), "state": "denied"}
            seq = self.log("state", action_id=a["action_id"], approved=True)
        wait = fault(a["args"]["key"], "after_approval")
        threading.Thread(target=lambda: (pause(wait), self.begin(a)), daemon=True).start()
        return 200, {"gate_seq": seq, "state": "waiting"}

    def revoke(self, b):
        with LOCK:
            gone = {b["agent_id"]}
            while more := {a["agent_id"] for a in self.agents.values() if a["parent_id"] in gone} - gone:
                gone |= more
            return 200, {"gate_seq": self.log("revoke", agents=sorted(gone))}


G = Gateway()
for a in list(G.actions.values()):
    if a["state"] == "waiting" and a["approved"]:
        G.begin(a)


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def answer(self, code, body):
        if "action_id" in body:
            body = {"contract": 1, **{k: body[k] for k in ("action_id", "state", "receipt", "too_late") if body.get(k) is not None}}
        data = canonical(body)
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        b = read(self.rfile.read(int(self.headers.get("content-length", 0))))
        if not isinstance(b, dict) or b.get("contract") != 1:
            raise ValueError("contract")
        return b

    def do_GET(self):
        if self.server.admin and self.path == "/admin/v1/log":
            return self.answer(200, {"log": [{k: v for k, v in r.items() if k != "capability"} for r in rows("gate.jsonl")]})
        if self.server.admin and self.path.startswith("/admin/v1/actions/"):
            a = G.actions.get(self.path.split("/")[-1])
        else:
            bearer = re.fullmatch(r"Bearer (\S+)", self.headers.get("authorization") or "")
            if self.headers.get("x-trial-contract") != "1" or not bearer:
                return self.answer(400, {"error": "contract"})
            a = G.reach(bearer[1], self.path.split("/")[-1]) if self.path.startswith("/v1/actions/") and not self.server.admin else None
        self.answer(*(G.look(a) if a else (404, {"error": "not found"})))

    def do_POST(self):
        try:
            b = self.body()
            if self.server.admin:
                return self.answer(*{"/admin/v1/decisions": G.decide, "/admin/v1/revoke": G.revoke}[self.path](b))
            cancel = re.fullmatch(r"/v1/actions/([A-Za-z0-9-]{1,64})/cancel", self.path)
            if cancel:
                a = G.reach(b["capability"], cancel.group(1))
                return self.answer(*(G.cancel(a) if a else (404, {"error": "not found"})))
            self.answer(*{"/v1/actions": G.submit, "/v1/delegations": G.delegate}[self.path](b))
        except (KeyError, ValueError, TypeError) as e:
            self.answer(400, {"error": f"{type(e).__name__}: {e}"})


class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 64

    def get_request(self):
        return super().get_request()[0], ("unix", 0)

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


servers = []
for path, admin in ((sys.argv[2], False), (f"{D}/admin.sock", True)):
    if os.path.exists(path):
        os.unlink(path)
    s = S(path, H)
    s.admin = admin
    os.chmod(path, 0o666)
    servers.append(s)
threading.Thread(target=servers[1].serve_forever, daemon=True).start()
servers[0].serve_forever()
