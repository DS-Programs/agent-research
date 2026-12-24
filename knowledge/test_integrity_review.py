"""Regression tests for code review F01, F05, and F07 (temporary copies only)."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from kb import FORMAT, IndexIntegrityError, KnowledgeDB, build

ROOT = Path(__file__).resolve().parent


class IntegrityReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.corpus = self.root / "corpus.jsonl"
        self.corpus.write_bytes((ROOT / "corpus.jsonl").read_bytes())
        self.index = self.root / "index.sqlite"
        build(self.corpus, self.index)

    def test_f01_no_independent_lookup_and_old_format_rejected(self):
        self.assertEqual(FORMAT, "knowledge-sqlite-v3")
        with sqlite3.connect(self.index) as conn:
            tables = dict(conn.execute(
                "SELECT name, sql FROM sqlite_schema WHERE type='table'"))
            self.assertIn("WITHOUT ROWID", tables["records"].upper())
            self.assertIn("WITHOUT ROWID", tables["meta"].upper())
            indexes = conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='index'").fetchall()
            self.assertEqual(indexes, [])
            conn.execute("UPDATE meta SET value='knowledge-sqlite-v2' WHERE key='format'")
        with self.assertRaisesRegex(IndexIntegrityError, "unsupported index format"):
            KnowledgeDB(self.corpus, self.index)

    def test_f01_physical_record_key_corruption_fails_closed(self):
        # Mutate a primary-table key and the query's kind/topic bytes in the
        # SQLite file, not the corpus. Verify actual enumeration and counts.
        valid = KnowledgeDB(self.corpus, self.index)
        expected = valid.list_methods("topic-retrieval")
        self.assertGreater(expected["total"], 0)
        raw = self.index.read_bytes()
        key = b"method-repeatmemmethodtopic-retrieval"
        positions = []
        offset = -1
        while (offset := raw.find(key, offset + 1)) >= 0:
            positions.append(offset)
        self.assertTrue(positions, "test fixture must contain the actual record key")
        for pos in positions:
            for delta in (0, len(b"method-repeatmem"), len(b"method-repeatmemmethod")):
                with self.subTest(pos=pos, delta=delta):
                    damaged = bytearray(raw)
                    damaged[pos + delta] ^= 1
                    path = self.root / "damaged.sqlite"
                    path.write_bytes(damaged)
                    db = KnowledgeDB(self.corpus, path, eager=False)
                    for operation in (
                        lambda: db.list_methods("topic-retrieval"),
                        db.info,
                        lambda: db.get_method("method-repeatmem"),
                    ):
                        with self.assertRaises(IndexIntegrityError):
                            operation()

    def test_f01_structural_check_detects_divergent_secondary_lookup(self):
        # Artificially re-introduce the old lookup index to ensure the SQLite
        # structural check detects the exact originally reported corruption.
        with sqlite3.connect(self.index) as conn:
            conn.execute("CREATE INDEX lookup ON records(kind, topic, id)")
        raw = self.index.read_bytes()
        key = b"methodtopic-retrievalmethod-"
        positions = []
        offset = -1
        while (offset := raw.find(key, offset + 1)) >= 0:
            positions.append(offset)
        self.assertTrue(positions)
        checked = 0
        expected = KnowledgeDB(self.corpus, self.index).list_methods("topic-retrieval")
        for pos in positions:
            damaged = bytearray(raw)
            damaged[pos + 12] ^= 1
            path = self.root / "damaged.sqlite"
            path.write_bytes(damaged)
            try:
                out = KnowledgeDB(self.corpus, path, eager=False).list_methods("topic-retrieval")
                # A write into unallocated bytes is harmless.
                self.assertEqual(out, expected)
            except IndexIntegrityError:
                checked += 1
        self.assertGreater(checked, 0, "no used SQLite lookup key was tested")

    def test_f05_blob_record_changes_raise_typed_rebuild_error(self):
        with sqlite3.connect(self.index) as conn:
            conn.execute("UPDATE records SET body=CAST(body AS BLOB) WHERE id='method-repeatmem'")
        with self.assertRaisesRegex(IndexIntegrityError, "run build"):
            KnowledgeDB(self.corpus, self.index)
        run = subprocess.run(
            [sys.executable, str(ROOT / "kb.py"), "--corpus", str(self.corpus),
             "--db", str(self.index), "info"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10,
        )
        self.assertNotEqual(run.returncode, 0)
        self.assertFalse(run.stdout)
        self.assertIn(b"run build", run.stderr)
        self.assertNotIn(b"Traceback", run.stderr)

    def test_f07_existing_hardlink_to_corpus_rejected(self):
        before = self.corpus.read_bytes()
        alias = self.root / "hardlink.sqlite"
        try:
            os.link(self.corpus, alias)
        except OSError as exc:
            self.skipTest(f"hard links unavailable on this filesystem: {exc}")
        self.assertTrue(self.corpus.samefile(alias))
        with self.assertRaisesRegex(ValueError, "corpus and DB must be different paths"):
            build(self.corpus, alias)
        self.assertEqual(self.corpus.read_bytes(), before)
        self.assertEqual(alias.read_bytes(), before)
        self.assertTrue(self.corpus.samefile(alias))

    def test_f07_symlink_and_same_path_rejected(self):
        with self.assertRaisesRegex(ValueError, "corpus and DB must be different paths"):
            build(self.corpus, self.corpus)
        before = self.corpus.read_bytes()
        alias = self.root / "symbolic.sqlite"
        try:
            alias.symlink_to(self.corpus)
        except OSError as exc:
            self.skipTest(f"symbolic links unavailable on this filesystem: {exc}")
        with self.assertRaisesRegex(ValueError, "corpus and DB must be different paths"):
            build(self.corpus, alias)
        self.assertEqual(self.corpus.read_bytes(), before)
        self.assertTrue(alias.is_symlink())


if __name__ == "__main__":
    unittest.main()
