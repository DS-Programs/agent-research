"""Regression for the pinned acceptance oracle and independent scoring."""
import copy
import json
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from acceptance.score import check_answer, check_trace, load, read_trace, ORACLE

HERE=Path(__file__).resolve().parent/"acceptance"
class AcceptanceScoreTest(unittest.TestCase):
    def setUp(self):
        self.gold=load(ORACLE)
        self.answer=load(HERE/"reference-sdk/answer.json")
        self.trace=read_trace(HERE/"reference-sdk/trace.jsonl")
    def test_reference(self):
        self.assertEqual(len(self.gold["method_ids"]),8)
        self.assertEqual(len(self.gold["paths"]),9)
        self.assertTrue(check_answer(self.answer,self.gold)["passed"])
        self.assertTrue(check_trace(self.trace,self.gold)["passed"])
    def test_answer_negative_mutations(self):
        mutants=[]
        x=copy.deepcopy(self.answer);x["paths"].pop();mutants.append(("omission",x))
        x=copy.deepcopy(self.answer);x["paths"].append(copy.deepcopy(x["paths"][0]));mutants.append(("duplicate",x))
        x=copy.deepcopy(self.answer);x["paths"][0]["source_id"]="source-repeatmem-code";mutants.append(("wrong source",x))
        x=copy.deepcopy(self.answer);x["paths"][0]["locator"]="invented";mutants.append(("invented locus",x))
        x=copy.deepcopy(self.answer);x["paths"][0]["source_revision"]="old";mutants.append(("wrong source revision",x))
        x=copy.deepcopy(self.answer);x["paths"][0]["url"]="https://example.com";mutants.append(("wrong URL",x))
        x=copy.deepcopy(self.answer);x["method_ids"].pop();mutants.append(("missing method",x))
        x=copy.deepcopy(self.answer);x["method_ids"]={i:1 for i in x["method_ids"]};mutants.append(("not list",x))
        x=copy.deepcopy(self.answer);x["revision"]="0"*64;mutants.append(("stale",x))
        x=copy.deepcopy(self.answer);x["repeatmem"]["missing_cache_triggers_extraction"]=False;mutants.append(("semantic",x))
        x=copy.deepcopy(self.answer);x["repeatmem"]["missing_cache_triggers_extraction"]=1;mutants.append(("bool type",x))
        x=copy.deepcopy(self.answer);x["limits"]["real_world_complete"]=True;mutants.append(("false complete",x))
        for name,value in mutants:
            with self.subTest(name=name):self.assertFalse(check_answer(value,self.gold)["passed"])
    def test_launcher_preview_no_execution(self):
        # Positives always use the historical fixture, independent of live growth.
        from kb import build
        corpus=HERE.parent/"fixtures/corpus-2026-12-25.jsonl"
        self.assertEqual(hashlib.sha256(corpus.read_bytes()).hexdigest(),self.gold["revision"])
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d).resolve()  # the launcher prints resolved paths; macOS and Windows hand out temporary folders under another name
            db=folder/"idx.sqlite";dest=folder/"never-created"
            self.assertEqual(build(corpus,db)["revision"],self.gold["revision"])
            for arm,prompt in (("guided","task.md"),("unguided","task-unguided.md")):
                with self.subTest(arm=arm):
                    r=subprocess.run([sys.executable,str(HERE/"run_codex.py"),str(dest),"--arm",arm,"--corpus",str(corpus),"--db",str(db)],capture_output=True,text=True)
                    self.assertEqual(r.returncode,0,r.stderr)
                    plan=json.loads(r.stdout)
                    self.assertIs(plan["will_execute"],False)
                    args=plan["argument_vector"]
                    self.assertEqual(args[args.index("--sandbox")+1],"read-only")
                    self.assertEqual(args[args.index("-a")+1],"never")
                    self.assertIn("--ephemeral",args)
                    self.assertIn("--ignore-user-config",args)
                    self.assertNotIn("--dangerously-bypass-approvals-and-sandbox",args)
                    self.assertNotIn("--trust",args)
                    mcp_args=next(v for v in args if v.startswith("mcp_servers.shared_knowledge.args=")).split("=",1)[1]
                    self.assertEqual(json.loads(mcp_args),[str(HERE/"audited_mcp.py"),"--corpus",str(corpus),"--db",str(db),"--trace",str(dest/"trace.jsonl")])
                    self.assertEqual(plan["prompt"],str(HERE/prompt))
                    self.assertFalse(dest.exists())
    def test_launcher_rejects_other_revision(self):
        from kb import build
        corpus=HERE.parent/"corpus.jsonl"
        self.assertNotEqual(hashlib.sha256(corpus.read_bytes()).hexdigest(),self.gold["revision"])
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"idx.sqlite";dest=Path(d)/"never-created"
            build(corpus,db)
            r=subprocess.run([sys.executable,str(HERE/"run_codex.py"),str(dest),"--corpus",str(corpus),"--db",str(db)],capture_output=True,text=True)
            self.assertNotEqual(r.returncode,0)
            self.assertIn("does not match pinned oracle",r.stderr)
            self.assertFalse(dest.exists())
    def test_trace_negative_mutations(self):
        pages=[i for i,x in enumerate(self.trace) if x.get("tool")=="list_methods"]
        project=next(i for i,x in enumerate(self.trace) if x.get("tool")=="project_evidence" and not x.get("error"))
        stale=next(i for i,x in enumerate(self.trace) if x.get("tool")=="project_evidence" and x.get("error"))
        mutants=[("missing trace",[])]
        x=copy.deepcopy(self.trace);x.pop(pages[1]);mutants.append(("skip page",x))
        x=copy.deepcopy(self.trace);x[pages[1]]["args"]["cursor"]="incorrect";mutants.append(("cursor",x))
        x=copy.deepcopy(self.trace);x[pages[0]]["result"]["coverage"]="complete";mutants.append(("coverage",x))
        x=copy.deepcopy(self.trace);x[project]["result"]["paths"].pop();mutants.append(("projection missing",x))
        x=copy.deepcopy(self.trace);x[project]["result"]["revision"]="0"*64;mutants.append(("projection revision",x))
        x=copy.deepcopy(self.trace);x.pop(stale);mutants.append(("no stale test",x))
        x=copy.deepcopy(self.trace);x[stale]["error_kind"]="not_revision";mutants.append(("wrong error kind",x))
        x=copy.deepcopy(self.trace);x[project],x[pages[0]]=x[pages[0]],x[project];mutants.append(("wrong order",x))
        for name,value in mutants:
            with self.subTest(name=name):self.assertFalse(check_trace(value,self.gold)["passed"])
if __name__=="__main__":unittest.main()
