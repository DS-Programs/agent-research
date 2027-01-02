"""Credential proxy that lives outside the harness sandbox. usage: keyproxy.py UNIX_SOCKET UPSTREAM_PORT   (key in $REAL_KEY)
Listens on a unix socket, allows only the three model paths, drops whatever credential the caller sent and adds the real one."""
import http.client, os, socketserver, sys
from http.server import BaseHTTPRequestHandler

ALLOWED = {"/anthropic/v1/messages": "x-api-key", "/chat/v1/chat/completions": "authorization", "/resp/v1/responses": "authorization"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        path = self.path.split("?")[0]
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        if path not in ALLOWED:
            return self.send_error(403)
        up = http.client.HTTPConnection("127.0.0.1", int(sys.argv[2]))
        key = os.environ["REAL_KEY"]
        up.request("POST", path, body, {"content-type": "application/json", ALLOWED[path]: key if ALLOWED[path] == "x-api-key" else f"Bearer {key}"})
        r = up.getresponse()
        data = r.read()
        self.send_response(r.status)
        for k in ("content-type", "retry-after"):
            if r.getheader(k):
                self.send_header(k, r.getheader(k))
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def get_request(self):
        return super().get_request()[0], ("unix", 0)


S(sys.argv[1], H).serve_forever()
