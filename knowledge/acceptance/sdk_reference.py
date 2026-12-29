"""Actual MCP SDK wire reference, deliberately NOT an LLM test.

Writes only a new output directory; answer's semantic facts are derived by
the test driver from the explicit corpus claim fields, not a model.
"""
import argparse
import asyncio
import json
import hashlib
import time
from pathlib import Path
import sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from score import check_answer, check_trace, load, read_trace, ORACLE

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT))
from test_projection import sdk

async def run(out,corpus,db):
    gold=load(ORACLE)
    if hashlib.sha256(corpus.read_bytes()).hexdigest()!=gold["revision"]:
        raise ValueError("acceptance corpus is not pinned to the oracle; use the historical checkout")
    started=time.perf_counter()
    out.mkdir(parents=True,exist_ok=False)
    trace=out/"trace.jsonl"
    command=StdioServerParameters(command=sys.executable,args=[str(HERE/"audited_mcp.py"),"--corpus",str(corpus.resolve()),"--db",str(db.resolve()),"--trace",str(trace)])
    async with stdio_client(command) as (rr,ww):
      async with ClientSession(rr,ww) as session:
        init=await session.initialize()
        tools=await session.list_tools()
        assert sdk(init,"protocolVersion")=="2025-11-25"
        assert "project_evidence" in {t.name for t in tools.tools}
        top=await session.call_tool("list_topics",{})
        assert not sdk(top,"isError") and "topic-retrieval" in {t["id"] for t in sdk(top,"structuredContent")["items"]}
        ids=[];cursor=None;revision=None
        while True:
          args={"topic":"topic-retrieval","limit":2}
          if cursor is not None:args["cursor"]=cursor
          response=await session.call_tool("list_methods",args)
          assert not sdk(response,"isError")
          page=sdk(response,"structuredContent")
          if revision is None:revision=page["revision"]
          assert page["revision"]==revision
          ids+= [x["id"] for x in page["items"]]
          cursor=page["next_cursor"]
          if cursor is None:break
        assert len(ids)==page["total"]
        projected=await session.call_tool("project_evidence",{"method_ids":ids,"revision":revision})
        assert not sdk(projected,"isError")
        body=sdk(projected,"structuredContent")
        claims=body["claims"]
        repeat=claims["claim-repeatmem-code"]["text"]
        assert "min(top_k, len(baseline))" in repeat
        assert "an absent cache triggers extraction" in repeat
        assert "cache an empty named_entities result, which can be reused" in repeat
        assert "not a deterministic complete list API" in repeat
        stale=await session.call_tool("project_evidence",{"method_ids":[ids[0]],"revision":"0"*64})
        assert sdk(stale,"isError") and not sdk(stale,"structuredContent")
        answer=dict(revision=revision,coverage=page["coverage"],method_ids=ids,paths=[dict(p,url=body["sources"][p["source_id"]]["url"]) for p in body["paths"]],
                    repeatmem=dict(bounded_ranked_retrieval=True,missing_cache_triggers_extraction=True,failed_extraction_empty_can_be_reused=True,deterministic_complete_inventory=False,paper_claim_id="claim-repeatmem-paper",code_claim_id="claim-repeatmem-code"),
                    limits=dict(all_known_to_corpus_only=True,real_world_complete=False),stale_revision_rejected=bool(sdk(stale,"isError")))
    (out/"answer.json").write_text(json.dumps(answer,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    events=read_trace(trace)
    av=check_answer(answer,gold);tv=check_trace(events,gold)
    results={"arm":"SDK_REFERENCE_NOT_MODEL","answer":av,"trace":tv,"passed":av["passed"] and tv["passed"],"elapsed_ms":round((time.perf_counter()-started)*1000,3),"tool_response_wire_bytes":sum(x["wire_response_bytes"] for x in events if x["event"]=="tools/call"),"tool_calls":sum(x["event"]=="tools/call" for x in events)}
    (out/"score.json").write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(results));return 0 if results["passed"] else 1

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output",type=Path)
    ap.add_argument("--corpus",type=Path,default=ROOT/"corpus.jsonl")
    ap.add_argument("--db",type=Path,default=ROOT/"index.sqlite")
    a=ap.parse_args();sys.exit(asyncio.run(run(a.output,a.corpus,a.db)))
