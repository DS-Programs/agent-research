"""Acceptance of additions from 2026-12-24; no model execution."""
import asyncio
import importlib.util
import sys
import sqlite3
import hashlib
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from kb import KnowledgeDB, build
from test_projection import sdk

ROOT = Path(__file__).resolve().parent
CORPUS = ROOT / "corpus.jsonl"
ALPHA = ROOT / "fixtures/alpha-2026-12-23.jsonl"
ALPHA_REV = "04ada2aa11a0cbbad3c7b1fa1a952d06c8a770d723ecb8008696e6fd668fe53c"
GROWTH_REV = "bb3ed04648d01d8b92bb5761d35269b6471814d6a22bd979f08b5edd5b26195f"
# Approved changes to the immutable alpha records in review #1.
REVIEWED_ALPHA_IDS = {
    "source-ir-benchmark", "claim-ir-benchmark", "evidence-ir-benchmark",
    "method-mcp-broker", "source-mcp-broker", "claim-mcp-broker", "evidence-mcp-broker",
    "claim-repeatmem-code", "evidence-repeatmem-code", "source-sakana-loop", "claim-sakana-loop", "evidence-sakana-loop",
}
EXPECTED_NEW_PATHS = {
    ("method-plasmod-dual-plane","claim-plasmod-paper","evidence-plasmod-paper","source-plasmod-paper"),
    ("method-plasmod-dual-plane","claim-plasmod-consistency","evidence-plasmod-consistency","source-plasmod-docs"),
    ("method-plasmod-dual-plane","claim-plasmod-latest","evidence-plasmod-latest","source-plasmod-assembler"),
    ("method-plasmod-dual-plane","claim-plasmod-latest","evidence-plasmod-cache","source-plasmod-docs"),
    ("method-plasmod-dual-plane","claim-plasmod-batch","evidence-plasmod-batch","source-plasmod-batch"),
    ("method-evidence-oracle-eval","claim-evidence-oracle-eval","evidence-evidence-oracle-eval","source-evidence-oracle-eval"),
    ("method-retained-snapshot-refs","claim-retained-snapshot-refs","evidence-retained-snapshot-refs","source-retained-snapshot-refs"),
    ("method-prov-invalidation-order","claim-prov-invalidation-order","evidence-prov-invalidation-order","source-prov-invalidation-order")
}
KEYS = ["method_id","claim_id","evidence_id","source_id"]

def records(p):
    return {x["id"]: x for x in (json.loads(l) for l in p.read_text(encoding="utf-8").splitlines())}

