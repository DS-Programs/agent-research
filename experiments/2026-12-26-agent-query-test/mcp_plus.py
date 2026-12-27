#!/usr/bin/env python3
"""The knowledge MCP server with the gaps from the first round filled. For this experiment only.

Same corpus, index and stdio protocol. Three changes:
  list_methods   compact rows (id, title, aliases, status) unless detail is "full"
  list_claims    new: filter claims by topic, status or source, compact rows
  search         also covers claims, evidence and the longer notes; get_note reads a note
"""
import re, sys
from pathlib import Path

args = sys.argv[1:]
know, notes_dir = Path(args[args.index("--knowledge") + 1]), Path(args[args.index("--notes") + 1])
for flag in ("--knowledge", "--notes"):
    i = args.index(flag); del args[i:i + 2]
sys.path.insert(0, str(know)); sys.argv[1:] = args
import json, kb, mcp_server as srv

S, I = srv.string, srv.integer
NOTES = {p.stem: p.read_text() for p in sorted(notes_dir.glob("*.md"))}


class Plus(kb.KnowledgeDB):
    def _all(self, kind):
        with self._open() as (conn, rev):
            return self._rows(conn, kind), rev

    def list_methods(self, topic, limit=20, cursor=None, scope=None, status=None, detail="compact"):
        page = super().list_methods(topic, limit, cursor, scope, status)
        if detail == "compact":
            page["items"] = [{k: m[k] for k in ("id", "title", "aliases", "status")} for m in page["items"]]
        return page

    def list_claims(self, topic=None, status=None, source_id=None, limit=100, offset=0):
        claims, rev = self._all("claim")
        methods = {m["id"]: m["topic_id"] for m in self._all("method")[0]}
        cited = {e["claim_id"] for e in self._all("evidence")[0] if e["source_id"] == source_id}
        rows = [{"id": c["id"], "method_id": c["method_id"], "status": c["status"]} for c in claims
                if (topic is None or methods[c["method_id"]] == topic) and (status is None or c["status"] == status)
                and (source_id is None or c["id"] in cited)]
        return {"items": rows[offset:offset + limit], "total": len(rows), "offset": offset, "revision": rev}

    def search(self, query, kind=None, limit=10):
        words = [w for w in re.findall(r"[^\W_]+", kb._normal(query)) if len(w) > 1 or not w.isascii()]
        hits, rev = [], None
        for k in ("method", "claim", "evidence", "note"):
            if kind not in (None, k):
                continue
            rows = [{"id": n, "text": t} for n, t in NOTES.items()] if k == "note" else self._all(k)[0]
            for r in rows:
                text = kb._normal(json.dumps(r, ensure_ascii=False))
                n = sum(w in text for w in words)
                if n:
                    at = min(text.find(w) for w in words if w in text)
                    hits.append((-n, k, r["id"], text[max(0, at - 60):at + 140]))
        hits.sort()
        return {"items": [{"kind": k, "id": i, "words_matched": -n, "snippet": s} for n, k, i, s in hits[:limit]],
                "total": len(hits), "words": words, "revision": self.info()["revision"],
                "covers": "methods, claims, evidence and notes; zero hits means none of the words occur"}

    def get_note(self, id):
        if id not in NOTES:
            raise ValueError("unknown note; known: " + ", ".join(NOTES))
        return {"id": id, "text": NOTES[id]}


T = srv.TOOLS
d, f, r = T["list_methods"]
T["list_methods"] = (d + " Compact rows unless detail is \"full\".", {**f, "detail": {**S(), "enum": ["compact", "full"]}}, r)
T["list_claims"] = ("List claims, filtered by topic, status or cited source. Complete, not ranked.", {
    "topic": S(), "status": {**S(), "enum": ["supported", "author_reported", "uncertain", "superseded", "contradicted"]},
    "source_id": S(), "limit": I(500), "offset": {"type": "integer", "minimum": 0, "maximum": 100000}}, [])
T["search"] = ("Word search over methods, claims, evidence and longer notes, best match first.", {
    "query": S(1024), "kind": {**S(), "enum": ["method", "claim", "evidence", "note"]}, "limit": I(100)}, ["query"])
T["get_note"] = ("Read one longer research note.", {"id": S()}, ["id"])
srv.KnowledgeDB = Plus
srv.main()
