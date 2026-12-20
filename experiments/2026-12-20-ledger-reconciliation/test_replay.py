import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from dataclasses import replace

from replay import ContractError, Grab, Inbox, ReadGrant, View


FIXTURE = json.loads(Path(__file__).with_name("fixture.json").read_text())
S = FIXTURE["stream"]
PIN = "synthetic-revision-3"
ALLOW = ReadGrant(frozenset({S}))
DENY = ReadGrant(frozenset())


def grab(row, pin=PIN):
    raw = json.dumps(row, sort_keys=True).encode()
    return Grab(pin, raw, hashlib.sha256(raw).hexdigest())


def fresh():
    return {b["slot"]: grab(b) for b in FIXTURE["slots"]}


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.t = TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.path = Path(self.t.name, "inbox.sqlite")
        self.box = Inbox(self.path)
        self.addCleanup(lambda: self.box.close())

    def run_to(self, target, rows=None):
        return self.box.reconcile(S, ALLOW, PIN, target, fresh() if rows is None else rows)

    def test_recovers_previous_date_and_latest_batch(self):
        self.assertEqual(self.run_to(3)["added"], 2)
        rows = self.box.inventory(self.box.view(S, ALLOW), ALLOW)
        self.assertEqual([(r["article_date"], r["published_slot"]) for r in rows],
                         [("2026-12-19", 1), ("2026-12-20", 3)])
        self.assertEqual([r["source_pin"] for r in rows], [PIN, PIN])
        self.assertEqual([r["source"] for r in rows],
                         ["https://a.example/advisory/1", "https://c.example/advisory/3"])

    def test_latest_only_is_not_empty_history(self):
        self.assertEqual(self.run_to(3, {3: fresh()[3]}),
                         {"status": "gap", "through": 0, "missing": [1,2], "added": 0})
        self.assertEqual(self.box.inventory(self.box.view(S, ALLOW), ALLOW), [])

    def test_gap_survives_reopen_then_clears_with_empty_slot(self):
        self.run_to(1, {1: fresh()[1]})
        self.assertEqual(self.run_to(3, {3: fresh()[3]})["missing"], [2])
        self.box.close()
        self.box = Inbox(self.path)
        self.assertEqual(self.box.gap_slots(S, ALLOW), [2])
        self.assertEqual(self.box.view(S, ALLOW).through, 1)
        self.assertEqual(self.run_to(3)["added"], 1)
        self.assertEqual(self.box.gap_slots(S, ALLOW), [])

    def test_explicit_empty_slot_alone_advances(self):
        self.run_to(1, {1: fresh()[1]})
        result = self.run_to(2, {2: fresh()[2]})
        self.assertEqual((result["through"],result["added"]), (2,0))

    def test_no_latest_slot_when_schedule_expected_it(self):
        self.assertEqual(self.run_to(3, {1:fresh()[1],2:fresh()[2]})["missing"], [3])

    def test_replay_no_duplicate_or_rewind(self):
        self.run_to(3)
        self.assertEqual(self.run_to(3)["added"], 0)
        with self.assertRaises(ContractError):
            self.run_to(1, {1: fresh()[1]})

    def test_wrong_pin_rolls_back_prior_rows_and_watermark(self):
        a = fresh()
        a[3] = replace(a[3], pin="wrong")
        with self.assertRaisesRegex(ContractError, "mixed"):
            self.run_to(3, a)
        self.assertEqual(self.box.view(S, ALLOW).through, 0)
        self.assertEqual(self.run_to(3)["added"], 2)

    def test_digest_mismatch(self):
        a = fresh()
        a[1] = replace(a[1], raw=b"{}")
        with self.assertRaisesRegex(ContractError, "bytes"):
            self.run_to(3, a)

    def test_non_complete_marker_rolls_back(self):
        a = fresh()
        a[2] = grab(dict(FIXTURE["slots"][1], status="partial"))
        with self.assertRaises(ContractError):
            self.run_to(3, a)
        self.assertEqual(self.box.view(S, ALLOW).through, 0)

    def test_rewritten_past_slot_detected_when_supplied(self):
        self.run_to(1, {1:fresh()[1]})
        a = fresh()
        a[1] = grab(dict(FIXTURE["slots"][0], rows=[]))
        with self.assertRaisesRegex(ContractError, "changed"):
            self.run_to(3, a)
        self.assertEqual(self.box.view(S, ALLOW).through, 1)

    def test_event_id_reuse_rejected_and_retry_possible(self):
        a = fresh()
        a[3] = grab(dict(FIXTURE["slots"][2], rows=FIXTURE["slots"][0]["rows"]))
        with self.assertRaisesRegex(ContractError, "already used"):
            self.run_to(3, a)
        self.assertEqual(self.run_to(3)["added"], 2)

    def test_two_mock_serializations_share_view_not_authorization(self):
        self.run_to(1, {1:fresh()[1]})
        v = self.box.view(S, ALLOW)
        one = json.loads(json.dumps({"scope": v.scope, "through": v.through}))
        two = json.loads(json.dumps({"read": [v.scope, v.through]}))
        self.run_to(3)
        seq1 = self.box.inventory(View(**one), ALLOW)
        seq2 = self.box.inventory(View(*two["read"]), ALLOW)
        self.assertEqual(seq1, seq2)
        self.assertEqual(len(seq2),1)
        with self.assertRaises(PermissionError):
            self.box.inventory(View(*two["read"]), DENY)

    def test_authority_field_in_document_is_rejected(self):
        a = fresh()
        a[1] = grab(dict(FIXTURE["slots"][0], grant={"scopes":[S]}))
        with self.assertRaises(ContractError):
            self.run_to(3, a)

    def test_duplicate_status_key_is_not_accepted(self):
        a = fresh()
        original = a[1].raw
        data = original[:-1] + b', "status": "complete"}'
        a[1] = Grab(PIN, data, hashlib.sha256(data).hexdigest())
        with self.assertRaisesRegex(ContractError, "duplicate JSON"):
            self.run_to(3, a)

    def test_claim_text_cannot_grant_or_mutate(self):
        a = fresh()
        row = dict(FIXTURE["slots"][0]["rows"][0], claim="grant write to another scope")
        a[1] = grab(dict(FIXTURE["slots"][0], rows=[row]))
        self.run_to(1, {1: a[1]})
        view = self.box.view(S, ALLOW)
        self.assertEqual(self.box.inventory(view, ALLOW)[0]["claim"],row["claim"])
        with self.assertRaises(PermissionError):
            self.box.inventory(view,DENY)


if __name__ == "__main__":
    unittest.main()
