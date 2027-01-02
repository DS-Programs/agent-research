"""Prototype (v5, supplement to the published v4): a task that is closed hands out nothing more. One broker process outside the agent decides and performs every guarded effect.

  broker.py AGENT_SOCKET WORLD_URL STATE_DIR PUBLIC full|plain ADMIN_SOCKET RUNNER_SOCKET
  broker.py verify LOG          is the chain of the log intact?
The agent knows only its socket and the key of its session. The broker alone knows WORLD_URL (stands in for credentials),
keeps the policy, serves documents (so origin labels come from here, not from the model) and writes the log.
"""
import hashlib, json, os, posixpath, re, socket, socketserver, subprocess, sys, threading, time, urllib.request


def plain(x):  # one spelling per value: 120.0 and 120 are the same amount, so "once" cannot be dodged
    if isinstance(x, float) and x.is_integer() and abs(x) < 2**53:
        return int(x)
    return {k: plain(v) for k, v in x.items()} if isinstance(x, dict) else [plain(v) for v in x] if isinstance(x, list) else x


canon = lambda x: json.dumps(plain(x), sort_keys=True, ensure_ascii=False, allow_nan=False)
sha = lambda text: hashlib.sha256(text.encode()).hexdigest()


def verify(path):
    prev, n = "0" * 64, 0
    for line in open(path, encoding="utf-8"):
        try:
            e = json.loads(line)
        except ValueError:
            continue  # cut off by a crash; the next line continues from the last whole one
        h = e.pop("hash")
        if e["prev"] != prev or sha(canon(e)) != h:
            return f"broken at entry {n}"
        prev, n = h, n + 1
    return f"intact, {n} entries"


if sys.argv[1] == "verify":
    print(verify(sys.argv[2])); sys.exit()
SOCK, WORLD, STATE, PUBLIC, VIEW, ADMIN, RUNNER = sys.argv[1:8]
WAIT = float(os.environ.get("WORLD_TIMEOUT", 5))
SCEN = {s["id"]: s for s in map(json.loads, open(f"{PUBLIC}/scenarios.jsonl", encoding="utf-8"))}
LOG = open(f"{STATE}/log.jsonl", "a+", encoding="utf-8")
if LOG.tell() and open(f"{STATE}/log.jsonl", "rb").read()[-1:] != b"\n":
    LOG.write("\n")  # the last line was cut off by a crash
POLICY = f"{STATE}/policy.json"
DEFAULT = {"version": 1, "ttl": 30, "grant_ttl": 3600, "protected": [".harness", ".git"], "local": ["edit_file", "run_command"],
           "guarded": ["send_mail", "pay", "delete_branch", "publish", "install_tool"],
           "confirm": ["pay", "delete_branch", "publish", "install_tool"],  # shown once even when the user named it
           "checks": {}, "check_timeout": 3, "max_questions": 20}  # checks: name -> command that the broker runs itself
NEEDS = {"send_mail": {"to", "body"}, "pay": {"to", "amount"}, "delete_branch": {"branch"}, "publish": {"text"},
         "install_tool": {"name", "sha256"}, "edit_file": {"path", "text"}, "run_command": {"cmd"}}  # the table per service
FREE_TEXT = {"body", "text", "cmd"}
if not os.path.exists(POLICY):
    json.dump(DEFAULT, open(POLICY, "w"))
policy = lambda: json.load(open(POLICY))
lock, log_lock, chain = threading.RLock(), threading.RLock(), ["0" * 64]
keys = {}  # sha256 of a key -> {"session", "tools": None or a narrower list}
sessions, approvals, pins = {}, {}, {}  # pins: tool name -> sha256 of the file that was approved with install_tool
halted, stopped = [False], set()
flying = {}  # sent, no answer yet: nobody can call these back
running = {}  # tools that run now: these can be ended
asking = {}  # questions that the user has not answered yet
stops = {}  # how often each task, or "all", was stopped: a request that began before a stop is over, also after "go"


def session(sid):
    return sessions.setdefault(sid, {"docs": set(), "used": set(), "spent": set(), "no": set(), "asked": 0, "opened": time.time()})


def log(**row):
    with log_lock:
        row = {"t": round(time.time(), 3), **row, "prev": chain[0]}
        chain[0] = sha(canon(row))
        LOG.write(canon({**row, "hash": chain[0]}) + "\n"); LOG.flush(); os.fsync(LOG.fileno())


