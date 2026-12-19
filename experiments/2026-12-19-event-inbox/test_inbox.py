from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from inbox import Inbox, PageToken

BATCH = json.loads(Path(__file__).with_name("frozen.json").read_text())
SCOPE = BATCH["scope"]
RECORDS = BATCH["records"]


class TestInbox(unittest.TestCase):
    def setUp(self):
        self.dir = TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "events.db"
        self.box = Inbox(self.path)
        self.addCleanup(lambda: self.box.close())

    def put(self, n=0, *, scope=SCOPE, expected=None, cursor="base",
            event_id="a", evidence=None):
        return self.box.observe(scope=scope, expected=expected, cursor=cursor,
                                event_id=event_id,
                                evidence=RECORDS[n] if evidence is None else evidence)

    def test_replay_never_advances_opaque_cursor(self):
        self.assertEqual(self.put(), "stored")
        self.assertEqual(self.put(expected="base", cursor="next"), "replayed")
        self.assertEqual(self.box.state(SCOPE), ("base", None))
        self.assertEqual(len(self.box.page(scope=SCOPE, grants={SCOPE})[0]), 1)

    def test_equal_text_distinct_occurrences(self):
        self.put()
        self.assertEqual(self.put(expected="base", cursor="next", event_id="b"),
                         "stored")
        rows, _ = self.box.page(scope=SCOPE, grants={SCOPE})
        self.assertEqual([r["event_id"] for r in rows], ["a", "b"])

    def test_same_id_changed_payload_not_silently_overwritten(self):
        self.put()
        self.assertEqual(self.put(1, expected="base", cursor="next"),
                         "identity_conflict")
        self.assertEqual(self.box.state(SCOPE), ("base", None))
        self.assertEqual(self.box.page(scope=SCOPE, grants={SCOPE})[0][0]["evidence"],
                         RECORDS[0])

    def test_scope_separates_same_id(self):
        self.put()
        self.put(1, scope="other")
        self.assertEqual(self.box.page(scope="other", grants={"other"})[0][0]["evidence"],
                         RECORDS[1])

    def test_stale_writer_cannot_move_cursor(self):
        self.put()
        self.assertEqual(self.put(1, cursor="rewind", event_id="b"), "stale")
        self.assertEqual(self.box.state(SCOPE), ("base", None))
        self.assertEqual(len(self.box.page(scope=SCOPE, grants={SCOPE})[0]), 1)

    def test_gap_persists_and_blocks_unreconciled_advance(self):
        self.put()
        self.assertTrue(self.box.gap(scope=SCOPE, expected="base",
                                     reason="retention window expired"))
        self.box.close()
        self.box = Inbox(self.path)
        self.assertEqual(self.put(1, expected="base", cursor="next", event_id="b"),
                         "gap_open")
        self.assertEqual(self.box.state(SCOPE), ("base", "retention window expired"))

    def test_snapshot_reopens_with_new_mock_wire_format(self):
        self.put()
        self.put(1, expected="base", cursor="two", event_id="b")
        first, token = self.box.page(scope=SCOPE, grants={SCOPE}, limit=1)
        wire_a = json.dumps({"checkpoint": asdict(token)})
        self.put(2, expected="two", cursor="three", event_id="c")
        self.box.close()
        self.box = Inbox(self.path)
        envelope = json.loads(wire_a)["checkpoint"]
        # Mock wire B is positional, unlike A's named fields.
        wire_b = [envelope["scope"], envelope["highwater"], envelope["after"]]
        rest, more = self.box.page(scope=SCOPE, grants={SCOPE},
                                   token=PageToken(*wire_b))
        self.assertEqual([r["evidence"] for r in first + rest], RECORDS[:2])
        self.assertIsNone(more)
        self.assertEqual(len(self.box.page(scope=SCOPE, grants={SCOPE})[0]), 3)

    def test_checkpoint_and_payload_cannot_restore_grants(self):
        self.put(evidence={**RECORDS[0], "permission": "write", "grant": SCOPE})
        self.put(1, expected="base", cursor="two", event_id="b")
        _, token = self.box.page(scope=SCOPE, grants={SCOPE}, limit=1)
        with self.assertRaises(PermissionError):
            self.box.page(scope=SCOPE, grants=set(), token=token)
        with self.assertRaises(ValueError):
            self.box.page(scope="other", grants={"other"}, token=token)

    def crash(self, stage):
        program = """
import json,os,sys
from inbox import Inbox
box=Inbox(sys.argv[1])
before=(lambda: os._exit(77)) if sys.argv[2]=='before' else (lambda: None)
box.observe(scope=sys.argv[3], expected=None, cursor='base', event_id='a',
            evidence=json.loads(sys.argv[4]), before_commit=before)
os._exit(78)
"""
        code = subprocess.run([sys.executable, "-c", program, str(self.path),
                               stage, SCOPE, json.dumps(RECORDS[0])]).returncode
        self.assertEqual(code, 77 if stage == "before" else 78)

    def test_crash_before_commit_rolls_back_both(self):
        self.crash("before")
        self.assertEqual(self.box.state(SCOPE), (None, None))
        self.assertEqual(self.box.page(scope=SCOPE, grants={SCOPE})[0], [])
        self.assertEqual(self.put(), "stored")

    def test_crash_after_commit_before_ack_does_not_duplicate(self):
        self.crash("after")
        self.assertEqual(self.box.state(SCOPE), ("base", None))
        self.assertEqual(self.put(expected="base"), "replayed")
        self.assertEqual(len(self.box.page(scope=SCOPE, grants={SCOPE})[0]), 1)


if __name__ == "__main__":
    unittest.main()
