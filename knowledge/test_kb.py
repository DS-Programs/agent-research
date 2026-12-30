"""Acceptance tests against a hand-listed public research corpus and synthetic history."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from kb import KnowledgeDB, build, validate

HERE = Path(__file__).resolve().parent
CORPUS = Path(os.environ.get("KB_ALPHA_CORPUS", HERE / "fixtures" / "alpha-2026-12-23.jsonl"))
GOLD = {
    "topic-retrieval": {"method-snapshot-list", "method-postgres-text", "method-cjk-alias",
                        "method-hybrid-rank", "method-contextual-retrieval", "method-ir-benchmark",
                        "method-repeatmem"},
    "topic-evidence": {"method-provenance-revision", "method-advisory-join", "method-tmem",
                       "method-beyond-recall", "method-feb30"},
    "topic-execution": {"method-durable-workflow", "method-call-journal", "method-destination-key"},
    "topic-harness": {"method-mcp-broker", "method-harness-learning", "method-sakana-loop"}
}
GOLD_EVIDENCE = {
    "evidence-"+m.removeprefix("method-") for ms in GOLD.values() for m in ms if m!="method-repeatmem"
} | {"evidence-repeatmem-paper", "evidence-repeatmem-code"}

def write_rows(path, records):
    path.write_text("".join(json.dumps(r, ensure_ascii=False)+"\n" for r in records),encoding="utf-8")

class Acceptance(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.corpus=Path(self.tmp.name)/"c.jsonl";self.corpus.write_bytes(CORPUS.read_bytes())
        self.index=Path(self.tmp.name)/"db.sqlite"
        self.records=[json.loads(l) for l in self.corpus.read_text(encoding="utf-8").splitlines()]
        self.revision=build(self.corpus,self.index)["revision"]
        self.db=KnowledgeDB(self.corpus,self.index)

    def test_complete_inventory_and_evidence_access(self):
        self.assertEqual(set(x["id"] for x in self.db.list_topics()["items"]),set(GOLD))
        reached=set()
        for topic, expected in GOLD.items():
            seen=[]; cursor=None
            while True:
                page=self.db.list_methods(topic,limit=2,cursor=cursor)
                self.assertEqual(page["revision"],self.revision)
                self.assertEqual(page["total"],len(expected))
                self.assertEqual(page["coverage"],"seed")
                seen.extend(x["id"] for x in page["items"])
                cursor=page["next_cursor"]
                if cursor is None:break
            self.assertEqual(seen,sorted(expected))
            for id_ in seen:
                m=self.db.get_method(id_,revision=self.revision)
                self.assertTrue(m["implementation"] and m["tradeoffs"]["pros"] and m["tradeoffs"]["cons"])
                for cid in m["claim_ids"]:
                    c=self.db.get_claim(cid,revision=self.revision)
                    self.assertEqual(c["method_id"],id_)
                    for eid in c["evidence_ids"]:
                        e=self.db.get_evidence(eid,revision=self.revision)
                        self.assertEqual(e["claim_id"],cid)
                        self.assertEqual(e["source"]["id"],e["source_id"])
                        self.assertTrue(e["source"]["url"].startswith("https://"))
                        self.assertTrue(e["locator"] and e["source"]["revision"])
                        reached.add(eid)
        self.assertEqual(reached,GOLD_EVIDENCE)

    def test_ranked_search_short_alias_scope_and_topk(self):
        for q,id_ in [("別名","method-cjk-alias"),("全列","method-snapshot-list"),
                      ("ＦＥＢ－３０","method-feb30"),("版本","method-tmem")]:
            out=self.db.search(q,limit=1)
            self.assertEqual(out["items"][0]["id"],id_)
            self.assertTrue(out["ranked"])
        out=self.db.list_methods("topic-retrieval",limit=1)
        self.assertEqual(out["total"],7)
        self.assertIsNotNone(out["next_cursor"])
        hits=self.db.list_methods("topic-retrieval",scope="PostgreSQL transaction isolation")
        self.assertEqual([m["id"] for m in hits["items"]],["method-snapshot-list"])
        miss=self.db.list_methods("topic-retrieval",scope="No such scope")
        self.assertEqual(miss["total"],0)
        self.assertEqual(miss["coverage"],"seed")
        with self.assertRaises(KeyError):self.db.list_methods("unknown-topic")

    def test_distinct_scope_and_versions(self):
        # Actual related claims: paper proposal and pinned implementation qualification.
        m=self.db.get_method("method-repeatmem",revision=self.revision)
        self.assertEqual(len(m["claim_ids"]),2)
        a=self.db.get_claim("claim-repeatmem-paper",revision=self.revision)
        b=self.db.get_claim("claim-repeatmem-code",revision=self.revision)
        self.assertNotEqual(a["version"],b["version"])
        self.assertIn(b["id"],a["related_claim_ids"])
        self.assertEqual(self.db.get_evidence(b["evidence_ids"][0],revision=self.revision)["polarity"],"qualifies")
        # Synthetic conflict, same alias in two different topic scopes; neither overwritten.
        methods=[r for r in self.records if r["record_type"]=="method"]
        c0=next(r for r in self.records if r["id"]=="claim-snapshot-list")
        c0["status"]="superseded"
        c0["related_claim_ids"]=["claim-synthetic-conflict"]
        mt=next(r for r in methods if r["id"]=="method-postgres-text")
        mt["aliases"].append("全列")
        c={**c0,"id":"claim-synthetic-conflict","status":"contradicted",
           "version":"synthetic-only-v2","evidence_ids":["evidence-synthetic-conflict"],
           "related_claim_ids":[c0["id"]],"text":"Synthetic conflict used only by tests."}
        e={"record_type":"evidence","id":"evidence-synthetic-conflict","claim_id":c["id"],
           "source_id":"source-snapshot-list","locator":"Synthetic test fixture, not source assertion",
           "summary":"Synthetic evidence record for conflict behavior","polarity":"contradicts"}
        next(r for r in methods if r["id"]==c0["method_id"])["claim_ids"].append(c["id"])
        write_rows(self.corpus,self.records+[c,e]);build(self.corpus,self.index)
        db=KnowledgeDB(self.corpus,self.index)
        self.assertEqual(db.get_claim(c0["id"])["status"],"superseded")
        self.assertEqual(db.get_claim(c["id"])["status"],"contradicted")
        self.assertEqual(db.get_evidence(e["id"])["polarity"],"contradicts")
        self.assertTrue({"method-snapshot-list","method-postgres-text"} <= {x["id"] for x in db.search("全列")["items"]})

    def test_stale_cursor_and_index_integrity(self):
        cursor=self.db.list_methods("topic-retrieval",limit=1)["next_cursor"]
        with self.assertRaises(ValueError):self.db.list_methods("topic-evidence",cursor=cursor)
        with self.assertRaises(ValueError):self.db.list_methods("topic-retrieval",cursor=cursor,status="current")
        with self.assertRaises(ValueError):self.db.list_methods("topic-retrieval",cursor="garbage")
        with self.assertRaises(ValueError):self.db.get_method("method-snapshot-list",revision="0"*64)
        with closing(sqlite3.connect(self.index)) as con, con:con.execute("DELETE FROM records WHERE id='method-snapshot-list'")
        with self.assertRaises(ValueError):KnowledgeDB(self.corpus,self.index).list_methods("topic-retrieval")
        build(self.corpus,self.index)
        self.records[0]["description"]+=" Revised test snapshot."
        write_rows(self.corpus,self.records)
        with self.assertRaises(ValueError):KnowledgeDB(self.corpus,self.index)
        build(self.corpus,self.index)
        db=KnowledgeDB(self.corpus,self.index)
        with self.assertRaises(ValueError):db.list_methods("topic-retrieval",cursor=cursor)
        with self.assertRaises(ValueError):db.get_method("method-snapshot-list",revision=self.revision)

    def test_failed_import_keeps_index_and_missing_is_error(self):
        before=hashlib.sha256(self.index.read_bytes()).hexdigest()
        write_rows(self.corpus,self.records+[self.records[0]])
        with self.assertRaises(ValueError):build(self.corpus,self.index)
        self.assertEqual(hashlib.sha256(self.index.read_bytes()).hexdigest(),before)
        with self.assertRaises(ValueError):validate(self.corpus)
        self.corpus.write_bytes(CORPUS.read_bytes())
        self.index.unlink()
        with self.assertRaises(ValueError):KnowledgeDB(self.corpus,self.index)

    def test_cli_json_and_fail_closed(self):
        def cli(*args):
            return subprocess.run([sys.executable,str(HERE/"kb.py"),"--corpus",str(self.corpus),"--db",str(self.index),*args],capture_output=True,text=True,encoding="utf-8",timeout=10)
        r=cli("list-methods","topic-evidence","--limit","2")
        self.assertEqual(r.returncode,0)
        self.assertEqual(json.loads(r.stdout)["total"],5)
        e=cli("get-evidence","evidence-repeatmem-code","--revision",self.revision)
        self.assertEqual(e.returncode,0)
        self.assertEqual(json.loads(e.stdout)["revision"],self.revision)
        bad=cli("get-evidence","not-known")
        self.assertNotEqual(bad.returncode,0);self.assertFalse(bad.stdout.strip())

if __name__=="__main__":unittest.main()
