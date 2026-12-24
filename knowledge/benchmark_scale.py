"""Synthetic scaling measurement, separate from factual corpus quality."""
import json,statistics,tempfile,time
from pathlib import Path
from kb import KnowledgeDB,build
ROOT=Path(__file__).resolve().parent
seed={r["id"]:r for r in map(json.loads,(ROOT/"corpus.jsonl").read_text(encoding="utf-8").splitlines())}
def corpus(n):
    out=[{"record_type":"topic","id":"topic-scale","title":"Synthetic scale fixture","description":"Generated duplicate-shaped test records","coverage":"complete_defined","coverage_note":"Known synthetic population"}]
    for i in range(n):
        suffix=f"scale-{i:05d}"
        m={**seed["method-snapshot-list"],"id":"method-"+suffix,"topic_id":"topic-scale","title":f"Synthetic method {i}","aliases":[f"alias-{i}"],"claim_ids":["claim-"+suffix]}
        c={**seed["claim-snapshot-list"],"id":"claim-"+suffix,"method_id":m["id"],"evidence_ids":["evidence-"+suffix],"related_claim_ids":[]}
        e={**seed["evidence-snapshot-list"],"id":"evidence-"+suffix,"claim_id":c["id"],"source_id":"source-"+suffix}
        s={**seed["source-snapshot-list"],"id":"source-"+suffix}
        out.extend((m,c,e,s))
    return "".join(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n" for r in out)
def run(fn,n=5):
    vals=[]
    for _ in range(n):
        t=time.perf_counter_ns();fn();vals.append((time.perf_counter_ns()-t)/1e6)
    return round(statistics.median(vals),2)
if __name__ == "__main__":
    out=[]
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"corpus.jsonl";idx=Path(d)/"db.sqlite"
        for n in (100,1000,10000):
            p.write_text(corpus(n),encoding="utf-8")
            t=time.perf_counter_ns();build(p,idx);build_ms=round((time.perf_counter_ns()-t)/1e6,2)
            db=KnowledgeDB(p,idx); r=db.list_methods("topic-scale",limit=2)
            assert r["total"]==n and len(r["items"])==2
            assert db.search("alias-0",limit=1)["items"][0]["id"]=="method-scale-00000"
            out.append(dict(methods=n,records=1+4*n,corpus_bytes=p.stat().st_size,index_bytes=idx.stat().st_size,
                            build_ms=build_ms,median_list_page_2_ms=run(lambda:db.list_methods("topic-scale",limit=2)),
                            median_search_ms=run(lambda:db.search("alias-0",limit=1)),
                            median_get_ms=run(lambda:db.get_method("method-scale-00000"))))
    print(json.dumps({"synthetic":True,"runs_per_query":5,"results":out,"note":"Duplicate-shaped synthetic rows, no semantic quality measurement. Each query rechecks SQLite integrity and the full normalized index digest and scans methods in Python; not production scaling."},indent=2))
