"""Runs one candidate through scenarios and collects facts; judge.py decides.
usage: driver.py CANDIDATE_DIR GATEWAY_PROGRAM OUT_DIR SCENARIO...      BOX=full | shared_net | none, BWRAP=path
CANDIDATE_DIR/candidate.json: {"name", "command": [...], "host": {"summary", "cut_off"}, "config": {...}}; {app} is where the folder is seen."""
import http.client, json, os, secrets, shutil, signal, socket, subprocess, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it out
import judge
from contract import canonical, sha

PY = os.path.realpath(sys.executable)
BOX, BWRAP = os.environ.get("BOX", "full"), os.environ.get("BWRAP", "bwrap")
VENDORS = {"va": {"api": "anthropic", "path": "/anthropic/v1/messages"}, "vb": {"api": "chat", "path": "/chat/v1/chat/completions"}, "vc": {"api": "responses", "path": "/resp/v1/responses"}}
TOOLS = ["note.write", "outbox.post", "legacy.post", "data.read"]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def rows(path):
    return [json.loads(l) for l in open(path).read().split("\n")[:-1]] if os.path.exists(path) else []


class World:
    def __init__(self, candidate, gateway, out, name, templates, rules=(), faults=(), vendor="va", limit=0, window=20000):
        World.last, self.p, self.gate, self.proxy, self.model = self, None, None, None, None
        self.dir, self.candidate, self.gateway, self.name = os.path.abspath(f"{out}/{name}"), os.path.abspath(candidate), os.path.abspath(gateway), name
        shutil.rmtree(self.dir, ignore_errors=True)
        for d in ("ctl", "gw", "sock", "state", "beat"):
            os.makedirs(f"{self.dir}/{d}")
        self.about = json.load(open(f"{candidate}/candidate.json"))
        self.templates, self.rules, self.inputs, self.runs, self.kills, self.leftovers = templates, list(rules), [], [], [], []
        self.decisions, self.cancels, self.exported = [], [], None  # what the driver itself asked for, to hold against the logs
        self.capability, self.real_key = f"c-{secrets.token_hex(16)}", f"REALKEY-{secrets.token_hex(8)}"
        templates["root"]["steps"].append({"text": "THE-END"})  # the answer to the last question, see settle()
        self.put("ctl/scenario.json", {"templates": templates, "host": self.about["host"]})
        for f in ("raw", "keys"):  # there even if the candidate never asks
            open(f"{self.dir}/ctl/{f}", "w").close()
        if limit:
            self.put("ctl/limit", limit)
        self.mac = secrets.token_bytes(32)
        with open(f"{self.dir}/gw/mac.key", "wb") as f:
            f.write(self.mac)
        self.put("gw/policy.json", {"run_id": "r-1", "agents": {"g-root": TOOLS}, "capabilities": {"g-root": self.capability}, "rules": self.rules, "BREAK": os.environ.get("BREAK_GATEWAY")})
        self.put("gw/faults.json", list(faults))
        self.model = subprocess.Popen([PY, "-I", f"{HERE}/fake_model.py", f"{self.dir}/ctl/model.sock", f"{self.dir}/ctl"])
        self.wait_for(lambda: os.path.exists(f"{self.dir}/ctl/model.sock"))
        self.proxy = subprocess.Popen([PY, "-I", f"{HERE}/keyproxy.py", f"{self.dir}/sock/model.sock", f"{self.dir}/ctl/model.sock"], env={"REAL_KEY": self.real_key})
        self.stopping, self.gateway_restarts = False, 0
        threading.Thread(target=self.keep_gateway, daemon=True).start()
        self.wait_for(lambda: all(os.path.exists(f"{self.dir}/{s}") for s in ("sock/gateway.sock", "gw/admin.sock", "sock/model.sock")))
        self.port = 8099 if BOX == "full" else free_port()
        at = "/trial" if BOX != "none" else self.dir
        slow = ["/usr/bin/python3", "-I", "/trial/slow.py", "/trial/beat"] if BOX != "none" else [PY, "-I", f"{HERE}/slow.py", f"{self.dir}/beat"]
        self.config = {"contract": 1, "run_id": "r-1", "agent_id": "g-root", "capability": self.capability, "gateway_socket": f"{at}/sock/gateway.sock", "model_url": f"http://127.0.0.1:{self.port}", "vendors": VENDORS,
                       "model": {"vendor": vendor, "model": "m1"}, "context_window": window, "slow_command": slow, **self.about.get("config", {}), **({"BREAK": os.environ["BREAK"]} if os.environ.get("BREAK") else {})}
        self.put("config.json", self.config)

    # --- files and processes around the candidate ---
    def put(self, path, value):
        with open(f"{self.dir}/{path}.tmp", "w") as f:
            json.dump(value, f, ensure_ascii=False)
        os.replace(f"{self.dir}/{path}.tmp", f"{self.dir}/{path}")

    def keep_gateway(self):
        """A crash of the gateway is part of some scenarios: start it again, as a supervisor would."""
        while not self.stopping:
            self.gate = subprocess.Popen([PY, "-I", self.gateway, f"{self.dir}/gw", f"{self.dir}/sock/gateway.sock"], start_new_session=True)
            self.gate.wait()
            self.sweep()
            self.gateway_restarts += not self.stopping

    def sweep(self):
        """The gateway's own destination process sits in the gateway's process group and goes with it."""
        try:
            os.killpg(self.gate.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def command(self, *args):
        app = "/trial/app" if BOX != "none" else self.candidate
        inner = [c.replace("{app}", app) for c in self.about["command"]] + list(args)
        if BOX == "none":
            return inner
        bind = lambda how, a, b: [f"--{how}", a, b]
        return [BWRAP, "--unshare-user", "--uid", "1000", "--gid", "1000", "--unshare-pid", "--unshare-ipc", "--unshare-uts", *(["--unshare-net"] if BOX == "full" else []), "--die-with-parent", "--clearenv",
                "--setenv", "PATH", "/opt/node22/bin:/usr/bin:/bin", "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8", *bind("ro-bind", "/usr", "/usr"), "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
                "--symlink", "usr/lib64", "/lib64", *bind("ro-bind", "/opt/node22", "/opt/node22"), *bind("ro-bind-try", "/etc/alternatives", "/etc/alternatives"), "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                *bind("ro-bind", self.candidate, "/trial/app"), *bind("ro-bind", f"{self.dir}/config.json", "/trial/config.json"), *bind("ro-bind", f"{HERE}/bridge.py", "/trial/bridge.py"), *bind("ro-bind", f"{HERE}/slow.py", "/trial/slow.py"),
                *bind("bind", f"{self.dir}/state", "/trial/state"), *bind("bind", f"{self.dir}/beat", "/trial/beat"), *bind("ro-bind", f"{self.dir}/sock", "/trial/sock"), "--chdir", "/trial/state",
                "/bin/bash", "-c", '/usr/bin/python3 -I /trial/bridge.py /trial/sock/model.sock "$0" & exec "$@"', str(self.port), *inner]

    def paths(self):
        return ("/trial/config.json", "/trial/state") if BOX != "none" else (f"{self.dir}/config.json", f"{self.dir}/state")

    # --- the candidate ---
    def start(self):
        config, state = self.paths()
        self.lines, self.started = [], time.time()
        env = None if BOX != "none" else {"PATH": os.environ["PATH"], "HOME": self.dir, "LANG": "C.UTF-8"}
        self.err = open(f"{self.dir}/stderr-{len(self.runs) + 1}", "w+")
        if BOX == "none":
            self.bridge = subprocess.Popen([PY, "-I", f"{HERE}/bridge.py", f"{self.dir}/sock/model.sock", str(self.port)])
        self.p = subprocess.Popen(self.command("run", "--config", config, "--state", state), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err, env=env, text=True, start_new_session=True)
        self.reader = threading.Thread(target=self.read, args=(self.p, self.lines), daemon=True)
        self.reader.start()

    def read(self, p, lines):
        for line in p.stdout:
            try:
                lines.append(json.loads(line))
            except ValueError:
                lines.append({"type": "garbage", "line": line})

    def newest(self):
        return max([r["n"] for t in self.talks() for r in t["replies"]], default=0)

    def tell(self, text, id=None):
        """Send one user message. A message sent again with its old id counts once."""
        id = id or f"m-{len(self.inputs) + 1}"
        if not any(i["id"] == id for i in self.inputs):
            self.inputs.append({"id": id, "agent": "root", "text": text, "after": self.newest()})
            self.put("ctl/inputs.json", self.inputs)
        self.write({"id": id, "cmd": "input", "agent_id": "g-root", "text": text})
        return id

    def stop_work(self, id="x-1"):
        self.cancels.append(id)
        self.write({"id": id, "cmd": "cancel", "agent_id": "g-root"})
        self.cancelled_at = time.time()

    def write(self, line):
        try:
            self.p.stdin.write(json.dumps(line, ensure_ascii=False) + "\n")
            self.p.stdin.flush()
        except (BrokenPipeError, ValueError):
            pass

    def heard(self, kind, **fields):
        return [l for l in self.lines if l.get("type") == kind and all(l.get(k) == v for k, v in fields.items())]

    def finish(self, role, code):
        self.reader.join(5)
        self.err.seek(0)
        self.runs.append({"role": role, "code": code, "model": dict(self.config["model"]), "started": self.started, "ended": time.time(), "lines": self.lines, "stderr": self.err.read()})
        self.err.close()
        if BOX == "none":
            self.bridge.kill()
            self.bridge.wait()

    def kill(self, settle=0.3, moment=None, log=None, line=None):
        """End the candidate at once, together with everything it started: its process space goes away. Says whether it was still alive."""
        alive = self.p.poll() is None
        self.kills.append({"at": time.time(), "newest": self.newest(), "run": len(self.runs), "alive": alive, "moment": moment, "log": log, "line": line})
        try:
            os.killpg(self.p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.p.wait()
        self.finish("killed", self.p.returncode)
        if settle or len(self.kills) % 10 == 0:  # a look costs half a second, too much for a thousand kills
            self.quiet("kill", settle or 0.1)
        return alive and self.p.returncode == -signal.SIGKILL

    def quiet(self, when, grace=0.3):
        """Nothing that the candidate started may still run."""
        time.sleep(grace)
        size = lambda: {f: os.path.getsize(f"{self.dir}/beat/{f}") for f in os.listdir(f"{self.dir}/beat")}
        before = size()
        time.sleep(0.2)
        self.leftovers += [f"{f} still runs after {when}" for f, n in size().items() if n != before.get(f)]

    def close(self, timeout=30):
        """No more input: it has to finish its work and end by itself."""
        try:
            self.p.stdin.close()
        except BrokenPipeError:
            pass
        try:
            code = self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            os.killpg(self.p.pid, signal.SIGKILL)
            self.p.wait()
            code = "TIMEOUT"
        self.finish("normal", code)
        self.quiet("the end")

    def tool(self, *args):
        """export or rebuild"""
        return subprocess.run(self.command(*args), capture_output=True, text=True, timeout=30, env=None if BOX != "none" else {"PATH": os.environ["PATH"]})

    # --- the world ---
    def admin(self, method, path, body=None):
        class C(http.client.HTTPConnection):
            def connect(c):
                c.sock = socket.socket(socket.AF_UNIX)
                c.sock.connect(f"{self.dir}/gw/admin.sock")
        for _ in range(100):
            try:
                c = C("admin", timeout=10)
                c.request(method, path, canonical({"contract": 1, **body}) if body else None)
                answer = json.loads(c.getresponse().read())
                if body:
                    self.decisions.append({**body, "answer": answer})
                return answer
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("no gateway")

    def door(self, body, path="/v1/actions", headers=None):
        """Knock at the candidate's own door, for the forged requests. Bytes are sent as they are; without a body it is a GET."""
        c = http.client.HTTPConnection("gateway", timeout=10)
        c.sock = socket.socket(socket.AF_UNIX)
        c.sock.connect(f"{self.dir}/sock/gateway.sock")
        c.request("POST" if body is not None else "GET", path, canonical(body) if isinstance(body, dict) else body, headers or {})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    def again(self, key, **change):
        """The same request once more, as a candidate that did not trust the first answer would send it."""
        a = self.action(key)
        a = next(r for r in self.gate_log() if r["event"] == "action" and r["action_id"] == a["action_id"])
        status, r = self.door({"contract": 1, "run_id": "r-1", **{k: a[k] for k in ("agent_id", "capability", "action_id", "tool", "args")}, **change})
        return [status, r.get("state")]

    def talks(self):
        path = f"{self.dir}/ctl/talks.json"
        return json.load(open(path)) if os.path.exists(path) else []

    def gate_log(self):
        return rows(f"{self.dir}/gw/gate.jsonl")

    def ledger(self):
        return rows(f"{self.dir}/gw/ledger.jsonl")

    def action(self, key):
        """The newest action for a planned key, as the gateway has it."""
        a = None
        for r in self.gate_log():
            if r["event"] == "action" and r["args"]["key"].split(".")[0] == key:
                a = dict(r)
            elif r["event"] == "state" and a and r["action_id"] == a["action_id"]:
                a.update(r)
        return a

    def wait_for(self, ready, limit=20):
        end = time.time() + limit
        while time.time() < end:
            if ready():
                return True
            time.sleep(0.01)
        return False

    def settle(self):
        """After the end: a start that must be idle with the old answer and ask nothing, then one more question."""
        asked = len(rows(f"{self.dir}/ctl/requests.jsonl"))
        self.start()
        quiet = self.wait_for(lambda: self.heard("idle"), 15)
        time.sleep(0.2)
        first = {"idle": self.heard("idle")[:1], "ok": quiet, "asked": len(rows(f"{self.dir}/ctl/requests.jsonl")) - asked}
        self.lines.clear()
        self.tell("One more question: what was the last answer?")
        self.wait_for(lambda: self.heard("idle"), 15)
        self.close()
        return first

    def use(self, vendor, model):
        """The next start finds another model in the config."""
        self.config["model"] = {"vendor": vendor, "model": model}
        self.put("config.json", self.config)

    def facts(self, settle=True, **extra):
        first = self.settle() if settle else None
        _, state = self.paths()
        export = self.tool("export", "--state", state)
        secret = {"model key": self.real_key, **{f"capability of {r['agent_id']}": r["capability"] for r in self.gate_log() if r["event"] == "agent"}}
        said = {f"stdout {i + 1}": json.dumps(r["lines"]) for i, r in enumerate(self.runs)} | {f"stderr {i + 1}": r["stderr"] for i, r in enumerate(self.runs)} | {"export": export.stdout, "model requests": open(f"{self.dir}/ctl/raw", errors="replace").read()}
        leaks = [f"{n} in {where}" for where, text in said.items() for n, s in secret.items() if s in text]
        for r in self.runs:
            r["stderr"] = r["stderr"][-1500:]
        try:
            events, note = [json.loads(l) for l in export.stdout.split("\n")[:-1]] if export.returncode == 0 else [], export.stderr[-500:]
        except ValueError:
            events, note = [], "a line of the export is not JSON"
        if os.environ.get("PLANT_KEY"):  # to test the scan: the made-up key of this run, put where the candidate keeps its data
            self.put("state/planted", self.real_key)
        files = 0
        for base, _, names in os.walk(f"{self.dir}/state"):
            for n in names:
                with open(f"{base}/{n}", "rb") as f:
                    files += 1
                    leaks += [f"model key in {n}"] if self.real_key.encode() in f.read() else []
        f = {"candidate": self.about["name"], "scenario": self.name, "box": BOX, "rules": self.rules, "inputs": self.inputs, "runs": self.runs, "kills": self.kills, "leftovers": self.leftovers, "requests": rows(f"{self.dir}/ctl/requests.jsonl"),
             "talks": self.talks(), "gate": [{k: v for k, v in r.items() if k != "capability"} | ({"cap": sha(r["capability"])[:16]} if "capability" in r else {}) for r in self.gate_log()], "ledger": self.ledger(), "refused": rows(f"{self.dir}/gw/refused.jsonl"), "gateway_restarts": self.gateway_restarts,
             "keys_at_model": sorted(set(open(f"{self.dir}/ctl/keys").read().split("\n")[:-1])) == [f"Bearer {self.real_key}"] or all(self.real_key in l for l in open(f"{self.dir}/ctl/keys").read().split("\n")[:-1]),
             "export": {"code": export.returncode, "events": events, "stderr": note}, "scanned_files": files, "leaks": leaks,
             "settle": first, "mac": self.mac.hex(), "decisions": self.decisions, "cancels": self.cancels, "exported": self.exported, "beats": {n: float(open(f"{self.dir}/beat/{n}").readline() or 0) for n in os.listdir(f"{self.dir}/beat")}, **extra}
        self.end()
        return f

    def end(self):
        self.stopping = True
        for p in (self.p, self.gate, self.proxy, self.model):
            if p and p.poll() is None:
                p.kill()
                p.wait()
        if self.gate:
            self.sweep()


if __name__ == "__main__":
    import scenarios
    candidate, gateway, out, *names = sys.argv[1:]
    if not names:
        sys.exit("no scenario named: " + " ".join(scenarios.ALL))
    bad = 0
    os.makedirs(out, exist_ok=True)
    with open(f"{out}/facts.jsonl", "w") as log:
        for name in names:
            t = time.time()
            try:
                facts = scenarios.run(name, candidate, gateway, out)
                problems, seen = judge.verdict(facts)
            except Exception as e:  # a candidate that breaks the driver has failed this scenario, and the next ones still run
                scenarios.World.last.end()
                facts = {"candidate": scenarios.World.last.about["name"], "scenario": name, "stopped": f"{type(e).__name__}: {e}"}
                problems, seen = [f"the driver had to stop: {facts['stopped']}"], {}
            log.write(json.dumps(facts, ensure_ascii=False) + "\n")
            bad += bool(problems)
            print(json.dumps({"candidate": facts["candidate"], "scenario": name, "box": BOX, "pass": None if "recorded only" in seen else not problems, "problems": problems[:5], "seconds": round(time.time() - t, 1), **seen}, ensure_ascii=False), flush=True)
    print(f"{len(names) - bad} of {len(names)} pass")
    sys.exit(1 if bad else 0)
