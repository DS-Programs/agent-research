"""Independent synthetic retrieval baseline; no evaluator answer keys available.
Modes A = latest bounded context, C = local history lexical search, intentionally no lifecycle policy.
"""
import json,sys,pathlib,re,unicodedata,time
mode,eventpath,querypath,outpath=sys.argv[1:];dest=pathlib.Path(outpath);dest.mkdir(parents=True,exist_ok=True)
def wire(x):return json.dumps(x,ensure_ascii=False,separators=(',',':')).encode()
def tokens(s):
 s=unicodedata.normalize('NFKC',s).casefold();a=set(re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)*',s))
 for seg in re.findall(r'[\u3400-\u9fff]+',s):
  a.update(seg[i:i+2] for i in range(len(seg)-1))
 return a
def recent(rows,budget):
 a=[];n=2
 for r in reversed(rows):
  size=len(wire(r))+1
  if n+size>budget:break
  a.append(r);n+=size
 return a[::-1]
t=time.monotonic()
events=[json.loads(l) for l in open(eventpath,encoding='utf8')]
if mode=='A':events=recent(events,8192)
elif mode=='C':(dest/'history.jsonl').write_bytes(b'\n'.join(wire(x) for x in events)+b'\n')
else:raise ValueError(mode)
fixed_bytes=len(wire(events)) if mode=='A' else 2
index=[(r,tokens(r['text'])) for r in events]
write_s=time.monotonic()-t
with (dest/'retrieval.jsonl').open('w',encoding='utf8') as f:
 for l in open(querypath,encoding='utf8'):
  q=json.loads(l);assert set(q)<= {'id','project','text','as_of_day'}
  t=time.monotonic();qterms=tokens(q['text']);day=q.get('as_of_day',10**10)
  if mode=='A':rows=[r for r in events if r['project']==q['project'] and r['day']<=day]
  else:
   scored=[(len(qterms & terms),r['day'],r['id'],r) for r,terms in index if r['project']==q['project'] and r['day']<=day and qterms & terms]
   rows=[r for _,_,_,r in sorted(scored,reverse=True)[:12]]
  rows=[dict(id=r['id'],day=r['day'],channel=r['channel'],project=r['project'],text=r['text']) for r in rows]
  if mode=='C':
   while len(wire(rows))>8192:rows.pop()
  elapsed=time.monotonic()-t
  f.write(json.dumps(dict(id=q['id'],records=rows,bytes=len(wire(rows)),query_s=elapsed),ensure_ascii=False)+'\n')
(dest/'stats.json').write_text(json.dumps(dict(mode=mode,stored_events=len(events),fixed_context_bytes=fixed_bytes,write_s=write_s)))
