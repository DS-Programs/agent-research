"""Read-only MCP 2025-11-25 stdio adapter for the local knowledge index."""
import argparse
import json
from pathlib import Path
import re
import sys

from kb import (CLAIM_STATUS, DETAIL, KINDS, KnowledgeDB, NOT_SEARCHED, STATUS, CorpusReadError, CursorError, IndexIntegrityError,
                ProjectionLimitError, RevisionError)

VERSION = "2025-11-25"
MAX_FRAME = 65536
HERE = Path(__file__).resolve().parent


def string(max_length=256):
    return {"type": "string", "minLength": 1, "maxLength": max_length}


def integer(limit):
    return {"type": "integer", "minimum": 1, "maximum": limit}


REVISION = {"type": "string", "minLength": 64, "maxLength": 64, "pattern": "^[0-9a-f]{64}$"}


TOOLS = {
    "list_topics": ("List knowledge topics.", {}, []),
    "list_methods": ("List methods for a topic with bounded pagination. Rows hold every field by default; "
                     "detail=compact returns only id, title, aliases and status.", {
        "topic": string(), "limit": integer(100), "cursor": string(2048),
        "scope": string(), "status": {**string(), "enum": sorted(STATUS)},
        "detail": {**string(), "enum": sorted(DETAIL)}}, ["topic"]),
    "list_claims": ("Complete list of claims, filtered by topic, status or cited source, with bounded pagination. "
                    "Compact rows: id, method_id and status.", {
        "topic": string(), "status": {**string(), "enum": sorted(CLAIM_STATUS)}, "source_id": string(),
        "limit": integer(100), "cursor": string(2048)}, []),
    "search": ("Lexical search over method records only (not claims, evidence or sources). "
               "Zero hits does not mean the knowledge base lacks the term; use search_records for that.", {
        "query": string(1024), "topic": string(), "limit": integer(100)}, ["query"]),
    "search_records": ("Literal word search over the text of topics, methods, claims, evidence and sources, within the "
                       "given topic and kind. Compact hits with a snippet. Zero hits means only that no searched text in "
                       "that selection holds any of the words, ignoring case and character width. It does not mean that "
                       "the knowledge base lacks the subject: try other wording or drop the filters. Not searched: "
                       + ", ".join(NOT_SEARCHED) + " and references to other records (*_id, *_ids). To select by those, "
                       "use list_claims (status, source_id) or list_methods (status).", {
        "query": string(1024), "topic": string(), "kind": {**string(), "enum": list(KINDS)},
        "limit": integer(100)}, ["query"]),
    "get_method": ("Read a method by ID.", {"id": string(), "revision": REVISION}, ["id"]),
    "get_evidence": ("Read evidence by ID.", {"id": string(), "revision": REVISION}, ["id"]),
    "get_claim": ("Read a claim by ID.", {"id": string(), "revision": REVISION}, ["id"]),
    "project_evidence": ("Exact compact evidence paths for supplied methods at a pinned revision.",
        {"method_ids": {"type": "array", "items": string(), "minItems": 1, "maxItems": 32, "uniqueItems": True},
         "revision": REVISION}, ["method_ids", "revision"]),
    "info": ("Read metadata about the active index.", {}, []),
}


