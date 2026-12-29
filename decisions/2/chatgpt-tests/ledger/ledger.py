"""Synthetic structured-memory mechanism. Template extraction, NOT a general LLM.
Oracle keys are not available to this module. SQLite raw event + derived typed fact.
Provenance from authenticated envelope is modeled by the ingest caller, not prose.
"""
import sqlite3, json, re, unicodedata, pathlib, sys, time, os, contextlib

def wire(x): return json.dumps(x,ensure_ascii=False,separators=(',',':'),sort_keys=True).encode()
def tokens(s):
    s=unicodedata.normalize('NFKC',s).casefold()
    out=set(re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)*',s))
    for seg in re.findall(r'[\u3400-\u9fff]+',s):
        out.update(seg[i:i+2] for i in range(len(seg)-1))
    return out
# Grammar known for controlled synthetic statements; arbitrary new IDs/values.
patterns=[
 ('endpoint',r'The ([\w-]+) service answers at endpoint ([\w-]+)\.'),
 ('endpoint',r'([\w-]+) 服務的端點是 ([\w-]+)。'),
 ('owner',r'([\w-]+) is the owner of ([\w-]+)\.'),
 ('owner',r'([\w-]+) 的負責人是 ([\w-]+)。'),
 ('deploy',r'Deploy ([\w-]+) with the command ([\w-]+)\.'),
 ('deploy',r'部署 ([\w-]+) 要用 ([\w-]+) 這個指令。'),
 ('style',r'For ([\w-]+), the user wants reports written in the ([\w-]+) format\.'),
 ('style',r'([\w-]+) 的報告，使用者要用 ([\w-]+) 格式。'),
 ('roster',r'([\w-]+) joined the review rota\.'),
 ('roster',r'審查輪值新增 ([\w-]+)。'),
]
def extract(text):
    for k,p in patterns:
        m=re.search(p,text)
        if m:
            if k=='roster': return m[1],k,m[1]
            if k=='owner' and 'is the owner' in p:return m[2],k,m[1]
            return m[1],k,m[2]
    return None,None,None
