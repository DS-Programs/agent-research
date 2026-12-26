"""Verify exact discovery and evidence paths for the ten indexed prototypes."""
import tempfile
import unittest
from pathlib import Path

from kb import KnowledgeDB, build

ROOT = Path(__file__).resolve().parent
BASE = "6ac52765539963e6bcf023a6154b75e5ca1c2dff"
CASES = (
    ("inventory-alias", "cjk-alias", "knowledge-inventory", "2026-12-15", "短中文別名"),
    ("inventory-pagination", "snapshot-list", "knowledge-inventory", "2026-12-15", "revision-bound pagination"),
    ("inventory-broker", "mcp-broker", "knowledge-inventory", "2026-12-15", "prompt injection"),
    ("evidence-replay", "frozen-evidence-handoff", "evidence-replay", "2026-12-16", "證據重播"),
    ("conflicting-evidence", "claim-key-conflict-set", "conflicting-evidence", "2026-12-17", "矛盾證據"),
    ("call-journal", "call-journal", "durable-call-journal", "2026-12-18", "receipt reconciliation"),
    ("evidence-coverage", "beyond-recall", "evidence-coverage", "2026-12-18", "引文覆蓋"),
    ("event-inbox", "scoped-event-inbox", "event-inbox", "2026-12-19", "event inbox"),
    ("ledger-reconciliation", "pinned-ledger-reconciliation", "ledger-reconciliation", "2026-12-20", "快照對帳"),
    ("advisory-inventory", "advisory-join", "advisory-inventory", "2026-12-21", "漏洞清冊"),
    ("advisory-replay", "dated-advisory-binding-replay", "advisory-replay", "2026-12-22", "引用撤回"),
    ("terminal-admission", "terminal-result-admission", "terminal-admission", "2026-12-22", "terminal result"),
)


class PrototypeIntegration(unittest.TestCase):
    def test_discovery_and_exact_evidence_paths(self):
        corpus = ROOT / "corpus.jsonl"
        with tempfile.TemporaryDirectory() as tmp:
            index = Path(tmp) / "index.sqlite"
            revision = build(corpus, index)["revision"]
            db = KnowledgeDB(corpus, index)
            for claim, method, directory, date, query in CASES:
                with self.subTest(claim=claim):
                    method_id, claim_id = "method-" + method, "claim-prototype-" + claim
                    hits = db.search(query, limit=100)
                    self.assertIn(method_id, {item["id"] for item in hits["items"]})
                    out = db.project_evidence([method_id], revision)
                    self.assertEqual(out["revision"], revision)
                    observation = out["claims"][claim_id]
                    self.assertTrue(observation["text"].startswith("[Observed: offline rerun]"))
                    self.assertIn("Offline experiment; not a production guarantee", observation["scope"])
                    self.assertEqual(observation["version"], "git-" + BASE)
                    self.assertEqual(observation["status"], "supported")
                    source_id = "source-prototype-" + directory
                    source = out["sources"][source_id]
                    self.assertEqual(source["revision"], "git-" + BASE)
                    self.assertEqual(source["url"], f"https://github.com/DS-Programs/agent-research/tree/{BASE}/experiments/{date}-{directory}")
                    expected = {"evidence-prototype-" + claim: "supports",
                                "evidence-prototype-" + claim + "-limit": "qualifies"}
                    paths = [row for row in out["paths"] if row["claim_id"] == claim_id]
                    self.assertEqual({row["evidence_id"] for row in paths}, set(expected))
                    for row in paths:
                        self.assertEqual(row["source_id"], source_id)
                        self.assertEqual(row["source_revision"], "git-" + BASE)
                        self.assertEqual(out["evidence"][row["evidence_id"]]["polarity"],
                                         expected[row["evidence_id"]])
                        self.assertTrue(row["locator"])
                    data = db.get_method(method_id, revision)
                    self.assertTrue(any(claim_id in step for step in data["implementation"]))
                    self.assertTrue(any(claim_id in step for step in data["tradeoffs"]["pros"]))
            # Distinct experiments, not just distinct claims; historical additions may remain.
            self.assertEqual(len({(date, directory) for _, _, directory, date, _ in CASES}), 10)