def definition(name, spec):
    desc, fields, required = spec
    return {
        "name": name, "description": desc,
        "inputSchema": {"type": "object", "properties": fields,
                        "required": required, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    }


def arguments(value, spec):
    _, schema, required = spec
    if not isinstance(value, dict):
        raise ValueError("arguments must be an object")
    missing = sorted(set(required) - value.keys())
    if missing:
        raise ValueError("Missing required argument(s): " + ", ".join(missing))
    if set(value) - schema.keys():
        # Don't echo arbitrary user-supplied argument names or values.
        raise ValueError("Unexpected tool argument; allowed arguments: " + (", ".join(sorted(schema)) or "none"))
    for key, val in value.items():
        rule = schema[key]
        if rule["type"] == "string":
            if "pattern" in rule and (not isinstance(val, str) or not re.fullmatch(rule["pattern"], val)):
                raise ValueError(f"{key} must be a 64-character lowercase hexadecimal digest")
            if not isinstance(val, str) or not val.strip() or not rule["minLength"] <= len(val) <= rule["maxLength"]:
                raise ValueError(f"{key} must be a non-blank string of {rule['minLength']}–{rule['maxLength']} characters")
            if "enum" in rule and val not in rule["enum"]:
                raise ValueError(f"{key} must be one of: {', '.join(rule['enum'])}")
        elif rule["type"] == "array":
            if not isinstance(val, list) or not rule["minItems"] <= len(val) <= rule["maxItems"]:
                raise ValueError(f"{key} must be an array of {rule['minItems']}–{rule['maxItems']} items")
            item = rule["items"]
            if not all(isinstance(x, str) and x.strip() and item["minLength"] <= len(x) <= item["maxLength"] for x in val):
                raise ValueError(f"{key} items must be non-blank strings of {item['minLength']}–{item['maxLength']} characters")
            if rule.get("uniqueItems") and len(set(val)) != len(val):
                raise ValueError(f"{key} items must be distinct")
        elif type(val) is not int or not rule["minimum"] <= val <= rule["maximum"]:
            raise ValueError(f"{key} must be an integer between {rule['minimum']} and {rule['maximum']}")
    return value


def result(id_, payload):
    return {"jsonrpc": "2.0", "id": id_, "result": payload}


def error(id_, code, message):
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def tool_result(obj=None, failure=None):
    if failure is not None:
        return {"content": [{"type": "text", "text": failure}], "isError": True}
    return {"structuredContent": obj, "content": [
        {"type": "text", "text": json.dumps(obj, ensure_ascii=True, allow_nan=False)}
    ], "isError": False}


class Server:
    def __init__(self, db):
        self.db = db
        self.state = "new"

    def handle(self, message):
        if not isinstance(message, dict):
            return error(None, -32600, "Invalid Request")
        has_id = "id" in message
        id_ = message.get("id")
        if has_id and type(id_) not in (str, int):
            return error(None, -32600, "Invalid Request")
        method = message.get("method")
        if message.get("jsonrpc") != "2.0" or not isinstance(method, str):
            return error(id_, -32600, "Invalid Request") if has_id or not method else None
        if "params" in message and not isinstance(message["params"], dict):
            return error(id_, -32602, "Invalid params") if has_id else None
        params = message.get("params", {})
        if "_meta" in params:
            if not isinstance(params["_meta"], dict):
                return error(id_, -32602, "Invalid metadata") if has_id else None
            # Protocol metadata, never forwarded to the database or model.
            params = {key: val for key, val in params.items() if key != "_meta"}
        if not has_id:
            if method == "notifications/initialized" and self.state == "negotiated":
                self.state = "ready"
            return None
        if method == "ping":
            return result(id_, {}) if not params else error(id_, -32602, "Invalid params")
        if method == "initialize":
            if self.state != "new":
                return error(id_, -32600, "Already initialized")
            client = params.get("clientInfo")
            if (not isinstance(params.get("protocolVersion"), str)
                    or not isinstance(params.get("capabilities"), dict)
                    or not isinstance(client, dict)
                    or not all(isinstance(client.get(k), str) and client[k]
                               for k in ("name", "version"))):
                return error(id_, -32602, "Invalid initialize params")
            self.state = "negotiated"
            return result(id_, {"protocolVersion": VERSION, "capabilities": {"tools": {}},
                                "serverInfo": {"name": "shared-knowledge", "version": "0.1.0"}})
        if self.state != "ready":
            return error(id_, -32002, "Server not initialized")
        if method == "tools/list":
            if params:
                return error(id_, -32602, "Unexpected list params")
            return result(id_, {"tools": [definition(k, v) for k, v in TOOLS.items()]})
        if method != "tools/call":
            return error(id_, -32601, "Method not found")
        tool = params.get("name")
        if (set(params) - {"name", "arguments"} or not isinstance(tool, str) or tool not in TOOLS
                or ("arguments" in params and not isinstance(params["arguments"], dict))):
            # A malformed CallToolRequest (as distinct from bad tool input values) is a protocol error.
            return error(id_, -32602, "Unknown tool or invalid parameters")
        try:
            args = arguments(params.get("arguments", {}), TOOLS[tool])
        except ValueError as exc:
            return result(id_, tool_result(failure=str(exc)))
        try:
            obj = getattr(self.db, tool)(**args)
            if not isinstance(obj, dict):
                raise TypeError("expected object")
            return result(id_, tool_result(obj))
        except KeyError:
            return result(id_, tool_result(failure="Unknown knowledge record"))
        # Emit bounded actionable categories, never arbitrary file paths or source text.
        except RevisionError:
            return result(id_, tool_result(failure="Corpus revision changed; restart the query at the current revision"))
        except CursorError:
            return result(id_, tool_result(failure="Invalid or stale cursor; restart pagination with the same topic and filters"))
        except IndexIntegrityError:
            return result(id_, tool_result(failure="Index unavailable, stale or inconsistent; rebuild with kb.py build and restart"))
        except CorpusReadError:
            return result(id_, tool_result(failure="Corpus unavailable or unreadable; restore a readable corpus before rebuilding"))
        except ProjectionLimitError:
            return result(id_, tool_result(failure="Projection exceeds its claim, evidence or output cap; reduce the method batch and retry, or use individual claim/evidence getters if one method alone exceeds the cap"))
        except ValueError:
            return result(id_, tool_result(failure="Invalid knowledge query argument"))
        except Exception:
            return error(id_, -32603, "Knowledge index request failed")


def no_duplicate_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON key")
        value[key] = item
    return value


def reject_constant(_):
    raise ValueError("non-finite JSON value")


def serve(server, inp, out):
    while line := inp.readline(MAX_FRAME + 1):
        if len(line) > MAX_FRAME:
            while not line.endswith(b"\n"):
                line = inp.readline(MAX_FRAME + 1)
                if not line:
                    break
            response = error(None, -32700, "JSON frame too large")
        else:
            try:
                message = json.loads(line.decode("utf-8"), object_pairs_hook=no_duplicate_keys,
                                     parse_constant=reject_constant)
                response = server.handle(message)
            except (ValueError, RecursionError):
                response = error(None, -32700, "Parse error")
        if response is not None:
            print(json.dumps(response, ensure_ascii=True, allow_nan=False), file=out, flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--corpus", type=Path, default=HERE / "corpus.jsonl")
    ap.add_argument("--db", type=Path, default=HERE / "index.sqlite")
    args = ap.parse_args()
    try:
        db = KnowledgeDB(args.corpus, args.db)
    except Exception:
        ap.exit(1, "Could not open a current validated knowledge index.\n")
    serve(Server(db), sys.stdin.buffer, sys.stdout)


if __name__ == "__main__":
    main()
