"""list_claims, compact list_methods and search_records against oracles read straight from the JSONL file."""
import json
import tempfile
import unittest
from pathlib import Path

from kb import CLAIM_STATUS, KINDS, NOT_SEARCHED, CursorError, KnowledgeDB, _contains, _normal, _texts, build
from mcp_server import TOOLS, Server

CORPUS = Path(__file__).resolve().parent / "corpus.jsonl"


def load(path):
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        rows.setdefault(row["record_type"], {})[row["id"]] = row
    return rows


class ListAndSearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.temp.name)
        build(CORPUS, cls.dir / "index.sqlite")
        cls.db = KnowledgeDB(CORPUS, cls.dir / "index.sqlite")
        cls.rows = load(CORPUS)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def all_pages(self, call, limit, **filters):
        items, cursor, pages = [], None, 0
        while True:
            page = call(limit=limit, cursor=cursor, **filters)
            items += page["items"]
            pages += 1
            cursor = page["next_cursor"]
            if cursor is None:
                self.assertEqual(len(items), page["total"])
                return items, pages

    def expected_claims(self, topic=None, status=None, source_id=None):
        claims, methods, evidence = self.rows["claim"], self.rows["method"], self.rows["evidence"]
        return sorted(
            c["id"] for c in claims.values()
            if (topic is None or methods[c["method_id"]]["topic_id"] == topic)
            and (status is None or c["status"] == status)
            and (source_id is None or any(evidence[e]["source_id"] == source_id for e in c["evidence_ids"])))

    def test_claim_filters_match_the_corpus(self):
        topics, sources = [None, *self.rows["topic"]], [None, *self.rows["source"]]
        for topic in topics:
            for status in [None, *sorted(CLAIM_STATUS)]:
                for source_id in sources:
                    with self.subTest(topic=topic, status=status, source_id=source_id):
                        items, _ = self.all_pages(self.db.list_claims, 100, topic=topic, status=status, source_id=source_id)
                        self.assertEqual([c["id"] for c in items], self.expected_claims(topic, status, source_id))
                        for c in items:
                            full = self.rows["claim"][c["id"]]
                            self.assertEqual(c, {k: full[k] for k in ("id", "method_id", "status")})

    def test_claim_pages(self):
        want = self.expected_claims(status="author_reported")
        self.assertGreater(len(want), 3)
        for limit in (1, 2, 3, min(len(want), 99), 100):
            items, pages = self.all_pages(self.db.list_claims, limit, status="author_reported")
            self.assertEqual([c["id"] for c in items], want)
            self.assertEqual(pages, -(-len(want) // limit))

    def test_claim_cursor_is_bound(self):
        cursor = self.db.list_claims(status="supported", limit=1)["next_cursor"]
        methods = self.db.list_methods("topic-retrieval", limit=1)["next_cursor"]
        for args in ({"cursor": cursor}, {"cursor": cursor, "status": "uncertain"}, {"cursor": methods},
                     {"cursor": cursor, "status": "supported", "topic": "topic-retrieval"}, {"cursor": "x"}):
            with self.subTest(args=args), self.assertRaises(CursorError):
                self.db.list_claims(**args)
        with self.assertRaises(CursorError):
            self.db.list_methods("topic-retrieval", cursor=cursor)

    def test_cursor_dies_with_its_revision(self):
        corpus, index = self.dir / "changed.jsonl", self.dir / "changed.sqlite"
        rows = CORPUS.read_text(encoding="utf-8")
        corpus.write_text(rows, encoding="utf-8")
        build(corpus, index)
        cursor = KnowledgeDB(corpus, index).list_claims(limit=1)["next_cursor"]
        corpus.write_text(rows.replace("Initial public-source seed", "Changed seed"), encoding="utf-8")
        build(corpus, index)
        with self.assertRaises(CursorError):
            KnowledgeDB(corpus, index).list_claims(limit=1, cursor=cursor)

    def test_unknown_values_are_errors_not_empty_lists(self):
        for call in (lambda: self.db.list_claims(topic="topic-missing"), lambda: self.db.list_claims(source_id="source-missing"),
                     lambda: self.db.list_claims(source_id="claim-tmem"), lambda: self.db.search_records("x y", topic="topic-missing")):
            with self.assertRaises(KeyError):
                call()
        for call in (lambda: self.db.list_claims(status="current"), lambda: self.db.list_claims(limit=101), lambda: self.db.list_claims(limit=0),
                     lambda: self.db.list_methods("topic-retrieval", detail="ids"), lambda: self.db.search_records(" "),
                     lambda: self.db.search_records("x", kind="note"), lambda: self.db.search_records("x", limit=True)):
            with self.assertRaises(ValueError):
                call()

    def test_compact_methods_are_the_same_list(self):
        for topic in self.rows["topic"]:
            full, _ = self.all_pages(lambda **k: self.db.list_methods(topic, **k), 3)
            compact, _ = self.all_pages(lambda **k: self.db.list_methods(topic, detail="compact", **k), 3)
            self.assertEqual(compact, [{k: m[k] for k in ("id", "title", "aliases", "status")} for m in full])
            self.assertIn("implementation", self.db.list_methods(topic)["items"][0])

    def holding(self, *words):
        """IDs of the records whose text holds any of the words, by a plain scan that shares no code with the search."""
        out = set()
        for kind in KINDS:
            for row in self.rows[kind].values():
                values = [v for k, v in row.items() if k not in ("record_type", "status", "polarity", "coverage", "accessed_at")
                          and not k.endswith("_id") and not k.endswith("_ids")]
                values = [x for v in values for x in (sum(v.values(), []) if isinstance(v, dict) else v if isinstance(v, list) else [v])]
                if any(w in _normal(v) for w in words for v in values):
                    out.add(row["id"])
        return out

    def test_search_records_finds_every_record_with_the_word(self):
        for query, words in (("LatestVersion", ["latestversion"]), ("Plasmod", ["plasmod"]), ("2612.34253", ["2612", "34253"]),
                             ("冪等", ["冪等"]), ("receipt", ["receipt"]), ("revision", ["revision"]), ("ＢＭ25", ["bm25"]), ("zzzz", ["zzzz"])):
            with self.subTest(query=query):
                page = self.db.search_records(query, limit=100)
                self.assertEqual(page["words"], words)
                self.assertLessEqual(page["total"], 100)  # Otherwise the comparison below would miss some.
                self.assertEqual({hit["id"] for hit in page["items"]}, self.holding(*words))
                self.assertEqual(page["returned"], page["total"])
        self.assertEqual(self.db.search_records("2612.34253")["items"][0]["matched_words"], 2)

    def test_search_records_order_snippet_and_filters(self):
        page = self.db.search_records("plasmod latestversion", limit=100)
        counts = [hit["matched_words"] for hit in page["items"]]
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertEqual(counts[0], 2)
        for hit in page["items"]:
            self.assertTrue(any(w in _normal(hit["snippet"]) for w in page["words"]), hit)
            self.assertLessEqual(len(hit["snippet"]), 202)
        for kind in KINDS:
            some = self.db.search_records("plasmod", kind=kind, limit=100)
            self.assertEqual({h["id"] for h in some["items"]}, self.holding("plasmod") & set(self.rows[kind]))
            self.assertEqual(some["search_scope"], kind + "_records_only")
        # A topic covers its methods, their claims and evidence, and the sources which that evidence cites.
        everywhere = {h["id"] for h in self.db.search_records("plasmod", limit=100)["items"]}
        inside = {h["id"] for h in self.db.search_records("plasmod", topic="topic-evidence", limit=100)["items"]}
        self.assertTrue(inside and inside <= everywhere)
        self.assertIn("source-plasmod-docs", inside)
        self.assertEqual(self.db.search_records("plasmod", topic="topic-harness")["total"], 0)

    def test_snippet_shows_the_match_where_normalizing_moves_it(self):
        filler = "x" * 220 + " "
        for name, text, query, shown in (
                ("full width", filler + "ＬａｔｅＭａｔｃｈ", "LateMatch", "ＬａｔｅＭａｔｃｈ"),
                ("casefold grows", "ß" * 300 + " LateMatch " + "ß" * 300, "latematch", "LateMatch"),
                ("compatibility form grows", "\ufdfa" * 300 + " LateMatch", "LateMatch", "LateMatch"),
                ("spaces shrink", "a" + " " * 500 + "b " * 100 + "LateMatch", "LateMatch", "LateMatch"),
                ("marks compose", "e\u0301" * 300 + " LateMatch", "LateMatch", "LateMatch"),
                ("ligature inside the match", filler + "ｅﬃcient", "efficient", "ｅﬃcient"),
                ("CJK", "知識" * 200 + "冪等" + "知識" * 200, "冪等", "冪等"),
                ("a lone letter is a word, not part of one", "cache " * 60 + "in C today", "C", "in C today"),
                ("at the start", "LateMatch " + "x" * 400, "LateMatch", "LateMatch"),
                ("a long match fits", filler + "y" * 160, "y" * 160, "y" * 160),
                ("a long match with marks fits", filler + "e\u0301" * 90, "\u00e9" * 90, "e\u0301" * 90),
                ("a match of the full width", filler + "y" * 200 + " z", "y" * 200, "y" * 200),
                ("a longer match is cut at its end", filler + "y" * 260, "y" * 260, "y" * 200)):
            with self.subTest(name):
                corpus, index = self.dir / "snippet.jsonl", self.dir / "snippet.sqlite"
                topic = {**self.rows["topic"]["topic-retrieval"], "description": text}
                corpus.write_text(json.dumps(topic) + "\n", encoding="utf-8")
                build(corpus, index)
                page = KnowledgeDB(corpus, index).search_records(query)
                self.assertEqual(page["total"], 1)
                snippet = page["items"][0]["snippet"]
                self.assertIn(shown, snippet)
                self.assertIn(snippet.strip("…"), text)  # Always the original text, never the normalized one.
                self.assertLessEqual(len(snippet), 202)

    def test_every_snippet_of_the_corpus_shows_a_match(self):
        for word in ("mcp", "source", "a", "r", "研究"):
            for hit in self.db.search_records(word, limit=100)["items"]:
                self.assertTrue(_contains(word, _normal(hit["snippet"])), (word, hit))

    def test_zero_hits_promise_no_more_than_was_searched(self):
        # Values that exist only in skipped fields, or outside the chosen kind, give zero hits.
        # The pinned corpus keeps this true while the live one grows.
        pinned = CORPUS.parent / "fixtures" / "corpus-2026-12-25.jsonl"
        build(pinned, self.dir / "pinned.sqlite")
        db = KnowledgeDB(pinned, self.dir / "pinned.sqlite")
        self.assertGreater(db.list_claims(status="supported")["total"], 0)
        self.assertEqual(db.search_records("supported")["total"], 0)
        self.assertGreater(db.search_records("LatestVersion")["total"], 0)
        self.assertEqual(db.search_records("LatestVersion", kind="topic")["total"], 0)
        # Both descriptions must name every skipped field, the way out, and the limits of a zero.
        readme = (CORPUS.parent / "README.md").read_text(encoding="utf-8")
        described = TOOLS["search_records"][0]
        for text in (described, readme):
            for field in (*NOT_SEARCHED, "*_id", "*_ids"):
                self.assertIn(field, text)
        self.assertIn("does not mean that the knowledge base lacks", described)
        self.assertIn("list_claims (status, source_id)", described)
        self.assertIn("它不表示知識庫沒有這個主題", readme)
        # Every field of the schema is either searched, or named as skipped, or a reference.
        schema = json.loads((CORPUS.parent / "corpus.schema.json").read_text(encoding="utf-8"))["$defs"]
        for kind, spec in schema.items():
            if kind not in KINDS:
                continue
            for field, rule in spec["properties"].items():
                row = {"id": "x", field: "needle"} if field != "id" else {"id": "needle"}
                searched = "needle" in list(_texts(row))
                self.assertEqual(searched, field not in NOT_SEARCHED and not field.endswith(("_id", "_ids")), (kind, field))

    def test_method_search_is_unchanged(self):
        self.assertEqual(self.db.search("LatestVersion")["search_scope"], "method_records_only")
        self.assertEqual(self.db.search("LatestVersion")["total"], 0)
        self.assertGreater(self.db.search_records("LatestVersion")["total"], 0)

    def test_over_mcp(self):
        server = Server(self.db)
        server.state = "ready"

        def call(name, **args):
            return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})["result"]
        self.assertEqual(call("list_claims", source_id="source-plasmod-docs")["structuredContent"], self.db.list_claims(source_id="source-plasmod-docs"))
        self.assertEqual(call("search_records", query="LatestVersion")["structuredContent"], self.db.search_records("LatestVersion"))
        for name, args, text in (("list_claims", {"topic": "topic-missing"}, "Unknown knowledge record"),
                                 ("list_claims", {"status": "current"}, "status must be one of"),
                                 ("list_claims", {"cursor": "broken"}, "restart pagination"),
                                 ("list_methods", {"topic": "topic-retrieval", "detail": "ids"}, "detail must be one of"),
                                 ("search_records", {"query": "x", "kind": "note"}, "kind must be one of")):
            with self.subTest(name=name, args=args):
                out = call(name, **args)
                self.assertTrue(out["isError"])
                self.assertIn(text, out["content"][0]["text"])
                self.assertNotIn("structuredContent", out)


if __name__ == "__main__":
    unittest.main()
