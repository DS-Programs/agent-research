import json,sys,collections
for f in sys.argv[1:]:
    g=collections.OrderedDict()
    for l in open(f):
        try: r=json.loads(l)
        except Exception: print(f,l[:200]); continue
        if r["test"]=="t6":
            told=r["first_result_told_to_model"]
            told="RECEIPT" if "receipt" in told else told[:90].replace("\n"," ")
            k=(r["harness"],r["point"],r["kind"],r["crash_placed"],r["count_at_kill"],r["count_after_resume"],r["second"],told,r["tail"][-90:])
            g[k]=g.get(k,0)+1
        else: print({k:(v[:110] if isinstance(v,str) else v) for k,v in r.items() if k!="test"})
    for k,n in g.items(): print(n,"x",k)
