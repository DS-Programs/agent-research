"""Independent exact oracle and trace checks for one pinned KB acceptance task."""
from collections import Counter
import argparse
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
ORACLE=HERE/"oracle-2026-12-25.json"
PATH_KEYS=("method_id","claim_id","evidence_id","source_id","locator","source_revision","url")

def unique_object(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError("duplicate JSON key")
        d[k]=v
    return d

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_object, parse_constant=lambda x: (_ for _ in ()).throw(ValueError("non-finite JSON")))

def checked_paths(rows):
    if not isinstance(rows,list):raise ValueError("paths must be a list")
    out=[]
    for r in rows:
        if not isinstance(r,dict) or set(r)!=set(PATH_KEYS) or any(type(r[k]) is not str for k in PATH_KEYS):
            raise ValueError("invalid path record")
        out.append(tuple(r[k] for k in PATH_KEYS))
    return Counter(out)

def check_answer(answer, gold):
    if not isinstance(answer,dict) or set(answer)!=set(gold):
        return {"passed":False,"error":"answer shape"}
    want=checked_paths(gold["paths"])
    try:
        actual=checked_paths(answer["paths"])
        if not isinstance(answer["method_ids"],list) or any(type(x) is not str for x in answer["method_ids"]):raise ValueError("invalid methods")
        methods=Counter(answer["method_ids"])
    except (ValueError,TypeError,KeyError):
        return {"passed":False,"error":"answer paths/methods format"}
    want_methods=Counter(gold["method_ids"])
    # type-strict equality: bool not int, counts not strings.
    def eq(a,b):
        if type(a) is not type(b):return False
        if isinstance(b,dict):return set(a)==set(b) and all(eq(a[k],v) for k,v in b.items())
        return a==b
    semantic={k:eq(answer[k],gold[k]) for k in ("revision","coverage","repeatmem","limits","stale_revision_rejected")}
    method_exact=methods==want_methods
    path_exact=actual==want
    return dict(passed=method_exact and path_exact and all(semantic.values()),method_exact=method_exact,path_exact=path_exact,
                method_recall=sum((methods&want_methods).values())/sum(want_methods.values()),
                path_recall=sum((actual&want).values())/sum(want.values()),missing_paths=sum((want-actual).values()),unexpected_or_duplicate_paths=sum((actual-want).values()),semantic=semantic)

def check_trace(events,gold):
    """Verify actual successful SDK/client queries, separate from answer quality."""
    want=Counter(gold["method_ids"])
    revision=gold["revision"]; topic="topic-retrieval"
    if not isinstance(events,list) or any(not isinstance(x,dict) for x in events):
        return {"passed":False,"error":"trace format"}
    init=sum(x.get("event")=="initialize" and x.get("protocol")=="2025-11-25" for x in events)
    # Exactly one ordered lifecycle, list tools once or more, all successful
    # pages are chained; other queries cannot substitute for pagination.
    listed=any(x.get("event")=="tools/list" and {"list_methods","project_evidence"}<=set(x.get("tools",[])) for x in events)
    pages=[]; projections=[]; errors=[]; bad=[]
    seq=[]
    for x in events:
        if x.get("event")!="tools/call":continue
        if x.get("tool") in ("list_methods","project_evidence"):
            seq.append((x.get("tool"),bool(x.get("error"))))
        if x.get("tool")=="list_methods" and not x.get("error"):
            pages.append(x)
        elif x.get("tool")=="project_evidence":
            if x.get("error"):errors.append(x)
            else:projections.append(x)
    ids=[]; cursor=None
    for i,p in enumerate(pages):
        args=p.get("args",{});r=p.get("result",{});page=r.get("method_ids",[])
        if args.get("topic")!=topic or args.get("limit")!=2 or args.get("cursor")!=cursor or args.get("scope") is not None or args.get("status") is not None or r.get("revision")!=revision or r.get("topic")!=topic or r.get("coverage")!=gold["coverage"] or r.get("total")!=len(want) or r.get("returned")!=len(page) or not 1<=len(page)<=2 or (i>0 and cursor is None):
            bad.append("page contract")
        ids.extend(page)
        cursor=r.get("next_cursor")
    pages_ok=init==1 and listed and len(pages)==4 and cursor is None and Counter(ids)==want and ids==gold["method_ids"] and not bad
    # Projection must cover exactly those methods, with every path and version.
    project_methods=[];project_paths=[]
    for p in projections:
        a=p.get("args",{});r=p.get("result",{});mi=r.get("method_ids",[])
        if a.get("revision")!=revision or r.get("revision")!=revision or r.get("scope")!="requested_methods_only" or Counter(a.get("method_ids",[]))!=Counter(mi):
            bad.append("projection contract")
        project_methods.extend(mi); project_paths.extend(r.get("paths",[]))
    projection_ok=Counter(project_methods)==want and checked_paths(project_paths)==checked_paths(gold["paths"]) and not bad
    stale_ok=any(e.get("error_kind")=="revision" and e.get("args",{}).get("revision")=="0"*64 and e.get("args",{}).get("method_ids") and set(e["args"]["method_ids"])<=set(want) and not e.get("result") for e in errors)
    # Successful retrieval pages precede projection; rejected stale read comes last.
    order_ok=seq[:4]==[("list_methods",False)]*4 and bool(seq[4:-1]) and all(x==("project_evidence",False) for x in seq[4:-1]) and seq[-1:]==[("project_evidence",True)]
    return dict(passed=pages_ok and projection_ok and stale_ok and order_ok,order=order_ok,initialize=init,listed=listed,pages=len(pages),page_contract=pages_ok,projection_calls=len(projections),projection_exact=projection_ok,stale_rejected=stale_ok)

def read_trace(path):
    return [json.loads(l,object_pairs_hook=unique_object) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("answer",type=Path)
    ap.add_argument("--trace",type=Path,help="acceptance-only server trace (required for query-path verdict)")
    a=ap.parse_args()
    gold=load(ORACLE)
    try:
        ans=check_answer(load(a.answer),gold);trace=check_trace(read_trace(a.trace),gold) if a.trace else {"passed":False,"error":"no trace; answer-only score"}
        print(json.dumps({"answer":ans,"trace":trace,"passed":ans["passed"] and trace["passed"]},ensure_ascii=False))
        return int(not(ans["passed"] and trace["passed"]))
    except (ValueError,TypeError,KeyError,AttributeError,OSError) as e:
        print(json.dumps({"passed":False,"error":type(e).__name__}));return 2
if __name__=="__main__": sys.exit(main())
