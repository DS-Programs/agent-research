import os
import re
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from kb import KnowledgeDB, build

ROOT = Path(__file__).resolve().parent
PIN = "04ada2aa11a0cbbad3c7b1fa1a952d06c8a770d723ecb8008696e6fd668fe53c"
ALPHA_CORPUS = Path(os.environ.get("KB_ALPHA_CORPUS", ROOT/"fixtures"/"alpha-2026-12-23.jsonl"))
SIMPLE = {
    "cjk-alias": "Trigram Tokenizer",
    "contextual-retrieval": "Introducing Contextual Retrieval; Evaluation",
    "hybrid-rank": "Hybrid Search; Indexing",
    "ir-benchmark": "Abstract; evaluation setup",
    "postgres-text": "Parsing Queries; Ranking Search Results",
    "snapshot-list": "Repeatable Read Isolation Level",
}
METHODS = sorted("method-"+s for s in [*SIMPLE, "repeatmem"])
GOLD = {("method-"+s,"claim-"+s,"evidence-"+s,"source-"+s,loc,
         "arxiv-2104-08663" if s=="ir-benchmark" else "public-document-as-accessed-2026-12-23")
        for s,loc in SIMPLE.items()}
GOLD.update({
    ("method-repeatmem","claim-repeatmem-paper","evidence-repeatmem-paper","source-repeatmem-paper",
     "Sections 3.1–3.2, Appendix A.2","arxiv-2612-34253v1"),
    ("method-repeatmem","claim-repeatmem-code","evidence-repeatmem-code","source-repeatmem-code",
     "Pinned implementation: retrieval fusion and cache-loading paths; prior static review in research/2026-12-22-scope-and-version.md",
     "git-a6ad88ec50b136aae7d6ed665120b2012a7bd349"),
})
KEYS = "method_id claim_id evidence_id source_id locator source_revision".split()


def matches(output):
    paths = [tuple(row[k] for k in KEYS) for row in output["paths"]]
    return (output["revision"] == PIN and [x["id"] for x in output["methods"]] == METHODS
            and len(paths) == len(GOLD) and set(paths) == GOLD)

def sdk(value, name):
    """A field of an MCP SDK object: version 1 keeps the wire name (isError), version 2 uses is_error."""
    return getattr(value, name) if hasattr(value, name) else getattr(value, re.sub("([A-Z])", lambda m: "_" + m[1].lower(), name))


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"index.sqlite"
        self.corpus = ALPHA_CORPUS
        self.assertEqual(build(self.corpus,self.path)["revision"], PIN)
        self.db = KnowledgeDB(self.corpus,self.path,eager=False)

    def test_exact_cli_and_negative_oracle(self):
        out = json.loads(subprocess.check_output([sys.executable, str(ROOT/"kb.py"),
            "--db",str(self.path),"--corpus",str(self.corpus),"project-evidence","--revision",PIN,*reversed(METHODS)]))
        self.assertTrue(matches(out))
        self.assertEqual(out,self.db.project_evidence(METHODS,PIN))
        for suffix in ("paper","code"):
            cid="claim-repeatmem-"+suffix
            eid="evidence-repeatmem-"+suffix
            claim=self.db.get_claim(cid,PIN)
            self.assertTrue(claim["text"])
            self.assertIn("related_claim_ids",claim)
            self.assertEqual(out["claims"][cid],{k:v for k,v in claim.items() if k!="revision"})
            evidence=self.db.get_evidence(eid,PIN)
            self.assertEqual(out["evidence"][eid],{k:v for k,v in evidence.items() if k not in {"source","revision"}})
            source=out["sources"][evidence["source_id"]]
            self.assertEqual(source,evidence["source"])
            self.assertTrue(source["url"].startswith("https://"))
        self.assertIn("claim-repeatmem-paper",out["claims"]["claim-repeatmem-code"]["related_claim_ids"])
        for mode in ["omitted","duplicate","misbound","wrong-source","stale"]:
            bad = json.loads(json.dumps(out))
            if mode == "omitted": bad["paths"].pop()
            if mode == "duplicate": bad["paths"][-1]=bad["paths"][0]
            if mode == "misbound": bad["paths"][0]["claim_id"]="claim-misbound"
            if mode == "wrong-source": bad["paths"][0]["source_id"]="source-wrong"
            if mode == "stale": bad["revision"]="0"*64
            self.assertFalse(matches(bad),mode)

    def test_one_transaction_and_rejections(self):
        with self.db._open() as (conn, _):
            self.assertTrue(conn.in_transaction)
        with patch.object(self.db,"_open", wraps=self.db._open) as opened:
            self.assertTrue(matches(self.db.project_evidence(METHODS,PIN)))
            opened.assert_called_once_with(PIN)
        for bad in [[],[METHODS[0]]*2,METHODS*5]:
            with self.assertRaises(ValueError): self.db.project_evidence(bad,PIN)
        with self.assertRaises(ValueError): self.db.project_evidence(METHODS,"0"*64)
        with self.assertRaises(KeyError): self.db.project_evidence([*METHODS,"not-present"],PIN)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("DELETE FROM records WHERE id=?",("evidence-repeatmem-paper",))
        with self.assertRaisesRegex(ValueError,"index records"):
            self.db.project_evidence(METHODS,PIN)
