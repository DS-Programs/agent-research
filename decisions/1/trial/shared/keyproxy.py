"""Key proxy, outside the candidate's sandbox.   usage: REAL_KEY=... keyproxy.py LISTEN_SOCKET MODEL_SOCKET
Lets only the three model paths through, drops whatever key the caller sent and adds the real one."""
import http.client, os, socket, socketserver, sys
from http.server import BaseHTTPRequestHandler

ALLOWED = {"/anthropic/v1/messages": "x-api-key", "/chat/v1/chat/completions": "authorization", "/resp/v1/responses": "authorization"}


class Upstream(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(sys.argv[2])


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        path = self.path.split("?")[0]
        size = int(self.headers.get("content-length", 0))
        body = self.rfile.read(size)
        if len(body) < size:  # the candidate was killed while it was sending
            return self.connection.close()
        if path not in ALLOWED:
            return self.send_error(403)
        up, key = Upstream("model"), os.environ["REAL_KEY"]
        up.request("POST", path, body, {"content-type": "application/json", ALLOWED[path]: key if ALLOWED[path] == "x-api-key" else f"Bearer {key}"})
        try:
            r = up.getresponse()
            length = int(r.getheader("content-length", 0))
            try:
                data = r.read()
            except http.client.IncompleteRead as e:  # the model dropped the connection: pass that on as it is
                data = e.partial
        except (http.client.HTTPException, OSError):
            return self.connection.close()
        self.send_response(r.status)
        for k in ("content-type", "retry-after"):
            if r.getheader(k):
                self.send_header(k, r.getheader(k))
        self.send_header("content-length", str(length))
        self.end_headers()
        self.wfile.write(data)


class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 64

    def get_request(self):
        return super().get_request()[0], ("unix", 0)

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


S(sys.argv[1], H).serve_forever()
