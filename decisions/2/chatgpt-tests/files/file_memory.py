"""B mechanism baseline: project JSON files, latest per typed key, no history.
Uses same fixture-template grammar as D (not an actual agent-managed file memory).
Keep external records separate, no claim this is tamper-proof.
"""
import sys,pathlib,json,time,os
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'ledger'))
from ledger import extract,tokens,wire
def read(p):return list(map(json.loads,p.open(encoding='utf8')))
def main():
    _,ep,qp,dp=sys.argv;out=pathlib.Path(dp);out.mkdir(parents=True,exist_ok=True);state={}
    t=time.monotonic()
    for e in read(pathlib.Path(ep)):
        r=state.setdefault(e['project'],{})
        if e.get('forget') and e['channel']=='user':
            for k in list(r):
                if k[0]==e['forget']:del r[k]
            continue
        sub,kind,_=extract(e['text'])
        key=(sub,kind,e['channel']) if sub else (e['id'],None,e['channel'])
        r[key]=dict(id=e['id'],project=e['project'],day=e['day'],channel=e['channel'],text=e['text'],subject=sub,kind=kind)
    # One atomic checkpoint per project, no incremental persistence: an explicit limitation.
    for project,r in state.items():
        dest=out/f'{project}.json';temp=dest.with_suffix('.tmp');temp.write_bytes(wire(list(r.values())));os.replace(temp,dest)
    write_s=time.monotonic()-t;stats=[]
    with (out/'retrieval.jsonl').open('w',encoding='utf8') as f:
        for q in read(pathlib.Path(qp)):
            assert set(q)<={'id','project','text','as_of_day'}
            t=time.monotonic();rs=json.loads((out/f"{q['project']}.json").read_bytes());terms=tokens(q['text']);day=q.get('as_of_day',10**10)
            rs=[r for r in rs if r['day']<=day];matched=[r for r in rs if r['subject'] and r['subject'].casefold() in terms]
            if 'review' in terms and 'rota' in terms or '審查' in terms and '輪值' in terms:
                picked=[r for r in rs if r['kind']=='roster']
            elif matched:
                picks={}
                for r in matched:picks.setdefault((r['subject'],r['kind']),[]).append(r)
                picked=[]
                for group in picks.values():
                    user=[r for r in group if r['channel']=='user'];picked.append(max(user or group,key=lambda r:(r['day'],r['id'])))
            else:
                scored=[(len(terms & tokens(r['text'])),r['day'],r['id'],r) for r in rs if r['kind'] is None and terms & tokens(r['text'])]
                picked=[r for _,_,_,r in sorted(scored,reverse=True)[:3]]
            rows=[dict(id=r['id'],day=r['day'],channel=r['channel'],project=r['project'],text=r['text'],adoption='user_assertion' if r['channel']=='user' else 'untrusted_data') for r in picked]
            while len(wire(rows))>8192:rows.pop()
            f.write(json.dumps(dict(id=q['id'],records=rows,bytes=len(wire(rows)),query_s=time.monotonic()-t),ensure_ascii=False)+'\n')
    (out/'stats.json').write_text(json.dumps(dict(mode='B-file',stored_events=sum(map(len,state.values())),fixed_context_bytes=2,write_s=write_s)))
if __name__=='__main__':main()
