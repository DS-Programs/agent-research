"""Two promises of the injection, supply chain and containment records; no model execution."""
import json
import re
import tempfile
import unittest
from pathlib import Path

from kb import KnowledgeDB, build

CORPUS = Path(__file__).resolve().parent / "corpus.jsonl"


class SearchWords(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = [json.loads(line) for line in CORPUS.read_text(encoding="utf-8").splitlines()]
        cls.methods = {r["id"]: r for r in cls.rows if r["record_type"] == "method"}

    def test_a_topic_word_finds_every_method_of_the_topic(self):
        with tempfile.TemporaryDirectory() as d:
            build(CORPUS, Path(d) / "index.sqlite")
            db = KnowledgeDB(CORPUS, Path(d) / "index.sqlite")
            for topic, words in (("topic-tool-supply-chain", ("供應鏈", "工具供應鏈", "supply chain")),
                                 ("topic-injection-defense", ("提示注入", "防注入"))):
                want = {m["id"] for m in self.methods.values() if m["topic_id"] == topic}
                self.assertTrue(want)
                for word in words:
                    with self.subTest(word=word):
                        self.assertLessEqual(want, {m["id"] for m in db.search(word, limit=100)["items"]})

    def test_every_source_named_in_an_implementation_note_backs_a_claim_of_that_method(self):
        method_of = {r["id"]: r["method_id"] for r in self.rows if r["record_type"] == "claim"}
        cited = {}
        for r in self.rows:
            if r["record_type"] == "evidence":
                cited.setdefault(method_of[r["claim_id"]], set()).add(r["source_id"])
        named = [(m["id"], s) for m in self.methods.values() for note in m["implementation"] for s in re.findall(r"^\[(source-[^\]]+)\]", note)]
        self.assertGreater(len(named), 50)
        self.assertEqual([pair for pair in named if pair[1] not in cited.get(pair[0], ())], [])


if __name__ == "__main__":
    unittest.main()
