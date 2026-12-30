"""Regression tests for code review F01, F05, F07, F21, and F26 (temporary copies only)."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import kb
from mcp_server import Server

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
        with closing(sqlite3.connect(self.index)) as conn, conn:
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

    def _records(self, path):
        """What SQLite itself reads from the table, without kb.py's checks."""
        with closing(sqlite3.connect(path)) as conn:
            try:
                return conn.execute("SELECT * FROM records ORDER BY id").fetchall()
            except sqlite3.Error:
                return "unreadable"

    def _flip_record_keys(self, raw):
        """Damage every copy of one record key. A copy that SQLite still reads must be refused.
        SQLite also leaves old copies in unused space; damaging those must change nothing."""
        path = self.root / "damaged.sqlite"
        path.write_bytes(raw)
        rows, valid = self._records(path), KnowledgeDB(self.corpus, path)
        operations = [
            lambda db: db.list_methods("topic-retrieval"),
            lambda db: db.info(),
            lambda db: db.get_method("method-repeatmem"),
        ]
        expected = [operation(valid) for operation in operations]
        self.assertGreater(expected[0]["total"], 0)
        key = b"method-repeatmemmethodtopic-retrieval"
        refused = unused = 0
        offset = -1
        while (offset := raw.find(key, offset + 1)) >= 0:
            for delta in (0, len(b"method-repeatmem"), len(b"method-repeatmemmethod")):
                with self.subTest(pos=offset, delta=delta):
                    damaged = bytearray(raw)
                    damaged[offset + delta] ^= 1
                    path.write_bytes(damaged)
                    read = self._records(path) != rows
                    db = KnowledgeDB(self.corpus, path, eager=False)
                    for operation, result in zip(operations, expected):
                        if read:
                            with self.assertRaises(IndexIntegrityError):
                                operation(db)
                        else:
                            self.assertEqual(operation(db), result)
                    refused, unused = refused + read, unused + (not read)
        return refused, unused

    def test_f01_physical_record_key_corruption_fails_closed(self):
        # Mutate a primary-table key and the query's kind/topic bytes in the
        # SQLite file, not the corpus. Verify actual enumeration and counts.
        raw = self.index.read_bytes()
        refused, unused = self._flip_record_keys(raw)
        self.assertEqual(refused, 3, "the key of the one stored record, damaged in three places")
        # The same key in space that no page uses: accepted, and nothing else changes.
        page = int.from_bytes(raw[16:18], "big")
        key = b"method-repeatmemmethodtopic-retrieval"
        for start in range(page, len(raw), page):
            header = 12 if raw[start] in (2, 5) else 8
            gap = header + 2 * int.from_bytes(raw[start + 3:start + 5], "big")
            if raw[start] in (2, 5, 10, 13) and int.from_bytes(raw[start + 5:start + 7], "big") - gap > len(key):
                break
        else:
            self.fail("no page with enough unused space")
        copy = bytearray(raw)
        copy[start + gap:start + gap + len(key)] = key
        self.assertEqual(self._flip_record_keys(bytes(copy)), (3, unused + 3))

    def test_f01_structural_check_detects_divergent_secondary_lookup(self):
        # Artificially re-introduce the old lookup index to ensure the SQLite
        # structural check detects the exact originally reported corruption.
        with closing(sqlite3.connect(self.index)) as conn, conn:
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
        with closing(sqlite3.connect(self.index)) as conn, conn:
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


    def test_f21_schema_utf8_corruption_is_typed_index_error(self):
        # Actual SQLite schema text, not a row payload: a high-bit flip in
        # CREATE causes either a SQLite error or a UnicodeDecodeError depending
        # on the Python/SQLite combination. Both must be rebuild errors.
        raw = bytearray(self.index.read_bytes())
        i = raw.find(b"CREATE TABLE")
        self.assertGreaterEqual(i, 0)
        raw[i + 2] ^= 0x80
        damaged = self.root / "bad-schema.sqlite"
        damaged.write_bytes(raw)
        db = KnowledgeDB(self.corpus, damaged, eager=False)
        with self.assertRaisesRegex(IndexIntegrityError, "run build"):
            db.info()
        server = Server(db)
        server.state = "ready"
        response = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": "info"}})
        self.assertTrue(response["result"]["isError"])
        self.assertIn("rebuild", response["result"]["content"][0]["text"])
        run = subprocess.run(
            [sys.executable, str(ROOT / "kb.py"), "--corpus", str(self.corpus),
             "--db", str(damaged), "info"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10,
        )
        self.assertNotEqual(run.returncode, 0)
        self.assertFalse(run.stdout)
        self.assertIn(b"run build", run.stderr)
        self.assertNotIn(b"Traceback", run.stderr)

    def test_f21_unicode_decode_error_during_sqlite_open_is_typed(self):
        # Exercise the precise error class even on SQLite versions that
        # convert the physical mutation above into sqlite3.OperationalError.
        with patch.object(kb.sqlite3, "connect", side_effect=UnicodeDecodeError(
            "utf-8", b"\xff", 0, 1, "invalid start byte"
        )):
            with self.assertRaisesRegex(IndexIntegrityError, "run build"):
                KnowledgeDB(self.corpus, self.index)

    @unittest.skipUnless(os.name == "posix", "closed fd reproduction is POSIX-specific")
    def test_f26_cli_build_with_closed_stdout(self):
        index = self.root / "closed-stdout.sqlite"
        # Close descriptor 1 in the child shell only; do not mutate the
        # calling test runner's stdout or substitute /dev/null.
        run = subprocess.run(
            ["/bin/sh", "-c", 'exec "$@" >&-', "sh", sys.executable,
             str(ROOT / "kb.py"), "--corpus", str(self.corpus),
             "--db", str(index), "build"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr, b"")
        self.assertEqual(KnowledgeDB(self.corpus, index).info(),
                         KnowledgeDB(self.corpus, self.index).info())

    def test_f07_rechecks_destination_immediately_before_replace(self):
        before = self.corpus.read_bytes()
        alias = self.root / "late-alias.sqlite"
        # Check hardlink support without altering the source.
        probe = self.root / "probe"
        try:
            os.link(self.corpus, probe)
        except OSError as exc:
            self.skipTest(f"hard links unavailable on this filesystem: {exc}")
        probe.unlink()
        read = kb._read
        calls = 0

        def read_and_link(path):
            nonlocal calls
            result = read(path)
            calls += 1
            if calls == 2:
                # Introduce the alias after the first distinct-path check
                # and just before the final same-file verification.
                os.link(self.corpus, alias)
            return result

        with patch.object(kb, "_read", side_effect=read_and_link):
            with self.assertRaisesRegex(ValueError, "corpus and DB must be different paths"):
                build(self.corpus, alias)
        self.assertEqual(calls, 2)
        self.assertEqual(self.corpus.read_bytes(), before)
        self.assertEqual(alias.read_bytes(), before)
        self.assertTrue(self.corpus.samefile(alias))
        self.assertFalse(list(self.root.glob(".late-alias.sqlite.*.tmp")))

    def test_invalid_index_parent_directory_error(self):
        # A regular file is not a directory; diagnostic should say so clearly.
        parent = self.root / "regular-file"
        parent.write_text("do not overwrite", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "index directory not found"):
            build(self.corpus, parent / "index.sqlite")
        self.assertEqual(parent.read_text(encoding="utf-8"), "do not overwrite")
        with self.assertRaisesRegex(ValueError, "index directory not found"):
            build(self.corpus, parent / "nested" / "index.sqlite")
        with patch.object(Path, "stat", side_effect=PermissionError("access denied")):
            with self.assertRaisesRegex(PermissionError, "access denied"):
                build(self.corpus, self.root / "permission-denied.sqlite")


if __name__ == "__main__":
    unittest.main()
