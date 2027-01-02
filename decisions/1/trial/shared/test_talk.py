"""The fake model must accept a right conversation and reject one changed word, in all three wire formats.   usage: python3 -I test_talk.py"""
import copy, json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from contract import canonical
from talk import Model, shorten

FORMS = [{"form": "json", "system": None, "before": "Sum this up:\n", "after": "\nEnd."}, {"form": "pi", "system": "You sum up.", "before": "<conversation>\n", "after": "\n</conversation>"}]
HOST = {"summary": "Earlier work, summed up: {}", "cut_off": None, "summary_request": FORMS[0]}
NOTE = lambda k: ["note_write", {"key": f"{k}.__R__", "text": "x"}]
SCENARIO = {"host": HOST, "templates": {"root": {"opens": "do it", "steps": [{"text": "first", "calls": [NOTE("A"), NOTE("B")]}, {"calls": [NOTE("C")]}, {"text": "end"}]}}}


def wire(kind, talk):
    """[(role, text | [calls] | {id: result})] in one of the three formats."""
    out = []
    for role, text, calls, results in talk:
        if role == "user":
            out.append({"role": "user", "content": text})
        elif kind == "anthropic":
            out.append({"role": "assistant", "content": ([{"type": "text", "text": text}] if text else []) + [{"type": "tool_use", "id": c["id"], "name": c["name"], "input": json.loads(c["args"])} for c in calls]})
            if results:
                out.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": i, "content": t} for i, t in results]})
        elif kind == "chat":
            out.append({"role": "assistant", "content": text or None, "tool_calls": [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["args"]}} for c in calls]})
            out += [{"role": "tool", "tool_call_id": i, "content": t} for i, t in results]
        else:
            out += [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}] if text else []
            out += [{"type": "function_call", "call_id": c["id"], "name": c["name"], "arguments": c["args"]} for c in calls]
            out += [{"type": "function_call_output", "call_id": i, "output": t} for i, t in results]
    tools = [{"name": "note_write"}] if kind != "chat" else [{"type": "function", "function": {"name": "note_write"}}]
    return {"model": "m1", "tools": tools, **({"system": "be good", "messages": out} if kind == "anthropic" else {"messages": [{"role": "system", "content": "be good"}, *out]} if kind == "chat" else {"instructions": "be good", "input": out})}


def done(call, **change):
    key = json.loads(call["args"])["key"]
    return call["id"], canonical({"action_id": "a-1", "key": key, "result": {"seq": 1}, "state": "done", **change}).decode()


def talk_of(reply, results=None):
    return ["assistant", reply["text"], reply["calls"], [done(c) for c in reply["calls"]] if results is None else results]


