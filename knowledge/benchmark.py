"""Offline seed-only latency/response-size measurement, not a model benchmark."""
import json, statistics, time, tempfile, platform
from pathlib import Path
from kb import KnowledgeDB, build
from test_kb import GOLD, GOLD_EVIDENCE
ROOT=Path(__file__).resolve().parent
def measure(fn,n=30):
    times=[];payload=None
    for _ in range(n):
        t=time.perf_counter_ns();payload=fn();times.append((time.perf_counter_ns()-t)/1e6)
    return {"n":n,"median_ms":round(statistics.median(times),3),"p95_ms":round(sorted(times)[int(.95*(n-1))],3),
            "utf8_bytes":len(json.dumps(payload,ensure_ascii=False,separators=(",",":")).encode())}
with tempfile.TemporaryDirectory() as d:
    db_path=Path(d)/"index.sqlite"
    corpus=ROOT/"corpus.jsonl"
    t=time.perf_counter_ns(); rev=build(corpus,db_path)["revision"]; build_ms=(time.perf_counter_ns()-t)/1e6
    db=KnowledgeDB(corpus,db_path)
    found=set();evidence=set()
    for topic,expected in GOLD.items():
        cursor=None
        while True:
            page=db.list_methods(topic,limit=2,cursor=cursor);found.update(m["id"] for m in page["items"])
            cursor=page["next_cursor"]
            if cursor is None:break
    for id_ in found:
        for c in db.get_method(id_)["claim_ids"]:
            for e in db.get_claim(c)["evidence_ids"]:
                db.get_evidence(e);evidence.add(e)
    gold=set().union(*GOLD.values())
    queries={"list_page_2":lambda:db.list_methods("topic-retrieval",limit=2),"search_alias":lambda:db.search("別名",limit=1),
             "get_method":lambda:db.get_method("method-repeatmem"),"get_evidence":lambda:db.get_evidence("evidence-repeatmem-code")}
    print(json.dumps({"python":platform.python_version(),"corpus_revision":rev,"corpus_bytes":corpus.stat().st_size,
                      "index_bytes":db_path.stat().st_size,"build_ms":round(build_ms,3),
                      "inventory_recall":len(found&gold)/len(gold),"covered_methods":len(found),"gold_methods":len(gold),
                      "evidence_id_recall":len(evidence&GOLD_EVIDENCE)/len(GOLD_EVIDENCE),"covered_evidence":len(evidence),
                      "gold_evidence":len(GOLD_EVIDENCE),"measurements":{name:measure(fn) for name,fn in queries.items()},
                      "limitations":"seed corpus, fixed gold; JSON byte size not tokenizer/model context; no model reasoning or internet-wide coverage"},ensure_ascii=False,indent=2))
