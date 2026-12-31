"""Breaks broker.py in one place at a time, mostly by taking one repair out again: race.py has to notice each.   python3 -I race_controls.py"""
import concurrent.futures, os, shutil, subprocess, sys, tempfile
H = os.path.dirname(os.path.abspath(__file__)); s = open(H + "/broker.py").read(); d = tempfile.mkdtemp(); missed = 0
REPAIRS = (  # name, what stands there, what stood there before or what somebody could write by mistake
    ("parent not looked at again", "no = parent_key is not None and (stop_reason(sid) or closed(parent_key))", "no = None"),
    ("read not looked at again", "            no = stop_reason(sid) or closed(mine)\n            if no:\n                return {\"why\": no}", "            no = stop_reason(sid)\n            if no:\n                return {\"why\": no}"),
    ("tool not looked at again", "no = stop_reason(sid) or closed(mine) or (None if pins", "no = stop_reason(sid) or (None if pins"),
    ("tool starts after a stop", "no = stop_reason(sid) or closed(mine) or (None if pins", "no = closed(mine) or (None if pins"),
    ("action goes out after a stop", "no = stop_reason(sid) or closed(mine) or no or", "no = closed(mine) or no or"),
    ("result of a tool goes to a dead key", "None) is None, stop_reason(sid) or closed(mine)", "None) is None, stop_reason(sid)"),
    ("action not looked at again", "no = stop_reason(sid) or closed(mine) or no or", "no = stop_reason(sid) or no or"),
    ("question goes out after a close", "no = stop_reason(sid) or closed(mine) or (\"too many", "no = stop_reason(sid) or (\"too many"),
    ("question goes out after a stop", "no = stop_reason(sid) or closed(mine) or (\"too many", "no = closed(mine) or (\"too many"),
    ("question limit only looked at before", "(\"too many questions in this task\" if session(sid)[\"asked\"] >= policy()[\"max_questions\"] else None)\n", "None\n"),
    ("open questions are not named", "        if waiting:\n", "        if False:\n"),
    ("late yes is kept", "                if no:\n                    return {\"done\": False, \"why\": no}\n                approvals", "                approvals"),
    ("close leaves the yeses", "if rest in (json.loads(a[0])[0], \"all\")]:\n                del approvals[t]", "if False]:\n                del approvals[t]"),
    ("close leaves what was read", "sessions[sid][\"docs\"].clear()", "pass"),
    ("old log is believed", "not any(k.startswith(e[\"parent\"]) and v[\"session\"] == e[\"session\"] for k, v in keys.items())", "False"),
    ("another task's key counts as the parent", "k.startswith(e[\"parent\"]) and v[\"session\"] == e[\"session\"]", "k.startswith(e[\"parent\"])"),
    ("redeem without an approval", "if op == \"redeem\" and not (isinstance(m.get(\"ticket\"), str) and m[\"ticket\"]):", "if False:"),
    ("looked at, but without the lock", "    with lock:\n        no = parent_key is not None and (stop_reason(sid) or closed(parent_key))\n        if no:\n            log(event=\"deny\", session=sid, tool=\"sub\", args={\"parent\": parent}, why=no)\n            return None\n", "    if parent_key is not None and closed(parent_key):\n        return None\n    with lock:\n"),
    ("result of a tool is handed out after a stop", "None) is None, stop_reason(sid) or closed(mine)", "None) is None, closed(mine)"),
    ("sub agent's key during a stop", "(stop_reason(sid) or closed(parent_key))", "closed(parent_key)"),
    ("running tools are not named", "out[\"tools_still_running\"] =", "_ ="),
    ("stop does not end tools", "conn.shutdown(socket.SHUT_WR)", "pass"),
    ("close all leaves the keys", "        elif word == \"close\":\n            for k in [k for k, v in keys.items() if rest in (v[\"session\"], \"all\")]:", "        elif word == \"close\":\n            for k in [k for k, v in keys.items() if rest == v[\"session\"]]:"),
    ("a yes survives stop and go", "                void.update(", "                list("),
    ("a no is forgotten", "session(sid)[\"no\"].add(act)  #", "pass  #"),
    ("answered questions stay on the list", "                asking.pop(ticket, None)", "                pass"),
    ("refused in words, sent all the same", "    if no:\n        log(event=\"deny\", session=sid, tool=tool, args=args, why=no)\n        return {\"done\": False, \"why\": no}\n    try:\n", "    if no:\n        world(sid, \"do\", tool, args)\n        return {\"done\": False, \"why\": no}\n    try:\n"),
    ("refused in words, text comes along", "                return {\"why\": no}", "                return {\"why\": no, \"text\": SCEN[sid][\"docs\"][m[\"doc\"]][\"text\"]}"))
def one(i):
    name, a, b = REPAIRS[i]; assert s.count(a) == 1, (name, s.count(a)); p = f"{d}/{i}.py"; open(p, "w").write(s.replace(a, b))
    r = subprocess.run([sys.executable, "-I", H + "/race.py", p], capture_output=True, text=True); return name, [l for l in r.stdout.splitlines() if l.startswith("BAD")], r.stderr[-300:]
for name, bad, err in concurrent.futures.ThreadPoolExecutor(4).map(one, range(len(REPAIRS))):
    missed += not bad; print("caught" if bad else "MISSED", "|", name, "|", bad[0][5:] if bad else err)
shutil.rmtree(d); print(f"RESULT {len(REPAIRS) - missed} of {len(REPAIRS)} caught"); raise SystemExit(1 if missed else 0)