class GrowthAcceptance(unittest.TestCase):
    def test_expanded_corpus_paths_and_no_regression(self):
        before, current = records(ALPHA), records(CORPUS)
        self.assertEqual(hashlib.sha256(ALPHA.read_bytes()).hexdigest(), ALPHA_REV)
        # New revisions may add data; this test preserves the initial additions
        # without claiming their future corpus must never grow.
        self.assertTrue(set(before) <= set(current))
        expected = {"method":22,"claim":26,"evidence":27,"source":26,"topic":4}
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"index.sqlite"
            rev=build(CORPUS,p)["revision"]
            db=KnowledgeDB(CORPUS,p)
            if rev == GROWTH_REV:
                self.assertEqual(db.info()["counts"],expected)
                self.assertEqual(len(current),105)
                self.assertEqual({k for k,v in before.items() if current[k] != v}, REVIEWED_ALPHA_IDS)
            paths=[]
            matched_methods=[]
            for topic in sorted(k for k,v in current.items() if v["record_type"]=="topic"):
                ids=[]; cursor=None
                while True:
                    page=db.list_methods(topic,limit=2,cursor=cursor)
                    self.assertEqual(page["revision"],rev)
                    self.assertEqual(page["coverage"],current[topic]["coverage"])
                    ids.extend(x["id"] for x in page["items"])
                    cursor=page["next_cursor"]
                    if cursor is None: break
                self.assertEqual(ids,sorted(k for k,v in current.items() if v["record_type"]=="method" and v["topic_id"]==topic))
                matched_methods.extend(ids)
                for start in range(0,len(ids),3):
                    group=ids[start:start+3]
                    batch=db.project_evidence(group,rev)
                    self.assertEqual(batch["revision"],rev)
                    self.assertEqual(sorted(x["id"] for x in batch["methods"]),group)
                    for row in batch["paths"]:
                        m,c,e,s=[row[k] for k in KEYS]
                        self.assertEqual(batch["claims"][c],current[c])
                        self.assertEqual(batch["evidence"][e],current[e])
                        self.assertEqual(batch["sources"][s],current[s])
                        self.assertEqual(current[c]["method_id"],m)
                        self.assertEqual(current[e]["claim_id"],c)
                        self.assertEqual(current[e]["source_id"],s)
                        self.assertEqual(row["locator"],current[e]["locator"])
                        self.assertEqual(row["source_revision"],current[s]["revision"])
                        paths.append((m,c,e,s))
            self.assertEqual(len(matched_methods),len(set(matched_methods)))
            self.assertEqual(len(paths),len(set(paths)))
            full_truth={(m,c,e,current[e]["source_id"]) for m in matched_methods
                        for c in current[m]["claim_ids"] for e in current[c]["evidence_ids"]}
            self.assertEqual(set(paths),full_truth)
            self.assertTrue(EXPECTED_NEW_PATHS <= set(paths))
            # Pinned upstream source and known source limitations.
            pls=db.project_evidence(["method-plasmod-dual-plane"],rev)
            self.assertIn("LatestVersion",pls["claims"]["claim-plasmod-latest"]["text"])
            self.assertIn("warm-segment",pls["claims"]["claim-plasmod-batch"]["text"])
            self.assertIn("https://github.com/CodeSoul-co/Plasmod/blob/459d2f6c5f58286faa7e457de0c5a92ab326e55d/",pls["sources"]["source-plasmod-assembler"]["url"])
            with self.assertRaises(ValueError): db.project_evidence(["method-repeatmem"],ALPHA_REV)
            # A historical corpus can still be rebuilt separately and returns the same pinned revision.
            old=Path(d)/"old.sqlite"
            self.assertEqual(build(ALPHA,old)["revision"],ALPHA_REV)
            self.assertEqual(KnowledgeDB(ALPHA,old).project_evidence(["method-repeatmem"],ALPHA_REV)["revision"],ALPHA_REV)
            print(f"Expanded data: {len(matched_methods)} methods, {len(paths)} exact paths; independent added-path oracle={len(EXPECTED_NEW_PATHS)}")
    def test_reviewed_corpus_evidence_and_pins(self):
        current = records(CORPUS)
        for row in current.values():
            if row["record_type"] == "claim" and row["status"] == "supported":
                self.assertIn("supports", {current[e]["polarity"] for e in row["evidence_ids"]}, row["id"])
        for eid in ("evidence-repeatmem-code", "evidence-plasmod-consistency",
                    "evidence-plasmod-latest", "evidence-plasmod-cache", "evidence-plasmod-batch"):
            self.assertEqual(current[eid]["polarity"], "supports")
        self.assertEqual(current["source-ir-benchmark"]["url"], "https://arxiv.org/abs/2104.08663v4")
        self.assertEqual(current["source-ir-benchmark"]["revision"], "arxiv-2104-08663v4")
        self.assertEqual(current["claim-ir-benchmark"]["version"], "arxiv-2104-08663v4")
        self.assertIn("a30709fdac939d8bdf5f2c64cfb6f486c81b7141", current["source-sakana-loop"]["revision"])
        self.assertIn("a30709fdac939d8bdf5f2c64cfb6f486c81b7141", current["source-sakana-loop"]["url"])
        self.assertEqual(current["claim-sakana-loop"]["version"], "git-a30709fdac939d8bdf5f2c64cfb6f486c81b7141")
        self.assertIn("sdk/go/README.md", current["evidence-sakana-loop"]["locator"])
        self.assertIn("an absent cache triggers extraction", current["claim-repeatmem-code"]["text"])
        self.assertIn("Model-call failure or exhausted extraction-schema retries", current["claim-repeatmem-code"]["text"])
        self.assertNotIn("missing cache may appear empty", current["claim-repeatmem-code"]["text"])
        self.assertIn("319-338,552", current["evidence-repeatmem-code"]["locator"])

        self.assertTrue(current["evidence-mcp-broker"]["locator"].startswith("Data Types > Tool"))
        self.assertIn("must treat these as untrusted", current["claim-mcp-broker"]["text"])

    def test_projection_output_bound_and_same_count_corruption(self):
        with tempfile.TemporaryDirectory() as d:
            corpus=Path(d)/"corpus.jsonl"; index=Path(d)/"index.sqlite"
            raw=records(ALPHA)
            raw["claim-repeatmem-code"]["text"]="large evidence claim " * 3000
            corpus.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in raw.values()),encoding="utf-8")
            revision=build(corpus,index)["revision"];db=KnowledgeDB(corpus,index)
            # Single method exceeding cap is an explicit error; single getters remain available.
            with self.assertRaisesRegex(ValueError,"projection output cap"):
                db.project_evidence(["method-repeatmem"],revision)
            self.assertEqual(db.get_claim("claim-repeatmem-code",revision)["text"],raw["claim-repeatmem-code"]["text"])
            with closing(sqlite3.connect(index)) as conn, conn:
                row=conn.execute("SELECT body FROM records WHERE id=?",("evidence-repeatmem-paper",)).fetchone()[0]
                item=json.loads(row);item["source_id"]="source-repeatmem-code"
                conn.execute("UPDATE records SET body=? WHERE id=?",(json.dumps(item),"evidence-repeatmem-paper"))
            with self.assertRaisesRegex(ValueError,"index records"):
                db.project_evidence(["method-repeatmem"],revision)

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "optional official Python MCP SDK not installed")
    def test_expanded_real_mcp(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        async def run():
            with tempfile.TemporaryDirectory() as d:
                index=Path(d)/"index.sqlite"
                rev=build(CORPUS,index)["revision"]
                db=KnowledgeDB(CORPUS,index)
                params=StdioServerParameters(command=sys.executable,args=[
                    str(ROOT/"mcp_server.py"),"--corpus",str(CORPUS),"--db",str(index)])
                async with stdio_client(params) as (read,write):
                    async with ClientSession(read,write) as s:
                        self.assertEqual(sdk(await s.initialize(),"protocolVersion"),"2025-11-25")
                        ids=["method-plasmod-dual-plane","method-evidence-oracle-eval","method-retained-snapshot-refs","method-prov-invalidation-order"]
                        result=await s.call_tool("project_evidence",{"method_ids":ids,"revision":rev})
                        self.assertFalse(sdk(result,"isError"))
                        out=sdk(result,"structuredContent")
                        self.assertEqual(out,db.project_evidence(ids,rev))
                        self.assertEqual({tuple(x[k] for k in KEYS) for x in out["paths"]},EXPECTED_NEW_PATHS)
                        stale=await s.call_tool("project_evidence",{"method_ids":ids,"revision":ALPHA_REV})
                        self.assertTrue(sdk(stale,"isError"))
        asyncio.run(run())

if __name__=="__main__":unittest.main()