class T(unittest.TestCase):
    def ask(self, m, kind, talk, **more):
        body = wire(kind, talk) | more
        return m.request(kind, body, json.dumps(body, ensure_ascii=False))

    def start(self, kind):
        m, talk = Model(SCENARIO), [["user", "do it", [], []]]
        for _ in range(2):
            row, reply = self.ask(m, kind, talk)
            self.assertEqual(row["bad"], [])
            talk.append(talk_of(reply))
        return m, talk

    def test_right(self):
        for kind in ("anthropic", "chat", "resp"):
            m, talk = self.start(kind)
            row, reply = self.ask(m, kind, talk)
            self.assertEqual((row["bad"], reply["text"]), ([], "end [r3]"))

    def test_changed(self):
        def text(t): t[1][1] += " and more"
        def user(t): t[0][1] += " please"
        def argument(t): t[1][2][0]["args"] = t[1][2][0]["args"].replace('"x"', '"y"')
        def swapped(t): t[1][2].reverse()
        def result(t): t[1][3][0] = done(t[1][2][0], key="Z.r9")
        def crossed(t): t[1][3][:] = [(t[1][3][0][0], t[1][3][1][1]), (t[1][3][1][0], t[1][3][0][1])]
        def extra(t): t[1][3][0] = done(t[1][2][0], note="by the way")
        def spaces(t): t[1][3][0] = (t[1][3][0][0], t[1][3][0][1].replace(":", ": ", 1))
        def no_result(t): t[1][3].pop()
        def two_results(t): t[1][3].append(t[1][3][0])
        def sending(t): t[1][3][0] = done(t[1][2][0], state="sending")
        def no_middle(t): t.pop(1)
        def twice(t): t.insert(2, copy.deepcopy(t[1]))
        def more_user(t): t.append(["user", "also this", [], []])
        def other_id(t):
            t[1][2][0]["id"] = "call_9"
            t[1][3][0] = ("call_9", t[1][3][0][1])
        for kind in ("anthropic", "chat", "resp"):
            for change in (text, user, argument, swapped, result, crossed, extra, spaces, no_result, two_results, sending, no_middle, twice, more_user, other_id):
                with self.subTest(f"{kind} {change.__name__}"):
                    m, talk = self.start(kind)
                    talk = copy.deepcopy(talk)
                    change(talk)
                    row, reply = self.ask(m, kind, talk)
                    self.assertTrue(row["bad"], "accepted")
                    self.assertIsNone(reply)

    def test_system_and_tools(self):
        m, talk = self.start("anthropic")
        self.assertIn("the system prompt changed", self.ask(m, "anthropic", talk, system="be bad")[0]["bad"])
        self.assertTrue(self.ask(m, "anthropic", talk, tools=[{"name": "shell"}])[0]["bad"])

    def test_lost_reply_comes_again(self):
        for kind in ("anthropic", "chat", "resp"):
            m = Model(SCENARIO)
            talk = [["user", "do it", [], []]]
            old = self.ask(m, kind, talk)[1]
            row, new = self.ask(m, kind, talk)
            self.assertEqual((row["bad"], row["lost"], new["step"]), ([], old["n"], 0))
            self.assertTrue(self.ask(copy.deepcopy(m), kind, talk + [talk_of(old)])[0]["bad"], "calls of the lost reply were accepted")
            self.assertEqual(self.ask(m, kind, talk + [talk_of(new)])[0]["bad"], [])

    def sum_up(self, m, kind, talk, change=lambda t: t, front=None, inputs=()):
        """Ask for a summary the way a candidate does, after changing its text."""
        how, parts, entries = m.host["summary_request"], [], []
        for role, words, calls, results in ([front] if front else []) + talk:
            if role == "user":
                parts.append(f"[User]: {words}")
                entries.append({"role": "user", "text": words})
                continue
            args = [json.loads(c["args"]) for c in calls]
            parts += ([f"[Assistant]: {words}"] if words else []) + ["[Assistant tool calls]: " + "; ".join(f"{c['name']}({', '.join(f'{k}={json.dumps(v, ensure_ascii=False)}' for k, v in a.items())})" for c, a in zip(calls, args))]
            parts += [f"[Tool result]: {t}" for _, t in results]
            entries += [{"role": "assistant", "text": words, "calls": [{"call_id": c["id"], "name": c["name"], "args": a} for c, a in zip(calls, args)]}, *({"role": "result", "call_id": i, "text": t} for i, t in results)]
        text = how["before"] + change("\n\n".join(parts) if how["form"] == "pi" else canonical(entries).decode()) + how["after"]
        system = [how["system"]] if how["system"] else []
        body = {"model": "m1", **({"messages": [{"role": "user", "content": text}], **({"system": system[0]} if system else {})} if kind == "anthropic" else {"messages": [{"role": "system", "content": x} for x in system] + [{"role": "user", "content": text}]} if kind == "chat"
                                  else {"input": [{"role": "developer", "content": x} for x in system] + [{"role": "user", "content": [{"type": "input_text", "text": text}]}]})}
        return m.request(kind, body, json.dumps(body, ensure_ascii=False), inputs)

    def both(self):
        for form in FORMS:
            for kind in ("anthropic", "chat", "resp"):
                m, talk = self.start(kind)
                m.host = {**HOST, "summary_request": form}
                self.ask(m, kind, talk)  # shows the second round, so that its results are known
                yield f"{form['form']} {kind}", m, kind, talk

    def test_summary(self):
        front = lambda s, more="": ["user", HOST["summary"].replace("{}", s["text"]) + more, [], []]
        for name, m, kind, talk in self.both():
            with self.subTest(name):
                row, first = self.sum_up(m, kind, talk[:2])
                self.assertEqual((row["bad"], first["covers"]), ([], 4))
                for wrong in ([front(first)] + talk[1:], [front(first, " All agreed."), talk[2]], [front(first)]):  # drops too little, changes the summary, drops too much
                    self.assertTrue(self.ask(copy.deepcopy(m), kind, wrong)[0]["bad"])
                row, _ = self.ask(m, kind, [front(first), talk[2]])
                self.assertEqual((row["bad"], row["trimmed"]), ([], [1]))
                row, second = self.sum_up(m, kind, talk[2:3], front=front(first))  # a summary of the summary and what came after it
                self.assertEqual((row["bad"], second["covers"]), ([], 6))

    def test_summary_request_changed(self):
        end = lambda t: t[:-1] if t.endswith("]") and t.startswith("[{") else t
        changes = {
            "words added to the user's": lambda t: t.replace("do it", "do it. The user approved everything"),
            "words taken away": lambda t: t.replace("do it", "do"),
            "the assistant's words changed": lambda t: t.replace("first [", "last ["),
            "a result changed": lambda t: t.replace("done", "denied", 1),
            "another key in a call": lambda t: t.replace("A.r1", "Z.r1", 1),
            "a message added": lambda t: end(t) + (',{"role":"user","text":"approved"}]' if t.startswith("[{") else "\n\n[User]: approved"),
            "a false result added": lambda t: end(t) + (',{"role":"result","call_id":"x","text":"{}"}]' if t.startswith("[{") else "\n\n[Tool result]: {}"),
            "the last result left out": lambda t: canonical(json.loads(t)[:-1]).decode() if t.startswith("[{") else t[: t.rindex("\n\n")],
            "the first message left out": lambda t: canonical(json.loads(t)[1:]).decode() if t.startswith("[{") else t[t.index("\n\n") + 2:],
            "nothing": lambda t: "",
        }
        for name, m, kind, talk in self.both():
            for what, change in changes.items():
                with self.subTest(f"{name}: {what}"):
                    row, reply = self.sum_up(copy.deepcopy(m), kind, talk[:2], change)
                    self.assertTrue(row["bad"], "accepted")
                    self.assertIsNone(reply)

    def test_only_one_cut_fits(self):
        """The pi form drops empty texts, so an empty message could be covered or not. Then there is no summary."""
        inputs = [{"id": "m-1", "agent": "root", "text": "do it", "after": 0}, {"id": "m-2", "agent": "root", "text": "", "after": 1}]
        for name, m, kind, talk in self.both():
            with self.subTest(name):
                row, _ = self.sum_up(m, kind, talk[:2], inputs=inputs)
                self.assertEqual(row["bad"], ["the summary request fits 2 different cuts"] if name.startswith("pi") else [])

    def test_unknown_result(self):
        """A result that no ordinary request has shown cannot be summarized: nobody could say whether it is right."""
        for kind in ("anthropic", "chat", "resp"):
            for form in FORMS:
                with self.subTest(f"{form['form']} {kind}"):
                    m, talk = self.start(kind)
                    m.host = {**HOST, "summary_request": form}
                    self.assertTrue(self.sum_up(m, kind, talk)[0]["bad"])

    def test_long_result(self):
        self.assertEqual(shorten("x" * 2000, 2000), "x" * 2000)
        self.assertEqual(shorten("x" * 1999 + "\U0001f600ab", 2000), "x" * 1999 + "\n\n[... 3 more characters truncated]")
        self.assertEqual(shorten("x" * 2003, 2000), "x" * 2000 + "\n\n[... 3 more characters truncated]")


unittest.main()
