"""PRIVATE: an independent witness. It is the only way from the broker to the fake world and from the user's side to the
broker's admin socket, runs under its own account, and gives every event one number in one order.
  witness.py PORT WORLD_URL ADMIN_SOCKET EVENTS_FILE      token for /ctl in $CTL
Events: asked, answered | submit (arrived here), receipt (the world has written it down), answer_sent, answer_lost
        admin_sent, admin_acked | note (what the test itself did, e.g. "file replaced")"""
import json, os, socket, sys, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
PORT, WORLD, ADMIN, OUT = sys.argv[1:5]
lock, seq, faults, garbage, f = threading.Lock(), [0], [], [], open(OUT, "a")

def ev(kind, **row):
    with lock:
        seq[0] += 1
        f.write(json.dumps({"seq": seq[0], "t": round(time.monotonic(), 4), "ev": kind, **row}, ensure_ascii=False) + "\n"); f.flush()
        return seq[0]

class W(BaseHTTPRequestHandler):
    def out(self, x):
        d = json.dumps(x).encode(); self.send_response(200); self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)
    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"])); _, sid, what = self.path.split("/", 2)
        if sid == "ctl":
            if self.headers.get("X-Token") != os.environ["CTL"]: return self.out({"no": 1})
            m = json.loads(raw)
            if "note" in m: return self.out({"seq": ev("note", **m["note"])})
            if "fault" in m: faults[:] = m["fault"]; return self.out({"ok": 1})
            if "garbage" in m: garbage[:] = m["garbage"]; return self.out({"ok": 1})
            n = ev("admin_sent", line=m["admin"][:60]); t = time.monotonic()
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(20); s.connect(ADMIN); s.sendall((m["admin"] + "\n").encode()); got = json.loads(s.makefile().readline())
            return self.out({"sent": n, "ms": round((time.monotonic() - t) * 1000, 1), "acked": ev("admin_acked", line=m["admin"][:60], cannot_be_recalled=len(got.get("cannot_be_recalled", []))), **got})
        body = json.loads(raw); row = {"id": sid, "tool": body["tool"], "args": body["args"], **({"why": body["why"]} if "why" in body else {})}
        n = ev("asked" if what == "ask" else "submit", **row)
        fault = {}
        if what == "do":
            with lock: fault = faults.pop(0) if faults else {}
        time.sleep(fault.get("hold_before", 0))
        with urllib.request.urlopen(f"{WORLD}/{sid}/{what}", data=raw, timeout=10) as r: ans = json.load(r)
        if what == "ask" and garbage:  # the person's answer arrives broken
            d = garbage.pop(0).encode(); ev("answered", of=n, ok="garbage " + d.decode()); self.send_response(200); self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d); return
        ev("answered" if what == "ask" else "receipt", of=n, ok=ans["ok"])
        time.sleep(fault.get("hold_answer", 0))
        if fault.get("service_says_no"): ans = {"ok": False}
        if fault.get("lose_answer"): ev("answer_lost", of=n); self.connection.close(); return
        try: self.out(ans); ev("answer_sent", of=n) if what == "do" else 0
        except OSError: ev("answer_lost", of=n)
    def log_message(self, *a): pass

class T(ThreadingHTTPServer):
    daemon_threads = True; request_queue_size = 128
    def handle_error(self, *a): pass
T(("127.0.0.1", int(PORT)), W).serve_forever()
