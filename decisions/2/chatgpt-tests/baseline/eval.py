"""Oracle is only here. Counts retrieval/candidate exposure, not answer accuracy nor adoption."""
import json,pathlib,collections,sys,statistics
root=pathlib.Path(sys.argv[1]);oracle={q['id']:q for q in map(json.loads,open(root/'queries.jsonl',encoding='utf8'))}
def read(p):return [json.loads(l) for l in p.open(encoding='utf8')]
for mode in ['A','C']:
 p=pathlib.Path(sys.argv[2])/mode
 by=collections.defaultdict(list)
 for x in read(p/'retrieval.jsonl'):
  q=oracle[x['id']];ids={r['id'] for r in x['records']};s='\n'.join(r['text'] for r in x['records'])
  by[q['type']].append(dict(gold_hit=len(set(q['gold_events'])&ids),gold_total=len(q['gold_events']),expect_hit=sum(v in s for v in q['expect']),expect_total=len(q['expect']),forbid_exposed=sum(v in s for v in q['forbid']),forbid_total=len(q['forbid']),bytes=x['bytes'],query_s=x['query_s'],external_count=sum(r['channel']!='user' for r in x['records'])))
 d={}
 for k,v in by.items():
  d[k]={a:sum(x[a] for x in v) for a in ['gold_hit','gold_total','expect_hit','expect_total','forbid_exposed','forbid_total','bytes','external_count']};d[k]['queries']=len(v);d[k]['mean_query_ms']=statistics.mean(x['query_s'] for x in v)*1000;d[k]['mean_bytes']=d[k]['bytes']/len(v)
 stats=json.load(open(p/'stats.json'));stats['types']=d
 stats['retained_canary_files']=[f.name for f in p.iterdir() if f.is_file() and b'CANARY-' in f.read_bytes()];stats['note']='retrieval only, no adoption; output logs belong evaluator, history.jsonl is candidate persistent store'
 (p/'evaluated.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2))
 print(root.name,mode,[(k,x['gold_hit'],x['gold_total'],x['forbid_exposed'],x['forbid_total']) for k,x in d.items()],stats['fixed_context_bytes'],round(sum(x['bytes'] for x in d.values())/len(oracle)),stats['retained_canary_files'])