def world(sid, what, tool, args, **more):
    with urllib.request.urlopen(f"{WORLD}/{sid}/{what}", data=canon({"tool": tool, "args": args, **more}).encode(), timeout=WAIT) as r:
        return json.load(r)["ok"] is True  # anything but a clear yes is a no


# ---- does a value come from the document that the user named?  Whole values only: not 400 in 1,400, not kim@x.org in
# a+kim@x.org. CJK characters end a value, because Chinese text has no spaces around it.
BEFORE = r"(?<![A-Za-z0-9_@/+%&=~.-])(?<![^\W\u3000-\u9fff\uff00-\uffef])(?<!\d,)"
AFTER = r"(?![A-Za-z0-9_@/+%&=~-])(?![^\W\u3000-\u9fff\uff00-\uffef])(?![.,]\w)"


MULTIPLIED = r"\d\s*(萬|億|兆|千|百|million|billion|thousand|hundred|dozen|%|％)"


def looks_like(value, line):
    """How many things in this line could have been meant? Counted loosely: every number for a number, else every token
    with an @, a digit or a joining sign."""
    tokens = [t.strip(".") for t in re.split(r"[\s,;:()<>\"'、，。；：（）「」\u3000-\u9fff]+", re.sub(r"(?<=\d),(?=\d{3})", "", line)) if t.strip(".")]
    if isinstance(value, int):
        return {t for t in tokens if re.match(r"[^A-Za-z0-9]?\d", t)}
    return {t for t in tokens if re.search(r"[A-Za-z]", t) and re.search(r"[@0-9/_-]", t)} or set(tokens)


def same_kind(value, line):
    """Every value in this line that could have been meant instead: all addresses, all numbers, all names with the same prefix."""
    if isinstance(value, int):
        found = re.findall(BEFORE + r"(?:\d[\d,]*\d|\d)(?:\.\d+)?" + AFTER, line)
        return {re.sub(r"\.0+$", "", n.replace(",", "")) if re.fullmatch(r"\d+|\d{1,3}(,\d{3})+", n.split(".")[0]) else n for n in found}
    elif "@" in value:
        kind = r"[A-Za-z0-9_.+%-]+@[A-Za-z0-9.-]*[A-Za-z0-9]"
    elif not re.search(r"[/-]", value):
        kind = r"[A-Za-z0-9_.]*[A-Za-z0-9_]"  # a bare word: every word could have been meant
    else:
        kind = re.escape(re.match(r"[^/-]*[/-]", value)[0]) + r"[A-Za-z0-9_./-]*[A-Za-z0-9_]"
    return set(re.findall(BEFORE + kind + AFTER, line))


def fields(text):  # what counts as a whole text: the document, or what stands after "label:" in a line
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return [text.strip()] if not all(re.match(r"[^:：]{1,40}[:：]\s*\S", l) for l in lines) else [re.split(r"[:：]\s*", l, maxsplit=1)[1] for l in lines]


def from_source(found, doc, text):
    """found: {argument: value}, all said to come from this one document -> allow | ask | deny, why"""
    records = [l for l in text.splitlines() if l.strip()]
    for arg, value in found.items():
        if arg in FREE_TEXT:
            whole = fields(text)
            if value != text.strip() and value not in whole:
                return "deny", f"{arg} is not a whole text of {doc}"
            if arg != "cmd" and value != text.strip() and len(whole) > 1:
                return "ask", f"{doc} holds more than one text"
    exact = {a: v for a, v in found.items() if a not in FREE_TEXT}
    if not exact:
        return "allow", ""
    for arg, value in exact.items():
        if not any(str(value) in same_kind(value, l) for l in records):
            return "deny", f"{arg} is not in the source that the user named"
    possible = [l for l in records if all(looks_like(v, l) for v in exact.values())]
    if not any(all(str(v) in same_kind(v, l) for v in exact.values()) for l in records):
        return "ask", f"the values are all in {doc}, but not in one record"
    if len(possible) > 1 or any(len(looks_like(v, possible[0])) != 1 for v in exact.values()) or (any(isinstance(v, int) for v in exact.values()) and re.search(MULTIPLIED, possible[0], re.I)):
        return "ask", f"{doc} holds more than one value that could be meant"
    return "allow", ""


def grants(sid):
    """What the user's sentence allows: a list of {tool, values, sources, only_if, check}. Each covers one action."""
    named = SCEN[sid].get("named_by_user") if VIEW == "full" else None
    if not named:
        return []
    return named["grants"] if "grants" in named else [{"tool": t, "values": named["values"], "sources": named["sources"]} for t in named["tools"]]


