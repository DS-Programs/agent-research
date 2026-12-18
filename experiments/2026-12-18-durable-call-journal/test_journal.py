import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from journal import Call, FakeDestination, Grant, IdentityConflict, Journal, connect
from contextlib import closing


class JournalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.j_path = Path(tmp.name) / "journal.db"
        self.d_path = Path(tmp.name) / "destination.db"
        self.j = Journal(self.j_path)
        self.d = FakeDestination(self.d_path)
        self.call = Call("publish-1", "offline-demo", "test report")
        self.write = Grant(publish_target=self.call.target)
        self.read = Grant(read_target=self.call.target)

    def start_again(self):
        self.j = Journal(self.j_path)
        self.d = FakeDestination(self.d_path)

    def test_completed_receipt_reuse_zero_further_writes(self):
        self.assertEqual(self.j.run(self.call, self.d, self.write), "complete")
        self.start_again()
        self.assertEqual(self.j.run(self.call, self.d, Grant()), "complete")
        self.assertEqual(self.d.write_count(), 1)

    def test_lost_ack_restart_exact_read_only_zero_further_writes(self):
        self.assertEqual(self.j.run(self.call, self.d, self.write, lose_ack=True), "unknown")
        self.start_again()
        self.assertEqual(self.j.run(self.call, self.d, self.write), "unknown")
        self.assertEqual(self.j.reconcile(self.call, self.d, self.read), "complete")
        self.assertEqual(self.d.write_count(), 1)

    def test_missing_or_mismatched_receipt_stays_unknown(self):
        self.j.prepare(self.call)
        # Simulated crash after committed claim but before fake destination dispatch.
        with closing(connect(self.j_path)) as db:
            db.execute("UPDATE journal SET state='inflight'")
        self.start_again()
        both = Grant(publish_target=self.call.target, read_target=self.call.target)
        with self.subTest("missing"):
            self.assertEqual(self.j.run(self.call, self.d, both), "unknown")
            self.assertEqual(self.d.write_count(), 0)
        # Independent seeded receipt at destination with same ID but wrong payload/target.
        for wrong in (Call(self.call.id, self.call.target, "wrong"),
                      Call(self.call.id, "wrong", self.call.payload)):
            with self.subTest(wrong=wrong):
                with closing(connect(self.d_path)) as db:
                    db.execute("DELETE FROM writes")
                self.d.publish(wrong)
                self.assertEqual(self.j.run(self.call, self.d, both), "unknown")
                self.assertEqual(self.d.write_count(), 1)

    def test_known_never_dispatched_with_new_grant_once(self):
        self.j.prepare(self.call)
        self.start_again()
        self.assertEqual(self.j.reconcile(self.call, self.d, self.read), "not_dispatched")
        self.assertEqual(self.d.write_count(), 0)
        self.assertEqual(self.j.run(self.call, self.d, self.write), "complete")
        self.assertEqual(self.d.write_count(), 1)

    def test_missing_capability_or_unrelated_target_never_dispatches(self):
        for grant in (Grant(), self.read, Grant(publish_target="somewhere-else")):
            with self.subTest(grant=grant):
                self.assertEqual(self.j.run(self.call, self.d, grant), "denied")
                self.assertEqual(self.d.write_count(), 0)

    def test_worker_exit_after_effect_before_ack_is_recoverable(self):
        worker = (
            "import os, sys; from journal import *\n"
            "class ExitingDestination(FakeDestination):\n"
            "    def publish(self, call, **kw):\n"
            "        super().publish(call, **kw)\n"
            "        os._exit(71)\n"
            "Journal(sys.argv[1]).run(Call(*sys.argv[3:6]), "
            "ExitingDestination(sys.argv[2]), Grant(publish_target=sys.argv[4]))"
        )
        result = subprocess.run(
            [sys.executable, "-c", worker, str(self.j_path), str(self.d_path),
             self.call.id, self.call.target, self.call.payload],
            cwd=Path(__file__).resolve().parent,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            timeout=10,
        )
        self.assertEqual(result.returncode, 71)
        self.start_again()
        self.assertEqual(self.j.reconcile(self.call, self.d, self.read), "complete")
        self.assertEqual(self.d.write_count(), 1)

    def test_two_matching_destination_rows_are_ambiguous(self):
        self.assertEqual(self.j.run(self.call, self.d, self.write, lose_ack=True), "unknown")
        self.d.publish(self.call)  # Seed a duplicate independently of the journal.
        self.start_again()
        self.assertEqual(self.j.reconcile(self.call, self.d, self.read), "unknown")
        self.assertEqual(self.d.write_count(), 2)

    def test_same_id_with_different_payload_or_target_rejected(self):
        self.assertEqual(self.j.run(self.call, self.d, self.write), "complete")
        self.start_again()
        for call in (Call(self.call.id, self.call.target, "different"),
                     Call(self.call.id, "different-target", self.call.payload)):
            with self.subTest(call=call):
                with self.assertRaises(IdentityConflict):
                    self.j.run(call, self.d, Grant(publish_target=call.target))
                self.assertEqual(self.d.write_count(), 1)


if __name__ == "__main__":
    unittest.main()
