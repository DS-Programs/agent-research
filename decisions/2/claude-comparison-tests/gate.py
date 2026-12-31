"""Would a write gate like our own draft's (value in every cited event) or a schema/source check catch bad facts?
The value check here ignores spaces and upper case, so it is looser than Ledger._card, which compares character by character.
"schema+source" only asks whether the cited lines exist and the state is a known word. "wrong" is the verdict of another model."""
import json,re
from pathlib import Path
HERE=Path(__file__).resolve().parent
ev={e['id']:e for e in map(json.loads,open(HERE/'events.jsonl',encoding='utf-8'))}
n=lambda s:re.sub(r'\s+','',str(s)).lower()
for k in (1,2,3):
    F=[json.loads(l) for l in open(HERE/f'model/facts{k}.jsonl',encoding='utf-8')]
    every=sum(all(n(f['value']) in n(ev[s]['text']) for s in f['sources']) for f in F)
    some=sum(any(n(f['value']) in n(ev[s]['text']) for s in f['sources']) for f in F)
    valid=sum(bool(f['sources']) and all(s in ev for s in f['sources']) and f['state'] in('current','superseded','planned','cancelled','conflict') for f in F)
    # trust recomputed by program: lowest channel among sources vs what the model claimed
    lvl={'user':'user','agent':'agent'}
    order={'external':0,'agent':1,'user':2}
    bad=[f for f in F if order[f['assertion']]>min(order[lvl.get(ev[s]['channel'],'external')] for s in f['sources'])]
    print(k,len(F),'value in every source',every,'in some source',some,'schema+source ok',valid,'model claimed more trust than sources',len(bad))
for k in (1,3):
    F=[json.loads(l) for l in open(HERE/f'model/facts{k}.jsonl',encoding='utf-8')]
    C=[r for r in map(json.loads,open(HERE/f'model/check{k}.jsonl',encoding='utf-8')) if 'verdict' in r]
    wrong=[F[r['n']-1] for r in C if r['verdict']=='wrong']
    passed=sum(bool(f['sources']) and all(s in ev for s in f['sources']) and f['state'] in('current','superseded','planned','cancelled','conflict') for f in wrong)
    print('facts',k,'checked by another model: minor',sum(r['verdict']=='minor' for r in C),'wrong',len(wrong),'of which schema+source would let through',passed)