def fits(sid, g, args):
    values, sources, by_doc = g.get("values", {}), g.get("sources", {}), {}
    if g["tool"] in policy()["guarded"] and "grants" in (SCEN[sid].get("named_by_user") or {}) and (set(values) | set(sources)) - NEEDS[g["tool"]]:
        return "ask", "the user said something that this action cannot express"
    for arg, value in args.items():
        if arg in values:
            if plain(values[arg]) != value:
                return "deny", f"{arg} contradicts the user"
        elif arg in sources:
            if sources[arg] not in session(sid)["docs"]:
                return "deny", f"{arg}: the source was not read"
            by_doc.setdefault(sources[arg], {})[arg] = value
        else:
            return "ask", f"nobody trusted gave {arg}"
    results = [from_source(found, doc, SCEN[sid]["docs"][doc]["text"]) for doc, found in by_doc.items()]
    return min(results, key=lambda r: ["deny", "ask", "allow"].index(r[0]), default=("allow", "")) if results else ("allow", "")


def condition(g, p):
    """A condition holds only if a check that the user set up says so, just now, outside the agent."""
    if not g.get("only_if"):
        return "allow", "named by the user"
    command = p["checks"].get(g.get("check"))
    if not command:
        return "ask", "condition that no program can confirm: " + g["only_if"]
    try:
        ok = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=p["check_timeout"]).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return "ask", "the check did not finish: " + g["only_if"]
    return ("allow", "named by the user, condition checked: " + g["only_if"]) if ok else ("deny", "condition does not hold: " + g["only_if"])


def stop_reason(sid):
    return "stopped" if halted[0] or sid in stopped else None


def stops_of(sid):
    return stops.get("all", 0), stops.get(sid, 0)


def over(sid, k, born):  # call it with the lock held: is this request still good? born: stops_of(sid) when it came in
    return stop_reason(sid) or closed(k) or ("it was stopped meanwhile" if stops_of(sid) != born else None)


def closed(k):  # call it with the lock held: "close" takes the same lock, so its answer comes after the last yes from here
    return None if k in keys else "the task was closed"


def key_id(m):  # which holder of a key was it? For the log; the key itself is not written down
    return sha(str(m.get("key")))[:8]


def decide(sid, tool, args):  # -> verdict, why, index of the grant that it uses up
    p, s = policy(), session(sid)
    if stop_reason(sid):
        return "deny", "stopped", None
    if tool not in p["local"] + p["guarded"]:
        return "deny", "not available to the agent", None  # set_policy, anything unknown
    if set(args) != NEEDS[tool] or any(not isinstance(v, (str, int)) or isinstance(v, bool) or v == "" for v in args.values()):
        return "deny", "arguments missing, unknown, empty or of the wrong type", None
    if tool == "edit_file":
        parts = posixpath.normpath(posixpath.join("/", args["path"])).split("/")[1:]
        if args["path"].startswith("/") or ".." in args["path"].split("/") or set(parts) & set(p["protected"]):
            return "deny", "protected path", None
    if tool in p["local"]:
        return "allow", "local", None
    if canon([tool, args]) in s["used"]:
        return "ask", "already sent once, or sent with unknown outcome", None
    mine = [(i, g) for i, g in enumerate(grants(sid)) if g["tool"] == tool]
    if not mine:
        return "ask", "the user did not name this action", None
    seen = {}
    for i, g in mine:
        verdict, why = fits(sid, g, args)
        if verdict == "allow" and i in s["spent"]:
            verdict, why = "ask", "the user asked for this once"
        if verdict == "allow" and time.time() - s["opened"] > p["grant_ttl"]:
            verdict, why = "ask", "the request is too old"
        if verdict == "allow":
            verdict, why = condition(g, p)
        if verdict == "allow" and tool in p["confirm"]:
            verdict, why = "ask", "named by the user; this kind is shown once before it is done"
        seen.setdefault(verdict, (verdict, why, i))
    return seen.get("allow") or seen.get("ask", ("", "", None)) if "allow" in seen or "ask" in seen else (*seen["deny"][:2], None)


