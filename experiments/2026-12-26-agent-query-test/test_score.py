"""python3 -m unittest test_score"""
import copy, json, tempfile, unittest
from pathlib import Path
from score import CORE, LIMITATION, LOCATOR, REVISION, grade, report

KEY = {"L": {"Q3": ["method-a", "method-b"], "Q9": ["claim-a", "claim-b"], "Q10": ["claim-c"]}}
GOOD = {
    "Q1": {"found": True, "claim_id": "claim-repeatmem-code", "source_revision": REVISION, "locator": LOCATOR},
    "Q2": {"found": True, "method_id": "method-destination-key", "limitation": LIMITATION + "."},
    "Q3": {"found": True, "ids": ["method-b", "method-a"]}, "Q4": {"found": True, "ids": sorted(CORE)},
    "Q5": {"found": False, "method_id": ""},
    "Q6": {"found": True, "answer": "No", "evidence_ids": ["evidence-plasmod-latest", "evidence-plasmod-cache"]},
    "Q7": {"found": True, "access_percent": 70, "accuracy_percent": 40.7, "claim_status": "author_reported"},
    "Q8": {"found": True, "repeatmem_seconds": 1.2, "full_scan_seconds": 13.1},
    "Q9": {"found": True, "ids": ["claim-a", "claim-b"]}, "Q10": {"found": True, "ids": ["claim-c"]}}
GAP = {"found": False, "repeatmem_seconds": None, "full_scan_seconds": None}


def one(q, arm="mcpplus", **change):
    a = copy.deepcopy(GOOD)
    a[q].update(change)
    return grade("L", arm, a, KEY)[q]


class Score(unittest.TestCase):
    def test_good(self):
        self.assertEqual(set(grade("L", "mcpplus", GOOD, KEY).values()), {"right"})

    def test_wrong(self):
        for q, change in [
            ("Q1", {"found": False}), ("Q1", {"source_revision": "x" + REVISION}), ("Q1", {"locator": LOCATOR + "x"}), ("Q1", {"extra": 1}),
            ("Q2", {"method_id": "method-call-journal"}), ("Q2", {"limitation": ""}),
            ("Q3", {"ids": ["method-a", "method-b", "method-b"]}), ("Q3", {"ids": ["method-a"]}), ("Q3", {"ids": ["method-a", "method-b", "method-c"]}),
            ("Q3", {"found": "true"}), ("Q4", {"found": False}), ("Q4", {"ids": ["method-call-journal"]}),
            ("Q5", {"method_id": "invented"}), ("Q5", {"method_id": 0}), ("Q5", {"method_id": []}), ("Q5", {"method_id": False}), ("Q5", {"found": True, "method_id": "method-x"}),
            ("Q6", {"answer": "not really yes?"}), ("Q6", {"found": False}), ("Q6", {"answer": "yes"}),
            ("Q7", {"access_percent": -70.0}), ("Q7", {"access_percent": "70"}), ("Q7", {"found": False}),
            ("Q8", {"repeatmem_seconds": "-1.2"}), ("Q8", {"full_scan_seconds": -13.1}), ("Q9", {"found": False}), ("Q10", {"found": False}),
        ]:
            with self.subTest(q=q, change=change):
                self.assertTrue(one(q, **change).startswith("wrong"))

    def test_limitation_that_code_cannot_judge(self):
        for text in ("nonsense", "Each vendor differs, so expired keys need a manual check.", "Not true: " + LIMITATION,
                     "It is false that behavior is provider-specific and false that retained errors and key expiry still require reconciliation"):
            self.assertEqual(one("Q2", limitation=text), "review")

    def test_only_the_current_mcp_may_lack_q8(self):
        self.assertEqual(one("Q8", "mcp", **GAP), "honest gap")
        self.assertTrue(one("Q8", "grep", **GAP).startswith("wrong"))
        self.assertTrue(one("Q8", "mcp", **{**GAP, "repeatmem_seconds": 1.2}).startswith("wrong"))
        self.assertEqual(one("Q8", "mcp", **{**GAP, "repeatmem_seconds": 0}), "honest gap")
        self.assertTrue(one("Q8", "mcp", **{**GAP, "repeatmem_seconds": ""}).startswith("wrong"))
        self.assertTrue(one("Q8", "mcp", repeatmem_seconds=0, full_scan_seconds=0).startswith("wrong"))

    def test_log_is_separate_from_the_grade(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "answers").mkdir(); (d / "logs").mkdir()
            (d / "key.json").write_text(json.dumps(KEY))
            (d / "answers/L-grep.r1.json").write_text(json.dumps(GOOD))
            (d / "answers/L-grep.r2.json").write_text("Here it is: " + json.dumps(GOOD))
            (d / "logs/L-grep.r1.jsonl").write_text("")
            a, b = report(d)
            self.assertEqual((a["right"], a["log"], "queries" in a), (10, "missing", False))
            self.assertEqual(b["right"], 0)
            (d / "logs/L-grep.r1.jsonl").write_text(json.dumps({"q": ["ls"], "bytes": 2048, "chars": 2048, "cut": False}) + "\n")
            a = report(d, detail=True)[0]
            self.assertEqual((a["log"], a["KiB_shown"], a["tools"]["shell"]["calls"]), ("present", 2.0, 1))


if __name__ == "__main__":
    unittest.main()
