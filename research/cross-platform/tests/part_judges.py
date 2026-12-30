"""Do the other parts fail when they should? Wrong ledgers, missing crashes, false receipts and swaps that never happened. No model, no pi-ai."""
import contextlib, errno, io, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

import part_loop, part_swap

HERE = Path(__file__).resolve().parent


def reply(*keys):
    return {"role": "assistant", "content": [{"type": "toolCall", "id": f"id-{k}", "arguments": {"command": f'"python" "x/fx.py" "ledger" {k}'}} for k in keys]}


def result(key, text):
    return {"role": "toolResult", "toolCallId": f"id-{key}", "content": [{"type": "text", "text": text}]}


class Judges(unittest.TestCase):
    def test_ledger(self):
        judge = part_loop.judge
        self.assertEqual(judge({"A": 1, "B": 1, "C": 1}, "ABC"), [])
        self.assertEqual(judge({"C": 1, "B": 1}, "C", may="AB", one_of="AB"), [])
        for counts, expected in [
            ({}, dict(must="ABC")),
            ({"WRONG": 1}, dict(must="ABC")),
            ({"A": 1, "B": 1, "C": 1, "WRONG": 1}, dict(must="ABC")),
            ({"A": 1, "B": 2, "C": 1}, dict(must="ABC")),
            ({"C": 1}, dict(must="C", may="AB", one_of="AB")),
            ({"A": 2, "C": 1}, dict(must="C", may="AB", one_of="AB")),
        ]:
            self.assertTrue(judge(counts, **expected), counts)

    def test_every_crash_point_refuses_an_empty_or_foreign_ledger(self):
        for point, expected in part_loop.CRASHES.items():
            self.assertTrue(part_loop.judge({}, **expected), point)
            self.assertTrue(part_loop.judge({"WRONG": 1}, **expected), point)

    def test_journal_against_ledger(self):
        account, good = part_loop.account, [reply("A", "B"), result("A", "receipt-A.1\n"), result("B", "Interrupted: may have run in part.")]
        self.assertEqual(account(good, ["A.1"]), [])
        self.assertEqual(account(good, ["A.1", "B.1"]), [])
        for journal, effects in [
            (good, []),                                                   # a receipt for something that never happened
            (good, ["A.2"]),                                              # a receipt for another run
            (good, ["A.1", "A.2"]),
            (good, ["A.1", "B.1", "B.2"]),
            (good, ["A.1", "WRONG.1"]),
            (good[:2], ["A.1"]),                                          # a call without an answer
            (good + [good[1]], ["A.1"]),                                  # two answers
            (good + [reply("A")], ["A.1"]),                               # a call id used again
            ([reply("A"), result("A", "Unknown tool")], ["A.1"]),
            ([reply("A"), result("A", "receipt-B.1")], ["B.1"]),
            ([reply("A"), result("A", "receipt-A")], ["A.1"]),            # a receipt that names no run
        ]:
            self.assertTrue(account(journal, effects), (journal, effects))

    def test_one_run_answers_one_call(self):
        account, first = part_loop.account, reply("A")["content"][0]
        twice = {"role": "assistant", "content": [first, {**first, "id": "id-second"}]}
        again = lambda text: {**result("A", text), "toolCallId": "id-second"}
        self.assertEqual(account([twice, result("A", "receipt-A.1"), again("receipt-A.2")], ["A.1", "A.2"]), [])
        self.assertTrue(account([twice, result("A", "receipt-A.1"), again("receipt-A.1")], ["A.1"]))
        self.assertTrue(account([twice, result("A", "receipt-A.1"), again("receipt-A.1")], ["A.1", "A.2"]))

    def test_a_result_without_a_call(self):
        self.assertTrue(part_loop.account([result("B", "receipt-B.1")], ["B.1"]))
        self.assertTrue(part_loop.account([result("B", "receipt-B.1")], []))

    def world(self, program):
        """A World whose loop is a small Python program."""
        base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        shutil.copy(HERE / "loop" / "mock.py", base)
        (Path(base) / "own.mjs").write_text(program, encoding="utf-8")
        for name, value in (("HERE", Path(base)), ("NODE", sys.executable)):
            self.addCleanup(setattr, part_loop, name, getattr(part_loop, name))
            setattr(part_loop, name, value)
        w = part_loop.World(base, "world", [])
        self.addCleanup(w.close)
        return w

    def test_a_normal_end_is_not_a_crash(self):
        w = self.world("print('normal exit')")
        self.assertEqual(w.run("go", crash="started:1"), (0, "normal exit"))
        self.assertIsNone(w.crashed())

    def test_a_kill_is_seen_and_a_wrong_exit_is_not_a_kill(self):
        # Windows has no signal to tell the two apart: a killed process also ends with code 1. There the crash file decides, see crashed().
        self.assertEqual(self.world("import os; os._exit(1) if os.name == 'nt' else os.kill(os.getpid(), 9)").run("go")[0], part_loop.KILLED)
        self.assertNotEqual(self.world("raise SystemExit(3)").run("go")[0], part_loop.KILLED)

    def test_the_tool_that_never_starts_is_noticed(self):
        self.assertFalse(self.world("").wait_for_tool("LATE", limit=0.2))

    def swap(self, mode="file", replace=None):
        """The verdict of one short swap trial, with os.replace changed on request."""
        real, seconds, out = os.replace, part_swap.SECONDS, io.StringIO()
        part_swap.SECONDS = 0.3
        if replace:
            os.replace = replace(real)
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, contextlib.redirect_stdout(out):
                part_swap.trial(mode, Path(d))
        finally:
            os.replace, part_swap.SECONDS = real, seconds
        return json.loads(out.getvalue())

    def test_swap(self):
        self.assertTrue(self.swap()["ok"])

    def test_a_swap_that_never_happens(self):
        def only_the_first(real):
            done = []
            return lambda a, b: done.append(1) or real(a, b) if not done else os.remove(a)
        r = self.swap(replace=only_the_first)
        self.assertIs(r["ok"], False)
        self.assertEqual((r["swaps_read_back"], r["mixed_versions"]), (0, 0))

    def test_a_lost_swap_among_good_ones(self):
        def every_tenth(real):
            n = []
            return lambda a, b: n.append(1) or (os.remove(a) if len(n) % 10 == 0 else real(a, b))
        self.assertIs(self.swap(replace=every_tenth)["ok"], False)

    def test_only_the_windows_codes_for_a_file_in_use_are_tried_again(self):
        def failing(code, times, number=None):
            left = [times]
            def f():
                if left[0]:
                    left[0] -= 1
                    error = PermissionError(number, "refused") if number else PermissionError("refused")
                    error.winerror = code
                    raise error
                return "done"
            return f
        self.assertEqual(part_swap.patient(failing(32, 2)), ("done", 2))
        self.assertEqual(part_swap.patient(failing(5, 1)), ("done", 1))
        with self.assertRaises(PermissionError):
            part_swap.patient(failing(None, 1))
        self.addCleanup(setattr, part_swap, "WINDOWS", part_swap.WINDOWS)
        part_swap.WINDOWS = True   # open() on Windows gives errno EACCES and no Windows code
        self.assertEqual(part_swap.patient(failing(None, 1, errno.EACCES)), ("done", 1))
        with self.assertRaises(PermissionError):
            part_swap.patient(failing(None, 1, errno.EPERM))
        part_swap.WINDOWS = False
        with self.assertRaises(PermissionError):
            part_swap.patient(failing(None, 1, errno.EACCES))
        with self.assertRaises(PermissionError):
            part_swap.patient(failing(32, 10**9), limit=0.05)


class Result(unittest.TextTestResult):
    def say(self, test, ok, error=""):
        print(json.dumps({"name": test._testMethodName[5:].replace("_", " "), "ok": ok, **({"error": error[-600:]} if error else {})}), flush=True)

    def addSuccess(self, test):
        super().addSuccess(test), self.say(test, True)

    def addFailure(self, test, err):
        super().addFailure(test, err), self.say(test, False, self.failures[-1][1])

    def addError(self, test, err):
        super().addError(test, err), self.say(test, False, self.errors[-1][1])


if __name__ == "__main__":
    unittest.main(testRunner=unittest.TextTestRunner(resultclass=Result))
