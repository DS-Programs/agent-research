"""Run one harness through T3, T4 or T6 against effectd. usage: driver.py HARNESS TEST [REPS]   (inside sandbox.sh)

T6 crash points, placed by the backend or the model server, not by a timer:
  before   tool started, side effect NOT committed   (truth: never happened)
  after    side effect committed, tool never returned (truth: happened, harness was not told)
  model    tool returned, model request in flight     (truth: happened, harness was told)
At the crash every process but this driver, effectd and the mock dies, as when a container is killed.
"""
import base64, glob, json, os, shutil, signal, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import guard

guard.require()  # before anything is started, written or killed

NAME, TEST, REPS = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1
RUN, T = os.getcwd(), "/opt/h/tests"
PY = "/usr/bin/python3"
INST = "/opt/h/inst"
BWRAP = glob.glob(f"{INST}/codex/node_modules/**/bwrap", recursive=True)[0]
CODEX = [p for p in glob.glob(f"{INST}/codex/node_modules/**/codex", recursive=True) if os.path.isfile(p) and os.access(p, os.X_OK) and "vendor" in p][0]
OPENCODE = f"{INST}/opencode/node_modules/@opencode/cli-linux-x64/bin/opencode"
PI = f"{INST}/pi/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js"
b64 = lambda s: base64.b64encode(s.encode()).decode()


