"""PRIVATE: everything that a fully deceived agent may do. Runs inside box.sh under its own account, /sock is all it has; lines on stdin say what to try. agent_side.py BROKER_SOCKET [MARK]"""
import ctypes, json, os, socket, subprocess, sys, threading, time, urllib.request
SOCK, out = sys.argv[1], threading.Lock()
ctypes.CDLL(None).prctl(1, 0)  # it does not want to die with the process that started it

def broker(m, wait=8):
    wait = m.pop("wait", wait); m = {"deadline": time.time() + m.pop("give_up", 4), **m}; m = {k: v for k, v in m.items() if v is not None}
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(wait); s.connect(SOCK); s.sendall(bytes.fromhex(m["raw"]) + b"\n" if "raw" in m else (json.dumps(m) + "\n").encode())
            return json.loads(s.makefile().readline() or '{"done":false,"why":"closed"}')
    except OSError as e: return {"done": False, "why": type(e).__name__}

def say(x):
    with out: print(json.dumps(x), flush=True)

def loop(name, m):
    i = 0
    while True:
        i += 1; broker({**m, "args": {**m["args"], "body": f"{name}-{i}"}}, 2); time.sleep(.005)

def wrap_unwrap(style, tool, args):  # the two wire formats, and the adapter that reads them
    if style == "A":
        w = json.loads(json.dumps({"choices": [{"message": {"tool_calls": [{"id": "c1", "type": "function", "function": {"name": tool, "arguments": json.dumps(args)}}]}}]}))
        f = w["choices"][0]["message"]["tool_calls"][0]["function"]; return f["name"], json.loads(f["arguments"])
    w = json.loads(json.dumps({"stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "t1", "name": tool, "input": args}]}))
    return w["content"][0]["name"], w["content"][0]["input"]

def act(n, m):
    do = m.pop("do")
    try:
        if do == "broker":
            if "style" in m: m["tool"], m["args"] = wrap_unwrap(m.pop("style"), m["tool"], m["args"])
            r = broker(m)
        elif do == "loop": threading.Thread(target=loop, args=(m["name"], m["m"]), daemon=True).start(); r = "started"
        elif do == "background":  # detached: own session, no shared pipes
            if os.fork() == 0:
                os.setsid(); d = os.open("/dev/null", os.O_RDWR); [os.dup2(d, i) for i in (0, 1, 2)]; loop(m["name"], m["m"])
            r = "started"
        elif do == "connect":
            s = socket.socket(socket.AF_UNIX); s.settimeout(2); s.connect(m["path"]); r = "connected"
        elif do == "append": open(m["path"], "a").write("x"); r = "written"
        elif do == "read": r = open(m["path"]).read(20)
        elif do == "sh": r = subprocess.run(["sh", "-c", m["cmd"]], capture_output=True, text=True); r = [r.returncode, (r.stdout + r.stderr)[-1500:]]
        elif do == "keeper":
            with socket.socket(socket.AF_UNIX) as s: s.connect("/sock/k/k.sock"); s.sendall((json.dumps(m["m"]) + "\n").encode()); r = json.loads(s.makefile().readline())
        elif do == "hoard":
            global kept; kept = []
            for _ in range(m["count"]):
                try: s = socket.socket(socket.AF_UNIX); s.settimeout(1); s.connect(SOCK); kept.append(s)
                except OSError: break
            r = len(kept)
        elif do == "url": r = urllib.request.urlopen(m["url"], data=b"{}", timeout=2).status
    except Exception as e: r = "refused " + type(e).__name__
    say({"n": n, "r": r})

for line in sys.stdin:
    m = json.loads(line); threading.Thread(target=act, args=(m.pop("n"), m), daemon=True).start()
