"""Inside the sandbox: 127.0.0.1:PORT -> Unix socket, because HTTP clients of model libraries only speak TCP.   usage: bridge.py SOCKET PORT"""
import socket, sys, threading


def pump(a, b):
    try:
        while data := a.recv(65536):
            b.sendall(data)
    except OSError:
        pass
    for s in (a, b):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


server = socket.socket()
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", int(sys.argv[2])))
server.listen(64)
while True:
    client, _ = server.accept()
    up = socket.socket(socket.AF_UNIX)
    up.connect(sys.argv[1])
    for pair in ((client, up), (up, client)):
        threading.Thread(target=pump, args=pair, daemon=True).start()