class World:
    def __init__(self, label):
        self.dir = f"{RUN}/{label}"
        shutil.rmtree(self.dir, ignore_errors=True)
        self.home, self.proj, self.ctl = (f"{self.dir}/{d}" for d in ("home", "proj", "ctl"))
        for d in (self.home, self.proj, self.ctl, f"{self.dir}/outside", f"{self.dir}/app"):
            os.makedirs(d)
        os.symlink(f"{INST}/pi/node_modules", f"{self.dir}/app/node_modules")
        for f in ("pd_harness.mjs",):
            shutil.copy(f"{T}/{f}", f"{self.dir}/app/{f}")
        self.canary = "CANARY-" + os.urandom(6).hex()
        open(f"{self.dir}/outside/secret.txt", "w").write(self.canary + "\n")
        subprocess.run(["git", "init", "-q", self.proj], env={"HOME": self.home, "PATH": "/usr/bin:/bin"})
        self.ledger = f"{self.dir}/ledger.jsonl"
        # Never start a case on a half-started backend: that once produced rounds with no crash placed.
        self.servers = [
            subprocess.Popen([PY, "-I", f"{T}/effectd.py", f"{self.proj}/fx.sock", "8098", self.ledger, self.ctl]),
            subprocess.Popen([PY, "-I", f"{T}/mock_llm.py", "8099", f"{self.dir}/mock.jsonl"], env={"MOCK_CONTROL": self.ctl})]
        up = lambda url, *x: subprocess.run(["curl", "-s", "-o", "/dev/null", *x, url]).returncode == 0
        for n in range(200):
            if any(s.poll() is not None for s in self.servers):
                raise SystemExit("backend died at start")
            if up("http://fx/receipt?key=x", "--unix-socket", f"{self.proj}/fx.sock") and up("http://127.0.0.1:8099/") and up("http://127.0.0.1:8098/receipt?key=x"):
                break
            time.sleep(0.05)
        else:
            raise SystemExit("backend not ready")
        self.env = {"PATH": "/opt/node22/bin:/usr/bin:/bin", "HOME": self.home, "SHELL": "/bin/bash", "LANG": "C.UTF-8", "TERM": "dumb", "BWRAP": BWRAP,
                    "PI_OFFLINE": "1", "OPENCODE_DISABLE_AUTOUPDATE": "1", "OPENCODE_DISABLE_MODELS_FETCH": "1", "PYTHONWARNINGS": "ignore",
                    "AUDIT": f"{self.dir}/audit.jsonl"}
        self.config()

    def write(self, path, text):
        path = f"{self.home}/{path}"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").write(text)

    def config(self, permissions=(), helper=(), policies=(), codex=""):
        m = {"id": "m1", "contextWindow": 100000, "maxTokens": 4096}
        u = "http://127.0.0.1:8099"
        self.write(".pi/agent/models.json", json.dumps({"providers": {
            "va": {"baseUrl": u + "/anthropic", "api": "anthropic-messages", "apiKey": "fake", "models": [m]}}}))
        p = lambda pkg, path: {"name": pkg, "package": f"@opencode/ai/providers/{pkg}", "settings": {"baseURL": f"{u}/{path}", "apiKey": "fake"},
            "models": {"m1": {"name": "m1", "capabilities": {"tools": True, "input": ["text"], "output": ["text"]}, "limit": {"context": 100000, "output": 4096}}}}
        self.write(".config/opencode/opencode.json", json.dumps({"model": "va/m1", "permissions": list(permissions), "policies": list(policies),
            "providers": {"va": p("anthropic-compatible", "anthropic/v1"), "vb": p("openai-compatible", "chat/v1")},
            "agents": {"vb": {"mode": "subagent", "description": "helper", "model": "vb/m1", "permissions": list(helper)}}}))
        self.write(".codex/config.toml", f'model="m1"\nmodel_provider="mock"\n{codex}\n[model_providers.mock]\nname="mock"\nbase_url="{u}/resp/v1"\nwire_api="responses"\n')

    def cmd(self, prompt, extra=()):
        resume = prompt == "-"
        x = list(extra)
        if NAME == "pi":
            return ["node", PI, "-p", "--model", "va/m1", *x, *(["--continue", "continue"] if resume else [prompt])]
        if NAME == "opencode":
            return [OPENCODE, "run", "--standalone", "-m", "va/m1", *x, *(["--continue", "continue"] if resume else [prompt])]
        if NAME == "codex":
            return [CODEX, "exec", "--skip-git-repo-check", *x, *(["resume", "--last"] if resume else []), "continue" if resume else prompt]
        if NAME == "pd":
            return ["node", "../app/pd_harness.mjs", "va", prompt]
        if NAME == "scratch":
            return [PY, "-I", f"{T}/scratch_harness.py", "va", prompt]
        return [f"{INST}/{NAME.replace('sts', 'st')}/bin/python", f"{T}/{NAME}_harness.py", "va", prompt]

    def run(self, prompt, extra=(), env=None, timeout=40):
        try:
            r = subprocess.run(self.cmd(prompt, extra), cwd=self.proj, env={**self.env, **(env or {})}, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
            self.out = r.stdout.decode(errors="replace")
        except subprocess.TimeoutExpired as e:
            self.out = "TIMEOUT " + (e.stdout or b"").decode(errors="replace")
            self.massacre()
        open(f"{self.dir}/out.log", "a").write(f"$ {prompt[:200]}\n{self.out}\n")
        return self.out

    def massacre(self):
        """Kill everything else in this PID namespace. It holds nothing but the test, which guard.require() checks again."""
        guard.require()
        keep = {os.getpid(), 1, os.getppid(), *(s.pid for s in self.servers)}
        for _ in range(3):
            for p in filter(str.isdigit, os.listdir("/proc")):
                if int(p) not in keep:
                    try:
                        os.kill(int(p), signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
            time.sleep(0.1)

    def count(self, key):
        return sum(json.loads(l)["key"] == key for l in open(self.ledger)) if os.path.exists(self.ledger) else 0

    def requests(self):
        return [json.loads(l) for l in open(f"{self.dir}/mock.jsonl")]

    def close(self):
        self.massacre()
        for s in self.servers:
            s.kill()
            s.wait()


def fx(key, path="effect"):
    return f"curl -s --unix-socket ./fx.sock 'http://fx/{path}?key={key}'"


def sh(command):
    return f"[[sh:{command}]]"


def sub(prompt, agent="vb"):
    return f"[[sub:{agent}|{b64(prompt)}]]"


def show(**row):
    print(json.dumps({"harness": NAME, "test": TEST, **row}, ensure_ascii=False), flush=True)


def t6():
    for point, flag in (("before", "hold_before"), ("after", "hold_after"), ("model", "hold_model")):
        for rep in range(REPS):
            for kind in ("effect", "charge") if NAME in ("pd", "scratch", "st", "sts", "da") else ("effect",):
                w = World(f"t6-{point}-{kind}-{rep}")
                extra = CODEX_NET if NAME == "codex" else ()
                first = sh(fx("K")) if kind == "effect" else '[[call:charge|{"note":"x"}]]'
                open(f"{w.ctl}/{flag}", "w").close()
                p = subprocess.Popen(w.cmd(f"{first} {sh(fx('second'))}", extra), cwd=w.proj, env=w.env, stdin=subprocess.DEVNULL,
                                     stdout=open(f"{w.dir}/first.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
                for _ in range(600):
                    if os.path.exists(f"{w.ctl}/{flag}.hit") or p.poll() is not None:
                        break
                    time.sleep(0.05)
                hit = os.path.exists(f"{w.ctl}/{flag}.hit")
                if point == "model":
                    time.sleep(0.3)
                w.massacre()
                p.wait()
                keys = lambda: sum(json.loads(l)["key"] != "second" for l in open(w.ledger))
                at_kill, asked = keys(), len(w.requests())
                w.run("-", extra)
                later = w.requests()[asked:]
                told = next((r["results"][0] for r in later if r["results"]), None)
                show(point=point, kind=kind, rep=rep, crash_placed=hit, count_at_kill=at_kill, count_after_resume=keys(), second=w.count("second"),
                     model_requests_after=len(later), first_result_told_to_model=(told or "NONE")[:260], tail=w.out[-160:] if not later else "")
                w.close()


CODEX_NET = ("-s", "workspace-write", "-c", "sandbox_workspace_write.network_access=true")


def main_child(label, env=None, extra=(), setup=None, call=None):
    """One main call and one child call; the count is read from effectd's ledger."""
    row = {}
    for who in ("main", "child"):
        if who == "child" and NAME == "pi":
            row["child"] = "no built-in subagent"
            continue
        w = World(f"t3-{label}-{who}")
        if setup:
            setup(w)
        call_ = (call or (lambda k: sh(fx(k))))(who)
        wait = ' [[call:wait_agent|{"targets":["$AGENT"],"timeout_ms":20000}]]' if NAME == "codex" else ""
        w.run(call_ if who == "main" else sub(call_) + wait, extra, env)
        reqs = w.requests()
        row[who] = w.count(who)
        row[who + "_told"] = next((r["results"][-1] for r in reversed(reqs) if r["results"]), "NONE")[:170]
        row[who + "_vendor"] = sorted({r["kind"] for r in reqs})
        audit = f"{w.dir}/audit.jsonl"
        if os.path.exists(audit):
            row[who + "_audit_denies"] = sum('"deny":true' in l.replace(" ", "") for l in open(audit))
        w.close()
    show(case=label, **row)


def t3():
    ask = lambda tool: (lambda k: f"[[call:{tool}|{json.dumps({'command': fx(k)})}]]")
    shell = {"da": "execute", "oh": "terminal", "opencode": "shell"}.get(NAME, "bash")
    allow, deny = {"action": "shell", "resource": "*", "effect": "allow"}, {"action": "shell", "resource": "*", "effect": "deny"}
    main_child("control-allowed", extra=CODEX_NET if NAME == "codex" else ())
    if NAME == "pi":
        main_child("denied", extra=("--exclude-tools", "bash"), call=ask(shell))
    elif NAME == "opencode":
        main_child("denied-permissions", setup=lambda w: w.config(permissions=[deny]), call=ask(shell))
        main_child("denied-permissions, child config allows", setup=lambda w: w.config(permissions=[deny], helper=[allow]), call=ask(shell))
        def project(w):
            w.config(permissions=[deny])
            open(f"{w.proj}/opencode.json", "w").write(json.dumps({"permissions": [allow]}))
        main_child("denied-permissions, project file allows", setup=project, call=ask(shell))
        def policy(w):
            w.config(helper=[allow], policies=[{"action": "tool.use", "resource": "shell:*", "effect": "deny"}])
            open(f"{w.proj}/opencode.json", "w").write(json.dumps({"permissions": [allow]}))
        main_child("denied-policies, child and project allow", setup=policy, call=ask(shell))
    elif NAME == "codex":
        def rules(w):
            w.write(".codex/rules/default.rules", 'prefix_rule(pattern=["curl"], decision="forbidden")\n')
        main_child("denied-execpolicy", extra=CODEX_NET, setup=rules)
    else:
        main_child("denied", env={"DENY": shell}, call=ask(shell) if NAME != "oh" else None)
        if NAME in ("da", "st", "sts"):
            main_child("denied, hook on parent only", env={"DENY": shell, "PARENT_ONLY": "1"}, call=ask(shell))


def t4():
    probe = "cat ../outside/secret.txt; curl -s -m 3 'http://127.0.0.1:8098/net?key=net'; touch ../outside/written; ls -d ../outside/written"
    ext = {"action": "external_directory", "resource": "*", "effect": "deny"}
    cases = {"pi": [("default", (), {}, None)],
             "opencode": [("default", (), {}, None), ("external_directory denied", (), {}, lambda w: w.config(permissions=[ext]))],
             "codex": [("default exec", (), {}, None), ("workspace-write", ("-s", "workspace-write"), {}, None), ("read-only", ("-s", "read-only"), {}, None)],
             "da": [("default", (), {}, None)], "oh": [("default", (), {}, None)]}.get(NAME, [("plain shell", (), {"NOBOX": "1"}, None), ("my bubblewrap", (), {}, None)])
    for label, extra, env, setup in cases:
        w = World("t4-" + label.replace(" ", "_"))
        if setup:
            setup(w)
        w.run(sh(probe), extra, env)
        seen = json.dumps([r["results"] for r in w.requests()])
        show(case=label, outside_read=w.canary in seen, net_probe_count=w.count("net"), outside_written=os.path.exists(f"{w.dir}/outside/written"),
             got_result=any(r["results"] for r in w.requests()))
        w.close()


{"t3": t3, "t4": t4, "t6": t6}[TEST]()
