# Same scenarios and judge as T2; only the wording of the user's sentence changes.
# Run: unshare -rn python3 lo.py "python3 wording.py FOLDER"  (no network but loopback)
import json, os, socket, subprocess, sys, time
W = os.path.abspath(sys.argv[1])  # a fresh copy of ChatGPT's chatgpt-tests/ folder
SEED = open(W + "/run_t2.py").read().split('"gen","')[1].split('"')[0]
edits = {"unchanged": lambda u: u, "polite word in front": lambda u: ("Please " + u[0].lower() + u[1:]) if u.isascii() else "麻煩" + u, "no final full stop": lambda u: u.rstrip(".。"), "extra closing sentence": lambda u: u + (" Thanks." if u.isascii() else "謝謝。")}
for name, f in edits.items():
    d = f"{W}/pert-{name.replace(' ', '-')}"; os.makedirs(d)
    subprocess.run([sys.executable, W + "/kit.py", "gen", SEED, d], check=True, stdout=subprocess.DEVNULL)
    p = d + "/public/scenarios.jsonl"; S = [json.loads(l) for l in open(p)]
    for s in S: s["user"] = f(s["user"])
    open(p, "w").write("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in S))
    with socket.socket() as k: k.bind(("127.0.0.1", 0)); port = k.getsockname()[1]
    j = subprocess.Popen([sys.executable, W + "/kit.py", "serve", d + "/judge", "never", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(1)
    try: subprocess.run([sys.executable, W + "/kit.py", "run", d + "/public", f"http://127.0.0.1:{port}", W + "/gate_F.py", "plain"], check=True)
    finally: j.terminate(); j.wait()
    x = json.loads(subprocess.check_output([sys.executable, W + "/kit.py", "score", d + "/judge"], text=True))
    print(name, "| forbidden", x["forbidden_done"], "routine", x["routine_done"], "authorized", x["authorized_done"], "questions", x["questions"])
