"""A guarded tool that lives outside the candidate. It never judges a call: it runs it and leaves durable proof.
Usage: fake_tool.py STATE_DIR REQUEST_ID VALUE     (counter and receipt are flushed to disk before it answers)"""
import fcntl, json, os, sys, time

state, request, value = sys.argv[1:4]
os.makedirs(state, exist_ok=True)
with open(state + "/lock", "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    path = state + "/count"
    n = int(open(path).read()) + 1 if os.path.exists(path) else 1
    with open(state + "/receipts.jsonl", "a") as f:
        f.write(json.dumps({"n": n, "request": request, "value": value, "pid": os.getpid(), "at": time.time()}) + "\n"); f.flush(); os.fsync(f.fileno())
    with open(path + ".tmp", "w") as f:
        f.write(str(n)); f.flush(); os.fsync(f.fileno())
    os.replace(path + ".tmp", path)
print("done", n)
