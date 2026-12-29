"""Optional real MCP Python SDK integration; standard server has no SDK dependency."""
import asyncio
import importlib.util
import importlib.metadata
import json
import sys
import tempfile
import unittest
from pathlib import Path
from kb import build, KnowledgeDB
from test_kb import GOLD, CORPUS
from test_projection import METHODS, matches, sdk

ROOT=Path(__file__).resolve().parent

@unittest.skipUnless(importlib.util.find_spec("mcp"), "optional official Python MCP SDK not installed")
class SDKIntegration(unittest.TestCase):
    def test_official_stdio_client(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        async def run():
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"kb.sqlite"
                corpus=CORPUS; rev=build(corpus,p)["revision"]
                db=KnowledgeDB(corpus,p)
                server=StdioServerParameters(command=sys.executable,
                    args=[str(ROOT/"mcp_server.py"),"--corpus",str(corpus),"--db",str(p)])
                async with stdio_client(server) as (read,write):
                    async with ClientSession(read,write) as s:
                        init=await s.initialize()
                        self.assertEqual(sdk(init,"protocolVersion"),"2025-11-25")
                        tools=(await s.list_tools()).tools
                        self.assertEqual({t.name for t in tools},{"info","list_topics","list_methods","search","get_method","get_claim","get_evidence","project_evidence","list_claims","search_records"})
                        self.assertTrue(all(sdk(t.annotations,"readOnlyHint") for t in tools))
                        async def call(name,args):
                            r=await s.call_tool(name,args)
                            self.assertFalse(sdk(r,"isError"))
                            return sdk(r,"structuredContent")
                        self.assertEqual(await call("info",{}),db.info())
                        for topic,expected in GOLD.items():
                            cursor=None;found=set()
                            while True:
                                args={"topic":topic,"limit":2}
                                if cursor:args["cursor"]=cursor
                                r=await call("list_methods",args)
                                found.update(m["id"] for m in r["items"])
                                cursor=r["next_cursor"]
                                if not cursor:break
                            self.assertEqual(found,expected)
                        for tool,id_ in [("get_method","method-repeatmem"),("get_claim","claim-repeatmem-code"),("get_evidence","evidence-repeatmem-code")]:
                            self.assertEqual(await call(tool,{"id":id_,"revision":rev}),getattr(db,tool)(id_,revision=rev))
                            bad=await s.call_tool(tool,{"id":id_,"revision":"0"*64})
                            self.assertTrue(sdk(bad,"isError"))
                        self.assertEqual(await call("search",{"query":"別名","limit":1}),db.search("別名",limit=1))
                        claims=await call("list_claims",{"status":"author_reported"})
                        self.assertEqual(claims,db.list_claims(status="author_reported"))
                        self.assertEqual(await call("search_records",{"query":"LatestVersion"}),db.search_records("LatestVersion"))
                        self.assertTrue(sdk(await s.call_tool("list_claims",{"topic":"topic-missing"}),"isError"))
                        self.assertTrue(matches(await call("project_evidence",{"method_ids":METHODS,"revision":rev})))
                        self.assertTrue(sdk(await s.call_tool("project_evidence",{"method_ids":METHODS,"revision":"0"*64}),"isError"))
            print("Official MCP SDK",importlib.metadata.version("mcp"),"real index, all topic pages and pinned getters verified")
        asyncio.run(run())

if __name__=="__main__":unittest.main()
