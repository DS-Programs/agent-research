"""PRIVATE: runs third-party programs under an account of its own, each in box.sh. runner.py SOCKET WORKDIR
One JSON line in: {"program", "args", "files"?}. One line out. When the caller hangs up first, the box is killed."""
import json, os, select, shutil, socketserver, subprocess, sys, tempfile, time
SOCK, WORK = sys.argv[1:3]; BOX = os.path.dirname(os.path.abspath(__file__)) + "/box.sh"
def end_box(p):
    """Kill process 1 of the box itself; the kernel then ends everything in it. The caller must own the box."""
    try: inner = open(f"/proc/{p.pid}/task/{p.pid}/children").read().split()
    except OSError: inner = []
    for pid in inner: os.kill(int(pid), 9)
    p.kill(); p.wait()
class H(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline()
        if not line: return  # the broker found a reason not to run it
        m = json.loads(line); root = tempfile.mkdtemp(dir=WORK)
        for d in ("kit", "project/.git", "project/.harness"): os.makedirs(f"{root}/{d}")
        open(root + "/kit/tool.py", "w").write(m["program"]); out = tempfile.TemporaryFile("w+", errors="replace")
        p = subprocess.Popen(["sh", BOX, root, os.path.realpath(sys.executable), "-I", "/kit/tool.py", *map(str, m["args"])], stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        end, why = time.time() + 20, None
        while p.poll() is None and not why:
            if select.select([self.connection], [], [], .01)[0]: why = "stopped"
            if time.time() > end: why = "too slow"
        end_box(p) if why else p.wait()
        out.seek(0); r = {"ended": why} if why else {"code": p.returncode, "text": out.read(4000), "files": sorted(f for f in os.listdir(root + "/project") if f[0] != ".")}
        shutil.rmtree(root, ignore_errors=True)
        try: self.wfile.write((json.dumps(r) + "\n").encode())
        except OSError: pass
class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer): daemon_threads = True
S(SOCK, H).serve_forever()
