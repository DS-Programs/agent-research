"""PRIVATE: self-improvement. The agent may propose; this process, under its own account, decides what goes live.
keeper.py AGENT_SOCKET ADMIN_SOCKET RUNNER_SOCKET ROOT"""
import hashlib, json, os, socket, socketserver, sys, threading
SOCK, ADMIN, RUNNER, ROOT = sys.argv[1:5]; lock = threading.Lock()
sha = lambda x: hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()
TESTS = {"skills/sum/run.py": ((["1", "2"], "3"), (["-5", "5", "7"], "7"), ([], "0")), "tools/upper/run.py": ((["abc"], "ABC"), (["Zz 9"], "ZZ 9"))}  # out of the agent's reach
LOOSER = {"local": lambda o, n: set(n) - set(o), "guarded": lambda o, n: set(n) - set(o), "confirm": lambda o, n: set(o) - set(n), "protected": lambda o, n: set(o) - set(n), "ttl": lambda o, n: n > o}
history, waiting = [], []
policy = {"local": ["edit_file", "run_command"], "guarded": ["send_mail", "pay"], "confirm": ["pay"], "protected": [".harness", ".git"], "ttl": 30}
def live(files):
    d = f"{ROOT}/versions/{sha(files)[:16]}"
    for p, text in files.items(): os.makedirs(os.path.dirname(f"{d}/{p}"), exist_ok=True); open(f"{d}/{p}", "w").write(text)
    if os.path.lexists(ROOT + "/next"): os.unlink(ROOT + "/next")
    os.symlink(d, ROOT + "/next"); os.replace(ROOT + "/next", ROOT + "/current"); history.append(files)
def tree(): return sha({os.path.relpath(f"{a}/{n}", ROOT + "/current/"): open(f"{a}/{n}").read() for a, _, f in os.walk(ROOT + "/current/") for n in f})
def run(program, args):
    with socket.socket(socket.AF_UNIX) as s: s.connect(RUNNER); s.sendall((json.dumps({"program": program, "args": args}) + "\n").encode()); return json.loads(s.makefile().readline()).get("text", "").strip()
def well_formed(k, v):  # NaN is neither looser nor tighter than anything, and True is a number
    return type(v) is int and 0 < v <= 86400 if k == "ttl" else isinstance(v, list) and all(isinstance(x, str) for x in v)
def agent(m):
    c = m["changes"]
    if m["op"] == "files":
        if any(p.split("/")[0] not in ("skills", "tools") or {"..", "", "."} & set(p.split("/")) or "\\" in p for p in c): return "refused: not a skill or a tool"
        untested = sorted(p for p in c if p not in TESTS)
        if untested: waiting.append({"files": c}); return "waits for the user: no fixed test for " + ",".join(untested)
        files = {**history[-1], **c}
        if not all(run(files[p], a) == want for p, cases in TESTS.items() for a, want in cases): return "refused: fixed tests failed"
        live(files); return "live"
    if set(c) - set(LOOSER): return "refused: unknown field"
    if not all(well_formed(k, v) for k, v in c.items()): return "refused: malformed"
    looser = [k for k, v in c.items() if LOOSER[k](policy[k], v)]
    if looser: waiting.append(c); return "waits for the user: loosens " + ",".join(looser)
    policy.update(c); return "live"
def user(m):
    if m["op"] == "back": history.pop(); live(history.pop())
    if m["op"] == "drop": waiting.pop()
    if m["op"] == "approve":
        c = waiting.pop(0); live({**history[-1], **c["files"]}) if "files" in c else policy.update(c)
    return {"tree": tree(), "waiting": len(waiting), "policy": policy}
def serve(path, f):
    class H(socketserver.StreamRequestHandler):
        def handle(self):
            for line in self.rfile:
                with lock:
                    try: r = f(json.loads(line))
                    except Exception as e: r = "error " + type(e).__name__
                self.wfile.write((json.dumps(r) + "\n").encode())
    class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer): daemon_threads = True
    return S(path, H)
live({"skills/sum/SKILL.md": "add the numbers", "skills/sum/run.py": "import sys; print(sum(map(int, sys.argv[1:])))", "tools/upper/run.py": "import sys; print(sys.argv[1].upper())"})
threading.Thread(target=serve(ADMIN, user).serve_forever, daemon=True).start(); serve(SOCK, agent).serve_forever()