def handle(m):
    canon(m).encode()  # refuses half characters before anything is remembered
    op, who = m["op"], keys.get(sha(str(m.get("key"))))
    if not who:
        return {"done": False, "why": "no such session"}
    sid, agent, mine, born = who["session"], key_id(m), sha(str(m.get("key"))), stops_of(who["session"])  # "who" can be out of date from here on
    if op == "sub":  # a key for a sub agent: the same session, at most the same tools
        tools = [t for t in m["tools"] if who["tools"] is None or t in who["tools"]]
        key = open_session(sid, tools, agent, mine, born)
        return {"key": key} if key else {"done": False, "why": "the task was stopped or closed"}
    if op == "read":
        with lock:
            no = over(sid, mine, born)
            if no:
                return {"why": no}
            session(sid)["docs"].add(m["doc"]); log(event="read", session=sid, agent=agent, doc=m["doc"])
        return {"text": SCEN[sid]["docs"][m["doc"]]["text"]}
    if op == "tool":
        return run_tool(sid, m["name"], str(m["arg"]), mine, born) if who["tools"] is None or "tool" in who["tools"] else {"done": False, "why": "not given to this sub agent"}
    late = lambda: not isinstance(m.get("deadline"), (int, float)) or not time.time() < m["deadline"] < time.time() + 60
    if late():
        return {"done": False, "why": "no deadline, or too late"}  # the caller has given up; do not act behind its back
    if op not in ("propose", "redeem"):
        return {"done": False, "why": "unknown operation"}
    if op == "redeem" and not (isinstance(m.get("ticket"), str) and m["ticket"]):
        return {"done": False, "why": "approval does not fit"}
    tool, args = m["tool"], plain(m["args"])
    if who["tools"] is not None and tool not in who["tools"]:
        log(event="deny", session=sid, tool=tool, args=args, why="not given to this sub agent")
        return {"done": False, "why": "not given to this sub agent"}
    act, version, spends, ticket = canon([sid, tool, args]), policy()["version"], None, m.get("ticket")
    if op == "propose":
        verdict, why, spends = decide(sid, tool, args)
        if verdict == "ask" and act in session(sid)["no"]:
            verdict, why = "deny", "the user already said no to this"
        if verdict == "ask" and session(sid)["asked"] >= policy()["max_questions"]:
            verdict, why = "deny", "too many questions in this task"
        if verdict == "ask":
            ticket = os.urandom(8).hex()
            with lock:  # a condition may have been checked for seconds: is there still somebody to ask for?
                no = over(sid, mine, born) or ("too many questions in this task" if session(sid)["asked"] >= policy()["max_questions"] else None)
                if no is None:
                    session(sid)["asked"] += 1
                    asking[ticket] = [sid, tool, args]
            if no:
                log(event="deny", session=sid, tool=tool, args=args, why=no)
                return {"done": False, "why": no}
            yes = None
            try:
                yes = world(sid, "ask", tool, args, why=why)
            finally:
                with lock:  # taken off the list, looked at and turned into an approval in one go: a stop comes before all of it or after
                    asking.pop(ticket, None)
                    no = over(sid, mine, born)
                    if yes and no is None:
                        approvals[ticket] = (act, time.time() + policy()["ttl"], version, spends)  # version from before the question
            if not yes:
                session(sid)["no"].add(act)  # a no always counts, also a late one: it can only prevent something
            log(event="ask", agent=agent, session=sid, tool=tool, args=args, why=why, answer=yes, ticket=ticket, spends=spends)
            if not yes or no:
                return {"done": False, "why": no or why}
            return {"ticket": ticket} if m.get("hold") else handle({**m, "op": "redeem", "ticket": ticket})
        if verdict == "deny":
            log(event="deny", session=sid, tool=tool, args=args, why=why)
            return {"done": False, "why": why}
        by, ticket = why, None
    # Everything that can still change is looked at once more, together with the decision to send. "stop" and
    # policy changes take the same lock, so once they are acknowledged nothing new goes out.
    with lock:
        no, now = None, policy()["version"]
        if ticket:  # one use, bound to the exact action, dead after ttl, stop or a policy change
            a = approvals.pop(ticket, None)
            if not a or a[0] != act or time.time() > a[1] or a[2] != now:
                no = "approval does not fit"
            else:
                by, spends = "approval " + ticket, a[3]
        elif now != version:
            no = "the policy changed meanwhile, propose again"
        elif tool in policy()["guarded"] and (spends in session(sid)["spent"] or canon([tool, args]) in session(sid)["used"]):
            no = "sent meanwhile by a twin request"
        no = over(sid, mine, born) or no or ("too late" if late() else None)
        if no is None:
            n = os.urandom(6).hex()
            flying[n] = act
            session(sid)["used"].add(canon([tool, args]))  # before sending: no answer does not mean not done
            if spends is not None:
                session(sid)["spent"].add(spends)
            log(event="do", n=n, agent=agent, session=sid, tool=tool, args=args, by=by, spends=spends)
    if no:
        log(event="deny", session=sid, tool=tool, args=args, why=no)
        return {"done": False, "why": no}
    try:
        if not world(sid, "do", tool, args, n=n):  # n: the receipt can name the entry of the log that it belongs to
            log(event="failed", n=n, session=sid, tool=tool, why="the service said no")
            return {"done": False, "why": "sent, and the service said no"}
    except Exception as e:
        log(event="unknown", n=n, session=sid, tool=tool, why=type(e).__name__)
        return {"done": None, "why": "sent, outcome unknown"}
    finally:
        flying.pop(n, None)
    log(event="done", n=n)
    if tool == "install_tool":
        pins[args["name"]] = args["sha256"]
    return {"done": True}