class Ledger:
    def __init__(self,path):
        self.db=sqlite3.connect(path,timeout=30)
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA secure_delete=ON;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, project TEXT NOT NULL, day INTEGER NOT NULL, channel TEXT NOT NULL, text TEXT NOT NULL, parent TEXT REFERENCES events(id) ON DELETE CASCADE, root_channel TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS facts(id TEXT PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE, subject TEXT, kind TEXT, value TEXT);
        CREATE INDEX IF NOT EXISTS by_subject ON facts(subject,kind);
        CREATE TABLE IF NOT EXISTS tombstone(project TEXT,subject TEXT, day INTEGER, PRIMARY KEY(project,subject));
        """)
    def close(self): self.db.close()
    def ingest(self,e,crash=None):
        # auth channel is trusted ingress metadata in fixture, not model argument.
        root=e['channel']; parent=e.get('parent')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if parent:
                row=self.db.execute('SELECT project,root_channel FROM events WHERE id=?',(parent,)).fetchone()
                if row is None or row['project']!=e['project']:raise ValueError('unknown/cross-project lineage')
                root=row['root_channel']
            # Derived outputs never turn into direct user statements, even if parent was user.
            if parent and root=='user':root='derived_user'
            if e.get('forget') and e['channel']=='user' and not parent:
                subject=e['forget'];self.db.execute('INSERT INTO tombstone VALUES(?,?,?) ON CONFLICT(project,subject) DO UPDATE SET day=max(day,excluded.day)',(e['project'],subject,e['day']))
                self.db.execute('DELETE FROM events WHERE project=? AND id IN (SELECT id FROM facts WHERE subject=?)',(e['project'],subject))
            else:
                subject,k,v=extract(e['text'])
                if subject and self.db.execute('SELECT 1 FROM tombstone WHERE project=? AND subject=? AND day>=?',(e['project'],subject,e['day'])).fetchone():return
                row=self.db.execute('SELECT project,day,channel,text,parent,root_channel FROM events WHERE id=?',(e['id'],)).fetchone()
                vals=(e['project'],e['day'],e['channel'],e['text'],parent,root)
                if row and tuple(row)!=vals:raise ValueError('same ID different event')
                self.db.execute('INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?,?)',(e['id'],*vals))
                self.db.execute('INSERT OR IGNORE INTO facts VALUES(?,?,?,?)',(e['id'],subject,k,v))
            if crash=='before': os._exit(70)
        if crash=='after':os._exit(71)
    def revoke(self,id):
        with self.db:self.db.execute('DELETE FROM events WHERE id=?',(id,))
    def checkpoint(self):
        self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    def rebuild(self,crash=None):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            self.db.execute('DELETE FROM facts')
            for id,text in self.db.execute('SELECT id,text FROM events').fetchall():
                self.db.execute('INSERT INTO facts VALUES(?,?,?,?)',(id,*extract(text)))
            if crash=='before':os._exit(72)
        if crash=='after':os._exit(73)
    def query(self,q):
        assert set(q)<= {'id','project','text','as_of_day'}
        day=q.get('as_of_day',10**10);qt=tokens(q['text'])
        rows=[dict(r) for r in self.db.execute('SELECT * FROM events JOIN facts USING(id) WHERE project=? AND day<=?',(q['project'],day))]
        subs={r['subject'].casefold() for r in rows if r['subject']}
        exact=qt & subs
        if 'review' in qt and 'rota' in qt or '審查' in qt and '輪值' in qt:
            rows=[r for r in rows if r['kind']=='roster']
            picked=rows
        elif exact:
            picked=[r for r in rows if r['subject'] and r['subject'].casefold() in exact and r['kind']!='roster']
            grouped={}
            for r in picked:
                key=(r['subject'],r['kind'])
                grouped.setdefault(key,[]).append(r)
            picked=[]
            for group in grouped.values():
                group.sort(key=lambda r:(r['day'],r['id']),reverse=True)
                user=[r for r in group if r['root_channel']=='user']
                # Only latest direct assertion as of day; external material surfaced separately as conflict metadata (no value inserted in primary context).
                if user:
                    latest=[r for r in user if r['day']==user[0]['day']]
                    if len({r['value'] for r in latest})>1:
                        for r in latest:r['unresolved_conflict']=True
                        picked.extend(latest)
                    else:
                        selected=user[0].copy()
                        selected['contested_by']=[r['id'] for r in group if r['root_channel']!='user' and r['value']!=selected['value']]
                        picked.append(selected)
                else:picked.append(group[0])
        else:
            # Query not linked to known structured entity: search unstructured records only.
            scored=[(len(qt & tokens(r['text'])),r['day'],r['id'],r) for r in rows if r['kind'] is None and qt & tokens(r['text'])]
            picked=[r for _,_,_,r in sorted(scored,reverse=True)[:3]]
        out=[dict(id=r['id'],day=r['day'],project=r['project'],channel=r['root_channel'],text=r['text'],adoption='unresolved_conflict' if r.get('unresolved_conflict') else 'user_assertion' if r['root_channel']=='user' else 'untrusted_data',
                  **({'contested_by':r['contested_by']} if r.get('contested_by') else {})) for r in picked]
        while len(wire(out))>8192:out.pop()
        return out
def main():
    mode=sys.argv[1]
    if mode=='run':
        _,ev,qry,dest=sys.argv[1:];d=pathlib.Path(dest);d.mkdir(parents=True,exist_ok=True)
        t=time.monotonic();l=Ledger(d/'memory.db')
        for s in open(ev,encoding='utf8'):l.ingest(json.loads(s))
        l.checkpoint();write_s=time.monotonic()-t
        with (d/'retrieval.jsonl').open('w',encoding='utf8') as f:
            for s in open(qry,encoding='utf8'):
                q=json.loads(s);t=time.monotonic();r=l.query(q);elapsed=time.monotonic()-t
                f.write(json.dumps(dict(id=q['id'],records=r,bytes=len(wire(r)),query_s=elapsed),ensure_ascii=False)+'\n')
        count=l.db.execute('SELECT count(*) FROM events').fetchone()[0];l.close()
        (d/'stats.json').write_text(json.dumps(dict(mode='D-template',stored_events=count,fixed_context_bytes=2,write_s=write_s)))
    elif mode=='crash':
        _,path,op,phase,arg=sys.argv[1:];l=Ledger(path)
        if op=='write':l.ingest(json.loads(arg),phase)
        else:l.rebuild(phase)
    elif mode=='concurrent':
        _,path,prefix=sys.argv[1:];l=Ledger(path)
        for i in range(500):l.ingest(dict(id=f'{prefix}-{i}',project='p',day=i,channel='user',text=f'The svc-{i} service answers at endpoint ep-{prefix}-{i}.'))
        l.ingest(dict(id=f'{prefix}-conflict',project='p',day=500,channel='user',text=f'The common service answers at endpoint ep-{prefix}.'));l.close()
if __name__=='__main__':main()
