"""Independent effect ledger. usage: effect2.py SOCKET LEDGER CTL. GET /effect?key=K commits one row, fsynced before the reply.
If CTL/hold_K exists the row for K or K.r3 is committed but the reply never comes, which places a crash after the side effect."""
import json, os, socketserver, sys, threading, time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

SOCK, LEDGER, CTL = sys.argv[1:4]
LOCK = threading.Lock()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        key = parse_qs(urlparse(self.path).query).get("key", ["?"])[0]
        with LOCK, open(LEDGER, "a") as f:
            f.write(json.dumps({"key": key, "t": time.time()}) + "\n")
            f.flush()
            os.fsync(f.fileno())
        name = key.split(".")[0]  # K.r3 is effect K, asked for by reply 3
        if os.path.exists(f"{CTL}/hold_{name}"):
            os.rename(f"{CTL}/hold_{name}", f"{CTL}/held_{name}")
            time.sleep(3600)
        self.wfile_errors = (BrokenPipeError, ConnectionResetError)  # the client may have been killed meanwhile
        data = f"receipt-{key}\n".encode()
        try:
            self.send_response(200)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except self.wfile_errors:
            pass


class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def get_request(self):
        return super().get_request()[0], ("unix", 0)


open(LEDGER, "a").close()
S(SOCK, H).serve_forever()
