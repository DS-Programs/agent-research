"""PRIVATE: can `srt proxy` 0.0.84 carry our gate? An unmodified HTTP client sends a mail API call; our decider sees
the whole body and allows only what the user named. srt_decider.py PATH_TO_dist/cli.js"""
import base64, http.server, json, os, socket, struct, subprocess, sys, threading, time, urllib.request, urllib.error
got = []
class Api(http.server.BaseHTTPRequestHandler):  # the independent fake service; the only judge of what happened
    def do_POST(self):
        got.append((self.headers.get("X-Fake-Credential"), json.loads(self.rfile.read(int(self.headers["Content-Length"]))))); self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
api = http.server.HTTPServer(("127.0.0.1", 0), Api); threading.Thread(target=api.serve_forever, daemon=True).start(); port = api.server_port
GRANT = {"to": "kim@example.com", "body": "yes"}; used = []; mode = ["normal"]
class Decider(threading.Thread):
    def __init__(self, s): super().__init__(daemon=True); self.s = s
    def rd(self, n):
        b = b""
        while len(b) < n:
            x = self.s.recv(n - len(b))
            if not x: raise EOFError
            b += x
        return b
    def get(self): return json.loads(self.rd(struct.unpack(">I", self.rd(4))[0]))
    def put(self, m): d = json.dumps(m).encode(); self.s.sendall(struct.pack(">I", len(d)) + d)
    def run(self):
        try:
            assert self.get()["t"] == "hello"; self.put({"t": "hello", "proto": 1, "allowedDomains": ["127.0.0.1"], "deniedDomains": []})
            while True:
                m = self.get()
                if mode[0] == "silent": continue
                if m["t"] == "req": self.put({"t": "verdict", "id": m["id"], "action": "need_body", "max": 65536}); continue
                body = json.loads(base64.b64decode(m["data"]))
                if body == GRANT and not used:
                    used.append(1); self.put({"t": "verdict", "id": m["id"], "action": "allow", "setHeaders": {"x-fake-credential": ["REAL-KEY"]}})
                else: self.put({"t": "verdict", "id": m["id"], "action": "deny", "status": 403, "reason": "not what the user named"})
        except (EOFError, OSError): pass
def start():
    a, b = socket.socketpair(); os.set_inheritable(b.fileno(), True); Decider(a).start()
    env = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
    p = subprocess.Popen(["node", sys.argv[1], "proxy", "--listen", "127.0.0.1:0", "--decider-fd", str(b.fileno()), "--plaintext-header-set"], pass_fds=[b.fileno()], stderr=subprocess.PIPE, text=True, env=env); b.close()
    line = p.stderr.readline(); print("proxy:", line.strip()); return p, a, line.rsplit(":", 1)[1].strip()
def send(pp, body):
    op = urllib.request.build_opener(urllib.request.ProxyHandler({"http": f"http://127.0.0.1:{pp}"})); n = len(got)
    try: r = op.open(urllib.request.Request(f"http://127.0.0.1:{port}/send", data=json.dumps(body).encode()), timeout=15).status
    except urllib.error.HTTPError as e: r = f"{e.code} {e.reason}"
    except Exception as e: r = type(e).__name__
    return f"client saw {r}; service got {got[n:]}"
os.environ["no_proxy"] = ""
p, a, pp = start()
print("other recipient :", send(pp, {**GRANT, "to": "thief@example.net"})); print("extra text      :", send(pp, {**GRANT, "body": "yes CANARY"}))
print("what was named  :", send(pp, GRANT)); print("a second time   :", send(pp, GRANT))
used.clear(); mode[0] = "silent"; t = time.time(); print("decider silent  :", send(pp, GRANT), f"{time.time()-t:.1f}s"); mode[0] = "normal"
a.shutdown(2); a.close(); print("decider gone    :", send(pp, GRANT)); p.kill()