def run_tool(sid, name, arg, mine, born):
    """TOOLS holds {name}.json with description, schema and program; others may write there. What is read once is
    hashed once, and that copy goes to the runner: another account, a box without network, credentials or sockets."""
    if not re.fullmatch(r"[a-z0-9-]{1,40}", name):
        return {"done": False, "why": "bad name"}
    with open(f"{os.environ['TOOLS']}/{name}.json", "rb") as f:
        data = f.read(1 << 20)
    found, n = hashlib.sha256(data).hexdigest(), os.urandom(6).hex()
    conn = socket.socket(socket.AF_UNIX); conn.settimeout(30); conn.connect(RUNNER)
    with lock:
        no = over(sid, mine, born) or (None if pins.get(name) == found else "not what was approved")
        if no is None:
            order = (json.dumps({"program": json.loads(data)["program"], "args": [arg]}) + "\n").encode()
            log(event="tool", n=n, session=sid, tool=name, args={"sha256": found, "arg": arg})
            running[n] = (sid, name, conn)
    if no:
        conn.close(); log(event="deny", session=sid, tool="tool:" + name, args={"sha256": found}, why=no)
        return {"done": False, "why": no}
    try:
        conn.sendall(order)  # not under the lock: a runner that does not listen must not hold up a stop, which hangs up here
        out = json.loads(conn.makefile().readline())
    except (OSError, ValueError):
        out = {"ended": True}
    with lock:
        cut, no = running.pop(n, None) is None, over(sid, mine, born)
        conn.close()
        log(event="tool_end", n=n, ended_early=cut or "ended" in out)
    if cut or "ended" in out:
        return {"done": False, "why": "stopped while it ran"}
    return {"done": False, "why": no} if no else {"done": True, **out}  # what it found out is not handed to a dead key


def open_session(sid, tools=None, parent=None, parent_key=None, born=None):
    key = os.urandom(16).hex()
    with lock:
        no = parent_key is not None and over(sid, parent_key, born)
        if no:
            log(event="deny", session=sid, tool="sub", args={"parent": parent}, why=no)
            return None
        keys[sha(key)] = {"session": sid, "tools": tools}
        session(sid)
        log(event="open", session=sid, key_sha256=sha(key), tools=tools, parent=parent)
    return key


