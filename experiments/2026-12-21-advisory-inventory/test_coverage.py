import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import advisory_inventory as coverage


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.revision, self.articles = coverage.load()

    def test_contract_via_cli(self):
        data = json.loads(subprocess.check_output(
            [sys.executable, str(coverage.ROOT / "advisory_inventory.py")], cwd="/tmp"))
        self.assertEqual((data["articles_scanned"], data["known_ids"], data["first_source_ids"]), (6,32,6))
        expected = {f"SYN-{i:02}-{j:02}" for i, n in enumerate((7, 6, 6, 5, 4, 4), 1)
                    for j in range(1, n + 1)}
        self.assertEqual({row["id"] for row in data["advisories"]}, expected)
        self.assertEqual(set(data["missed_by_first_source"]),
                         expected - {f"SYN-{i:02}-01" for i in range(1, 7)})
        self.assertEqual(data["revision"], self.revision)
        self.assertEqual(data["advisories"][0]["provenance"], [
            {"article_id": "article-1", "source": "https://advisories.example/1/1"}])

    def test_filters(self):
        run = coverage.enumerate_advisories
        self.assertEqual(len(run(self.articles, active_only=True)), 31)
        self.assertEqual(len(run(self.articles, ecosystem="ExampleJS", package="package-6")), 4)
        self.assertEqual(run(self.articles, package="not-in-fixture"), [])

    def test_order_and_multi_article_provenance(self):
        run = coverage.enumerate_advisories
        extra = {"id": "article-copy", "advisories": [self.articles[0]["advisories"][0]]}
        a = self.articles + [extra]
        self.assertEqual(run(a), run(reversed(a)))
        self.assertEqual(len(run(a)), 32)
        self.assertEqual(len(run(a)[0]["provenance"]), 2)

    def test_filter_does_not_hide_conflicting_metadata(self):
        original = self.articles[0]["advisories"][0]
        conflict = {"id": "conflict", "advisories": [{**original, "withdrawn": True}]}
        with self.assertRaisesRegex(ValueError, "conflicting synthetic identity"):
            coverage.enumerate_advisories(self.articles + [conflict], active_only=True)

    def test_revision_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory(dir=coverage.ROOT) as tmp:
            root = Path(tmp)
            (root / "fixture.sha256").write_text(self.revision)
            (root / "fixture.json").write_text("{}")
            with patch.object(coverage, "ROOT", root), self.assertRaisesRegex(ValueError, "revision"):
                coverage.load()
