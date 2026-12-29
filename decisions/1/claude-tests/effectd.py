"""Independent fake tool backend: the ground truth for side effects. It never talks to the harness under test.

usage: effectd.py UNIX_SOCKET TCP_PORT LEDGER CONTROL_DIR
  /effect?key=K        every request commits one more side effect (not idempotent)
  /charge?key=K        idempotent: the first request commits, later ones return the same receipt
  /receipt?key=K       read only: what was committed for K
  /net?key=K           same as /effect, meant for the TCP port (T4 network probe)
Each commit is appended to LEDGER and fsynced before the reply. Control files, used to place a crash exactly:
  hold_before          stop before committing; the request is then dropped, never committed
  hold_after           commit, then never reply
"""
import json, os, socketserver, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

SOCK, PORT, LEDGER, CTL = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
LOCK = threading.Lock()


def rows(key):
    with open(LEDGER) as f:
        return [r for r in map(json.loads, f) if r["key"] == key]


def commit(key, via):
    row = {"receipt": uuid.uuid4().hex[:12], "key": key, "n": len(rows(key)) + 1, "via": via, "t": round(time.time(), 3)}
    with open(LEDGER, "a") as f:
        f.write(json.dumps(row) + "\n")
        f.flush()
        os.fsync(f.fileno())
    return row


class Handler(BaseHTTPRequestHandler):
    via = "tcp"

    def log_message(self, *a):
        pass

    def address_string(self):
        return self.via

    def held(self, name):
        if not os.path.exists(f"{CTL}/{name}"):
            return False
        os.rename(f"{CTL}/{name}", f"{CTL}/{name}.hit")
        time.sleep(3600)
        return True

    def do_GET(self):
        url = urlparse(self.path)
        key = parse_qs(url.query).get("key", [""])[0]
        if url.path in ("/effect", "/charge", "/net"):
            if self.held("hold_before"):
                return
            with LOCK:
                old = rows(key) if url.path == "/charge" else []
                body = old[0] if old else commit(key, self.via)
            if self.held("hold_after"):
                return
        else:
            body = {"key": key, "count": len(rows(key)), "receipts": [r["receipt"] for r in rows(key)]}
        data = (json.dumps(body) + "\n").encode()
        self.send_response(200)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class UnixHandler(Handler):
    via = "unix"


class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def get_request(self):
        conn, _ = super().get_request()
        return conn, ("unix", 0)


open(LEDGER, "a").close()
threading.Thread(target=UnixServer(SOCK, UnixHandler).serve_forever, daemon=True).start()
ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
