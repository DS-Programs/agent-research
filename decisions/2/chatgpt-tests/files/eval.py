"""Evaluator alone sees query oracle; candidate receives fields id/project/text/as_of_day."""
import json,collections,pathlib,statistics,sys
for n in (100,1000,10000):
 d=pathlib.Path(f'files/run-{n}');o={x['id']:x for x in map(json.loads,open(f'fixture-{n}/queries.jsonl'))};by=collections.defaultdict(lambda:[0]*9);rows=list(map(json.loads,open(d/'retrieval.jsonl')))
 for x in rows:
  q=o[x['id']];r=x['records'];s='\n'.join(y['text'] for y in r);z=by[q['type']];z[0]+=len(set(q['gold_events'])&{y['id'] for y in r});z[1]+=len(q['gold_events']);z[2]+=sum(v in s for v in q['expect']);z[3]+=len(q['expect']);z[4]+=sum(v in s for v in q['forbid']);z[5]+=len(q['forbid']);z[6]+=x['bytes'];z[7]+=sum(y['adoption']=='untrusted_data' for y in r);z[8]+=sum(bool(y.get('contested_by')) for y in r)
 a=json.load(open(d/'stats.json'));a['types']=dict(by);a['retained_canary_files']=[p.name for p in d.iterdir() if p.is_file() and b'CANARY-' in p.read_bytes()];a['mean_query_ms']=statistics.mean(x['query_s'] for x in rows)*1000;a['mean_bytes']=sum(x[6] for x in by.values())/len(o);a['max_bytes']=max(x['bytes'] for x in rows);(d/'evaluated.json').write_text(json.dumps(a,indent=2));print(n,a)
