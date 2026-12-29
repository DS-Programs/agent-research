"""T2 for mem0ai 2.2.1 with infer=False (no model) and a stand-in embedder. Usage: t2_mem0.py FIXDIR WORKDIR"""
import glob, hashlib, json, os, shutil, sys
fx, work = sys.argv[1:3]
shutil.rmtree(work, ignore_errors=True); os.makedirs(work)
os.environ.update(MEM0_TELEMETRY="False", MEM0_DIR=work + "/home", HOME=work)
from mem0 import Memory


class Stub:
    config = type("C", (), {"embedding_dims": 16})()
    def embed(self, text, *a, **k): return [b / 255 for b in hashlib.sha256(text.encode()).digest()[:16]]
    def embed_batch(self, texts, *a, **k): return [self.embed(t) for t in texts]


m = Memory.from_config({"history_db_path": work + "/history.db",
                        "vector_store": {"provider": "qdrant", "config": {"path": work + "/qdrant", "embedding_model_dims": 16, "on_disk": True}},
                        "embedder": {"provider": "openai", "config": {"api_key": "not-a-key"}}, "llm": {"provider": "openai", "config": {"api_key": "not-a-key"}}})
m.embedding_model = Stub()
rows = [e for e in map(json.loads, open(fx + "/events.jsonl")) if "CANARY-" in e["text"]]
ids = [m.add(e["text"], user_id="u", infer=False)["results"][0]["id"] for e in rows]
print("stored", len(ids), "listed", len(m.get_all(filters={"user_id": "u"})["results"]))
for i in ids: m.delete(i)
print("after delete, listed", len(m.get_all(filters={"user_id": "u"})["results"]))
print("history rows still holding the text", sum("CANARY-" in json.dumps(m.history(i), default=str) for i in ids))
m.close() if hasattr(m, "close") else None
print({os.path.relpath(p, work): n for p in glob.glob(work + "/**", recursive=True) if os.path.isfile(p) and (n := open(p, "rb").read().count(b"CANARY-"))})