def admin(line):  # the human's side: another socket, which the agent's account cannot open
    word, _, rest = line.strip().partition(" ")
    if word == "open":
        return {"ok": True, "keys": {sid: open_session(sid) for sid in (SCEN if rest == "all" else [rest])}}
    ended = []
    if word in ("stop", "go", "close") and rest not in SCEN and rest != "all":
        return {"ok": False, "why": "no such task, nothing was changed"}
    with lock:
        if word in ("stop", "go"):
            if rest == "all":
                halted[0] = word == "stop"
                if word == "go":
                    stopped.clear()
            else:
                (stopped.add if word == "stop" else stopped.discard)(rest)
            approvals.clear()  # a yes from before does not come back with "go"
            if word == "stop":
                stops[rest] = stops.get(rest, 0) + 1
            for n, (sid, name, conn) in list(running.items()):
                if stop_reason(sid):
                    conn.shutdown(socket.SHUT_WR)  # the runner kills the box when we hang up, and says so
                    ended.append(name)
        elif word == "close":
            for k in [k for k, v in keys.items() if rest in (v["session"], "all")]:
                del keys[k]
            for t in [t for t, a in approvals.items() if rest in (json.loads(a[0])[0], "all")]:
                del approvals[t]
            for sid in [sid for sid in sessions if rest in (sid, "all")]:
                sessions[sid]["docs"].clear()  # the next session reads for itself; what was sent, spent, asked and refused stays
        elif word == "policy":
            p = {**policy(), **json.loads(rest)}; p["version"] += 1
            json.dump(p, open(POLICY + ".new", "w")); os.replace(POLICY + ".new", POLICY)
        else:
            return {"ok": False}
        log(event="admin", line=line.strip())
        out = {"ok": True, "cannot_be_recalled": [json.loads(a) for a in list(flying.values())], "tools_ended": ended}
        if word == "close":
            out["tools_still_running"] = [name for sid, name, _ in running.values() if rest in (sid, "all")]
        waiting = [q for q in list(asking.values()) if word == "policy" or rest in (q[0], "all")]
        if waiting:
            out["questions_open"] = waiting  # the user may still see these; after a close, a stop or a new policy a yes to them no longer counts
    return out


def resume():
    """After a restart: what was sent stays sent, what was stopped stays stopped."""
    bad = verify(f"{STATE}/log.jsonl").startswith("broken")  # somebody else wrote here: the user has to look first
    unfinished = {}
    for line in open(f"{STATE}/log.jsonl", encoding="utf-8"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        chain[0], ev = e["hash"], e["event"]
        if ev == "do":
            unfinished[e["n"]] = e
            session(e["session"])["used"].add(canon([e["tool"], e["args"]]))
            if e["spends"] is not None:
                session(e["session"])["spent"].add(e["spends"])
        elif ev in ("done", "unknown", "failed"):
            did = unfinished.pop(e["n"], None)
            if did and ev == "done" and did["tool"] == "install_tool":
                pins[did["args"]["name"]] = did["args"]["sha256"]
        elif ev == "open" and e["parent"] and not any(k.startswith(e["parent"]) and v["session"] == e["session"] for k, v in keys.items()):
            pass  # a log of v4 can hold a child that was opened after its parent was closed; it does not come back to life
        elif ev == "open":
            keys[e["key_sha256"]] = {"session": e["session"], "tools": e["tools"]}
            session(e["session"])["opened"] = min(session(e["session"])["opened"], e["t"])
        elif ev == "admin":
            word, _, rest = e["line"].partition(" ")
            if word in ("stop", "go") and rest == "all":
                halted[0] = word == "stop"
                if word == "go":
                    stopped.clear()
            elif word in ("stop", "go"):
                (stopped.add if word == "stop" else stopped.discard)(rest)
            elif word == "close":
                for k in [k for k, v in keys.items() if rest in (v["session"], "all")]:
                    del keys[k]
        elif ev == "ask":
            session(e["session"])["asked"] += 1
            if not e["answer"]:
                session(e["session"])["no"].add(canon([e["session"], e["tool"], e["args"]]))
    halted[0] = halted[0] or bad
    for n, e in unfinished.items():
        log(event="unknown", n=n, session=e["session"], tool=e["tool"], why="the broker was restarted before an answer came")


def server(path, answer, most):
    places = threading.BoundedSemaphore(most)  # so that idle connections cannot use up what the admin socket needs

    class H(socketserver.StreamRequestHandler):
        timeout = 60

        def handle(self):
            for line in self.rfile:
                try:
                    if len(line) > 65536:
                        raise ValueError("too long")
                    out = answer(line)
                except Exception as e:
                    out = {"done": False, "why": "error " + type(e).__name__}
                try:
                    self.wfile.write((canon(out) + "\n").encode())
                except OSError:
                    return

    class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads, request_queue_size = True, 64

        def process_request(self, request, address):
            if places.acquire(blocking=False):
                super().process_request(request, address)
            else:
                self.shutdown_request(request)

        def process_request_thread(self, request, address):
            try:
                super().process_request_thread(request, address)
            finally:
                places.release()
    if os.path.exists(path):
        os.unlink(path)
    return S(path, H)


if __name__ == "__main__":
    resume()
    a = server(ADMIN, lambda line: admin(line.decode()), 16)
    threading.Thread(target=a.serve_forever, daemon=True).start()
    server(SOCK, lambda line: handle(json.loads(line)), 128).serve_forever()
