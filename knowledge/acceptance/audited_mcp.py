"""Acceptance-only stdio wrapper: log bounded, structured read operations.

No changes to the actual MCP server or corpus. Trace is local evidence, not
authenticated attestation. It does not capture arbitrary arguments, source
text, auth, or full client messages. Never use as a security boundary.
"""
import argparse
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from kb import KnowledgeDB
from mcp_server import Server, TOOLS, arguments, serve

class AuditedServer:
    def __init__(self, db, trace):
        self.server = Server(db)
        self.trace = trace

    def handle(self, message):
        started = time.perf_counter()
        response = self.server.handle(message)
        elapsed_ms = (time.perf_counter()-started)*1000
        if not isinstance(message, dict) or response is None:
            return response
        method = message.get("method")
        params = message.get("params") or {}
        if not isinstance(params, dict):
            return response
        result = response.get("result", {})
        if not isinstance(result, dict):
            return response
        if method == "initialize" and "error" not in response:
            event = {"event": "initialize", "protocol": result.get("protocolVersion")}
        elif method == "tools/list" and "error" not in response:
            event = {"event": "tools/list", "tools": [x["name"] for x in result.get("tools", [])]}
        elif method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or name not in TOOLS:
                event = {"event": "tools/call", "tool": "unknown", "error": True}
            else:
                try:
                    args = arguments(params.get("arguments", {}), TOOLS[name])
                except ValueError:
                    args = {}
                # Only acceptance-relevant request fields; omit search text and arbitrary values.
                fields = {"topic", "limit", "cursor", "revision", "method_ids", "scope", "status"}
                event = {"event": "tools/call", "tool": name, "args": {k: v for k,v in args.items() if k in fields},
                         "error": "error" in response or bool(result.get("isError"))}
                if event["error"] and result.get("content") == [{"type":"text","text":"Corpus revision changed; restart the query at the current revision"}]:
                    event["error_kind"]="revision"
                body = result.get("structuredContent")
                if isinstance(body, dict) and not event["error"]:
                    if name == "list_methods":
                        event["result"] = {k:body.get(k) for k in ("topic","coverage","total","returned","next_cursor","revision")}
                        event["result"]["method_ids"] = [x["id"] for x in body["items"]]
                    elif name == "project_evidence":
                        event["result"] = {"revision": body["revision"], "scope":body["scope"], "method_ids":[x["id"] for x in body["methods"]],
                            "paths":[dict(p,url=body["sources"][p["source_id"]]["url"]) for p in body["paths"]]}
        else:
            return response
        # New trace must be an explicit path outside the KB data; write-only auditor.
        event["server_ms"]=round(elapsed_ms,3)
        event["wire_response_bytes"]=len(json.dumps(response,ensure_ascii=True,allow_nan=False).encode("utf-8"))+1
        self.trace.write(json.dumps(event, ensure_ascii=False, allow_nan=False, separators=(",",":"))+"\n")
        self.trace.flush()
        return response

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--corpus",type=Path,required=True)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--trace",type=Path,required=True)
    a=p.parse_args()
    # Refuse overwrite even for existing logs; exclusive creation prevents
    # stale/append cross-run contamination and cannot overwrite corpus/index.
    db=KnowledgeDB(a.corpus, a.db)
    with a.trace.open("x",encoding="utf-8",newline="\n") as trace:
        serve(AuditedServer(db,trace),sys.stdin.buffer,sys.stdout)
if __name__=="__main__": main()
