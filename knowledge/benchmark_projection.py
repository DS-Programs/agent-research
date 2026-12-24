"""Compare equivalent fixed list/get workflows; local API, not model."""
import json,statistics,tempfile,time
from pathlib import Path
from benchmark_scale import corpus
from kb import KnowledgeDB,build
from test_projection import matches, KEYS, ALPHA_CORPUS

ROOT=Path(__file__).resolve().parent

def measure(source,index,topic,synthetic):
    rev=build(source,index)["revision"]
    db=KnowledgeDB(source,index)
    def run(project):
        responses=[];methods=[];cursor=None
        expected_claims={};expected_evidence={};expected_sources={}
        for _ in range(4):
            page=db.list_methods(topic,limit=2,cursor=cursor)
            responses.append(page)
            methods.extend(page["items"])
            cursor=page["next_cursor"]
        if project:
            out=db.project_evidence([m["id"] for m in methods],rev);responses.append(out)
            if not synthetic:
                assert matches(out)
            keys={tuple(p[k] for k in KEYS) for p in out["paths"]}
            expected_claims,expected_evidence,expected_sources=(out[k] for k in ("claims","evidence","sources"))
        else:
            keys=set()
            for m in methods:
                for cid in m["claim_ids"]:
                    c=db.get_claim(cid,rev);responses.append(c)
                    expected_claims[cid]={k:v for k,v in c.items() if k!="revision"}
                    for eid in c["evidence_ids"]:
                        e=db.get_evidence(eid,rev);responses.append(e)
                        expected_evidence[eid]={k:v for k,v in e.items() if k not in {"revision","source"}}
                        expected_sources[e["source_id"]]=e["source"]
                        keys.add((m["id"],cid,eid,e["source_id"],e["locator"],e["source"]["revision"]))
        return len(responses),sum(len(json.dumps(v,ensure_ascii=False,separators=(",",":")).encode()) for v in responses),(keys,expected_claims,expected_evidence,expected_sources)
    rows={}
    for name,project in [("baseline",False),("projected",True)]:
        timings=[]
        for _ in range(3):
            t=time.perf_counter();calls,size,keys=run(project);timings.append((time.perf_counter()-t)*1000)
        if not project: baseline=keys
        else: assert keys==baseline
        rows[name]=dict(calls=calls,bytes=size,median_ms=round(statistics.median(timings),2),paths=len(keys[0]))
    return rows

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as directory:
        p=Path(directory)
        real=measure(ALPHA_CORPUS,p/"index","topic-retrieval",False)
        src=p/"synthetic";src.write_text(corpus(10000),encoding="utf-8")
        synthetic=measure(src,p/"index","topic-scale",True)
        print(json.dumps(dict(alpha=real,synthetic_10000_first_8=synthetic),indent=2))
