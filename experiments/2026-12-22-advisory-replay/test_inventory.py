import json
import subprocess
import sys
import unittest
from pathlib import Path
from inventory import at, fixture, digest, PIN


class Tests(unittest.TestCase):
    def test_cli_baseline(self):
        actual = json.loads(subprocess.check_output([
            sys.executable, str(Path(__file__).with_name("inventory.py")),
            "--as-of", "80", "--summary"]))
        self.assertEqual((actual["articles"], actual["advisory_ids"],
                          actual["first_source_ids"], actual["without_id"]),
                         (80,156,76,4))

    def test_replay_preserves_both_revision_views(self):
        prior = at(fixture(),80,PIN)
        latest = at(fixture(),82,PIN)
        self.assertEqual(set(prior["advisory_ids"]) - set(latest["advisory_ids"]), {"SYN-001-3"})
        self.assertEqual(set(latest["advisory_ids"]) - set(prior["advisory_ids"]), {"SYN-LATER-1"})
        self.assertEqual(len(latest["provenance"]["SYN-001-1"]),2)
        self.assertEqual([x["state"] for x in prior["without_id"]],
                         ["narrative", "narrative", "unresolved", "unresolved"])
        self.assertEqual(len(latest["without_id"]),3)

    def test_order_and_revision_pin(self):
        events = fixture()
        self.assertEqual(at(events,81,PIN), at(events[::-1],81,PIN))
        events[0]["title"] = "changed"
        with self.assertRaisesRegex(ValueError,"revision mismatch"):
            at(events,81,PIN)

    def test_invalid_sequence_and_fork_independent_of_pin(self):
        events = fixture()
        events[-1]["parent"] = None
        with self.assertRaisesRegex(ValueError,"fork"):
            at(events,80,digest(events))
        del events[0]
        with self.assertRaisesRegex(ValueError,"sequence"):
            at(events,80,digest(events))

    def test_cutoff_is_exact(self):
        self.assertEqual(at(fixture(),0,PIN)["articles"],0)
        with self.assertRaisesRegex(ValueError,"checkpoint"):
            at(fixture(),83,PIN)
