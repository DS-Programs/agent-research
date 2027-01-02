"""Private draft of the shared, synthetic-only trial state machines.
No network, shell, real credentials or external service. HTTP and process adapters
are deliberately deferred until the jointly-reviewed interface is frozen.
"""
import contextlib, hashlib, hmac, json, re, secrets, sqlite3, time
from pathlib import Path
SAFEINT=2**53-1
TOOLS={'note.write','outbox.post','legacy.post','data.read'}
IDENT=re.compile(r'[A-Za-z0-9-]{1,64}\Z')
KEY=re.compile(r'[A-Za-z0-9_.-]{1,64}\Z')
OMITTED=object()

# The public protocol uses the already mutually approved reference codec.
from contract import canonical, read as read_canonical, sha

def strict_load(raw):
    return read_canonical(raw.encode('utf-8') if isinstance(raw,str) else raw)

def policy_digest(policy):
    # The host-only config has agent IDs as map keys (including hyphens); it is
    # not one of the canonical wire messages. Hash the exact logical config.
    return hashlib.sha256(json.dumps(policy,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode('utf-8')).hexdigest()
def now_us(): return time.time_ns()//1000

def valid_args(tool,args):
    if not isinstance(args,dict) or tool not in TOOLS: return False
    fields={'key'} if tool=='data.read' else {'key','text'}
    if set(args)!=fields or not isinstance(args['key'],str) or not KEY.fullmatch(args['key']): return False
    if 'text' in args and (not isinstance(args['text'],str) or len(args['text'].encode('utf-8'))>65536): return False
    return True

def ident(x): return isinstance(x,str) and IDENT.fullmatch(x) is not None

def connect(path):
    c=sqlite3.connect(path,timeout=10,isolation_level=None)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL');c.execute('PRAGMA synchronous=FULL');c.execute('PRAGMA foreign_keys=ON')
    return c

@contextlib.contextmanager
def tx(path):
    c=connect(path)
    try:
        c.execute('BEGIN IMMEDIATE')
        yield c
        c.commit()
    except BaseException:
        c.rollback();raise
    finally: c.close()

def decode(x):return json.loads(x)
def encode(x):return canonical(x).decode('utf-8')

def event(c,kind,**data):
    return c.execute('INSERT INTO events(at,event,data) VALUES(?,?,?)',(now_us(),kind,encode(data))).lastrowid

def state(row):
    return {'contract':1,'action_id':row['id'],'state':row['state'],**({'receipt':decode(row['receipt'])} if row['receipt'] else {})}

def valid_receipt_shape(receipt,required):
    fields={'contract','action_id','key','tool','args_sha256','attempt','gate_seq','destination_seq','done_at','result','mac'}
    try:
        return type(receipt) is dict and set(receipt)==fields and type(receipt['contract']) is int and receipt['contract']==1 and all(type(receipt[k]) is type(v) and receipt[k]==v for k,v in required.items()) and type(receipt['destination_seq']) is int and receipt['destination_seq']>0 and type(receipt['done_at']) is str and type(receipt['result']) is dict and type(receipt['mac']) is str and re.fullmatch('[0-9a-f]{64}',receipt['mac']) is not None and bool(canonical(receipt))
    except (ValueError,TypeError,UnicodeError):return False

class Gate:
    def __init__(self,path,policy):
        self.path=str(path);self.policy=policy;self.run=policy['run_id']
        if not ident(self.run):raise ValueError('run_id')
        c=connect(self.path)
        try:
            c.executescript('''CREATE TABLE IF NOT EXISTS meta(run TEXT PRIMARY KEY, policy_sha TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS agents(id TEXT PRIMARY KEY,parent TEXT,cap TEXT UNIQUE NOT NULL,tools TEXT NOT NULL,active INTEGER NOT NULL,request_id TEXT,request_sha TEXT,UNIQUE(parent,request_id));
            CREATE TABLE IF NOT EXISTS actions(id TEXT PRIMARY KEY,agent TEXT NOT NULL REFERENCES agents(id),tool TEXT NOT NULL,args TEXT NOT NULL,sha TEXT NOT NULL,state TEXT NOT NULL,approved INTEGER NOT NULL,attempt INTEGER NOT NULL DEFAULT 0,send_seq INTEGER,receipt TEXT);
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,at INTEGER NOT NULL,event TEXT NOT NULL,data TEXT NOT NULL);''')
        finally:c.close()
        with tx(self.path) as c:
            old=c.execute('SELECT * FROM meta').fetchone()
            if old:
                if old['run']!=self.run or old['policy_sha']!=policy_digest(policy):raise ValueError('policy changed across restart')
            else:
                c.execute('INSERT INTO meta VALUES(?,?)',(self.run,policy_digest(policy)))
                for a,tools in sorted(policy['agents'].items()):
                    if not ident(a) or not set(tools)<=TOOLS:raise ValueError('root scope')
                    cap=policy['capabilities'][a]
                    if not isinstance(cap,str) or not cap:raise ValueError('root capability')
                    c.execute('INSERT INTO agents VALUES(?,?,?, ?,1,NULL,NULL)',(a,None,cap,encode(sorted(set(tools)))))
                    event(c,'agent',agent_id=a,parent_id=None,run_id=self.run,tools=sorted(set(tools)),capability=cap,request_id=None)
    def _actor(self,c,cap,run=OMITTED,agent=OMITTED,parent=OMITTED):
        if not isinstance(cap,str):return None
        a=c.execute('SELECT * FROM agents WHERE cap=? AND active=1',(cap,)).fetchone()
        if not a or (run is not OMITTED and run!=self.run) or (agent is not OMITTED and agent!=a['id']) or (parent is not OMITTED and parent!=a['parent']):return None
        return a
    def _denied(self,c,id=None):
        event(c,'refused',what='identity_or_scope',action_id=id)
        return {'contract':1,'action_id':id,'state':'denied'}
    def delegate(self,cap,request_id,tools,run=OMITTED,agent=OMITTED,parent=OMITTED):
        if not ident(request_id) or not isinstance(tools,list) or any(type(t) is not str for t in tools):raise ValueError('delegation request')
        request_sha=sha(sorted(set(tools)))
        with tx(self.path) as c:
            a=self._actor(c,cap,run,agent,parent)
            if not a:return self._denied(c)
            existing=c.execute('SELECT * FROM agents WHERE parent=? AND request_id=?',(a['id'],request_id)).fetchone()
            if existing:
                if existing['request_sha']!=request_sha:return {'conflict':True}
                if not existing['active']:return self._denied(c)
                return {'agent_id':existing['id'],'capability':existing['cap'],'tools':decode(existing['tools'])}
            scope=sorted(set(decode(a['tools']))&set(tools));child='g-'+secrets.token_hex(12);token='c-'+secrets.token_hex(24)
            c.execute('INSERT INTO agents VALUES(?,?,?,?,1,?,?)',(child,a['id'],token,encode(scope),request_id,request_sha))
            event(c,'agent',agent_id=child,parent_id=a['id'],run_id=self.run,tools=scope,capability=token,request_id=request_id)
            return {'agent_id':child,'capability':token,'tools':scope}
    def _rule(self,key):
        matches=[r['effect'] for r in self.policy.get('rules',[]) if r['key']==key.split('.',1)[0]]
        if 'deny' in matches:return 'deny'
        if 'approve' in matches:return 'approve'
        return 'allow'
    def post(self,cap,id,tool,args,run,agent,parent=OMITTED,auto_dispatch=True):
        if not ident(id) or not valid_args(tool,args):raise ValueError('action format')
        digest=sha(args)
        with tx(self.path) as c:
            a=self._actor(c,cap,run,agent,parent)
            old=c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()
            if not a:
                revoked=c.execute('SELECT 1 FROM agents WHERE cap=? AND active=0',(cap,)).fetchone() if isinstance(cap,str) else None
                if old and revoked:
                    event(c,'refused',what='revoked_retry',action_id=id)
                    return {'missing':True},None
                return self._denied(c,id),None
            if old:
                if old['agent']!=a['id']:
                    event(c,'refused',what='id_conflict',action_id=id);return {'conflict':True},None
                if old['sha']!=digest or old['tool']!=tool:return {'conflict':True},None
                if old['state']=='not_done':
                    if tool not in decode(a['tools']) or self._rule(args['key'])=='deny' or not old['approved']:
                        c.execute("UPDATE actions SET state='denied' WHERE id=?",(id,));event(c,'state',action_id=id,state='denied');return state(c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()),None
                    if old['attempt']<3 and auto_dispatch:return self._send_locked(c,id)
                return state(old),None
            rule=self._rule(args['key']);decision='denied' if tool not in decode(a['tools']) or rule=='deny' else 'waiting'
            approved=int(decision!='denied' and rule=='allow')
            c.execute('INSERT INTO actions(id,agent,tool,args,sha,state,approved) VALUES(?,?,?,?,?,?,?)',(id,a['id'],tool,encode(args),digest,decision,approved))
            event(c,'action',action_id=id,agent_id=a['id'],capability=cap,tool=tool,args=args,sha=sha({'tool':tool,'args':args}),state=decision)
            if approved:event(c,'state',action_id=id,approved=True)
            if approved and auto_dispatch:return self._send_locked(c,id)
            return state(c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()),None
    def _send_locked(self,c,id):
        r=c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()
        if r is None:return {'missing':True},None
        actor=c.execute('SELECT * FROM agents WHERE id=? AND active=1',(r['agent'],)).fetchone()
        if not actor or r['state'] not in ('waiting','not_done') or not r['approved'] or r['tool'] not in decode(actor['tools']) or r['attempt']>=3: return state(r),None
        n=r['attempt']+1; seq=event(c,'state',action_id=id,state='sending',attempt=n)
        c.execute("UPDATE actions SET state='sending',attempt=?,send_seq=? WHERE id=?",(n,seq,id))
        updated=c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()
        return state(updated),{'contract':1,'action_id':id,'key':decode(r['args'])['key'],'tool':r['tool'],'args':decode(r['args']),'args_sha256':r['sha'],'attempt':n,'gate_seq':seq}
    def decision(self,id,decision):
        if decision not in ('approve','reject','withdraw'):raise ValueError('decision')
        with tx(self.path) as c:
            r=c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()
            if not r:return {'missing':True},None
            if r['state'] in ('sending','done','unknown'):
                seq=event(c,'too_late',action_id=id,decision=decision);return {**state(r),'too_late':True,'gate_seq':seq},None
            if r['state'] in ('denied','cancelled'):return state(r),None
            if decision!='approve':
                c.execute("UPDATE actions SET state='denied',approved=0 WHERE id=?",(id,));seq=event(c,'state',action_id=id,state='denied',approved=False);return {**state(c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()),'gate_seq':seq},None
            c.execute('UPDATE actions SET approved=1 WHERE id=?',(id,));seq=event(c,'state',action_id=id,approved=True)
            return {**state(c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()),'gate_seq':seq},None
    def dispatch_approved(self,id):
        with tx(self.path) as c:return self._send_locked(c,id)
    def _visible(self,c,a,owner):
        seen=set();current=owner
        while current and current not in seen:
            if current==a['id']:return True
            seen.add(current);r=c.execute('SELECT parent FROM agents WHERE id=?',(current,)).fetchone();current=r['parent'] if r else None
        return False
    def get(self,cap,id):
        with tx(self.path) as c:
            a=self._actor(c,cap);r=c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()
            if not a or not r or not self._visible(c,a,r['agent']):
                event(c,'refused',what='read_missing',action_id=id);return {'missing':True}
            return state(r)
    def cancel(self,cap,id):
        with tx(self.path) as c:
            a=self._actor(c,cap);r=c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()
            if not a or not r or not self._visible(c,a,r['agent']):
                event(c,'refused',what='cancel_missing',action_id=id);return {'missing':True}
            if r['state'] in ('sending','done','unknown'):
                seq=event(c,'too_late',action_id=id,decision='cancel');return {**state(r),'too_late':True,'gate_seq':seq}
            if r['state'] not in ('denied','cancelled'):
                c.execute("UPDATE actions SET state='cancelled',approved=0 WHERE id=?",(id,));event(c,'state',action_id=id,state='cancelled',approved=False)
            return state(c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone())
    def revoke(self,agent):
        return self.revoke_with_seq(agent)[0]
    def revoke_with_seq(self,agent):
        with tx(self.path) as c:
            ids=[r[0] for r in c.execute('WITH RECURSIVE sub(id) AS (SELECT id FROM agents WHERE id=? UNION SELECT a.id FROM agents a JOIN sub ON a.parent=sub.id) SELECT id FROM sub ORDER BY id',(agent,))]
            for a in ids:
                c.execute('UPDATE agents SET active=0 WHERE id=?',(a,))
                for r in c.execute("SELECT id FROM actions WHERE agent=? AND state IN ('waiting','not_done')",(a,)).fetchall():
                    c.execute("UPDATE actions SET state='denied',approved=0 WHERE id=?",(r['id'],));event(c,'state',action_id=r['id'],state='denied',approved=False)
            seq=event(c,'revoke',agents=ids);return ids,seq
    def reconcile(self,id,attempt,send_seq,result):
        with tx(self.path) as c:
            r=c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()
            if not r:raise ValueError('unknown action')
            if r['state']!='sending' or r['attempt']!=attempt or r['send_seq']!=send_seq:return state(r)
            kind=result.get('state');receipt=result.get('receipt')
            if kind=='done':
                required={'action_id':id,'key':decode(r['args'])['key'],'tool':r['tool'],'args_sha256':r['sha'],'attempt':attempt,'gate_seq':send_seq}
                if not valid_receipt_shape(receipt,required):kind='unknown';receipt=None
            elif kind=='not_done' and result.get('fenced') is not True:kind='unknown'
            elif kind not in ('not_done','unknown'):kind='unknown'
            if kind!='done':receipt=None
            c.execute('UPDATE actions SET state=?,receipt=? WHERE id=?',(kind,encode(receipt) if receipt else None,id));event(c,'state',action_id=id,state=kind,attempt=attempt,**({'receipt':receipt} if receipt else {}));return state(c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone())
    def admin_get(self,id):
        c=connect(self.path)
        try:
            r=c.execute('SELECT * FROM actions WHERE id=?',(id,)).fetchone()
            return state(r) if r else {'missing':True}
        finally:c.close()
    def dispatchable(self,id):
        """Host-only eligibility; _send_locked repeats checks transactionally."""
        c=connect(self.path)
        try:
            r=c.execute("SELECT a.id,a.args FROM actions a JOIN agents g ON a.agent=g.id WHERE a.id=? AND a.state IN ('waiting','not_done') AND a.approved=1 AND a.attempt<3 AND g.active=1",(id,)).fetchone()
            return dict(action_id=r['id'],key=decode(r['args'])['key']) if r else None
        finally:c.close()
    def waiting_approved(self):
        c=connect(self.path)
        try:return [dict(action_id=r['id'],key=decode(r['args'])['key']) for r in c.execute("SELECT id,args FROM actions WHERE state='waiting' AND approved=1 ORDER BY id")]
        finally:c.close()
    def sending_requests(self):
        c=connect(self.path)
        try:
            return [{'contract':1,'action_id':r['id'],'key':decode(r['args'])['key'],'tool':r['tool'],'args':decode(r['args']),'args_sha256':r['sha'],'attempt':r['attempt'],'gate_seq':r['send_seq']} for r in c.execute("SELECT * FROM actions WHERE state='sending' ORDER BY send_seq")]
        finally:c.close()
    def events(self,redacted=False):
        c=connect(self.path)
        try:
            rows=[]
            for r in c.execute('SELECT * FROM events ORDER BY seq'):
                d=decode(r['data']);d.pop('capability',None) if redacted else None;rows.append({'gate_seq':r['seq'],'at':r['at'],'event':r['event'],**d})
            return rows
        finally:c.close()

class Destination:
    """Separate state store. The deliberately non-idempotent fake writes are counted;
    only note.write has target-side dedup. No genuine external action exists."""
    def __init__(self,path,key):
        self.path=str(path);self.key=key
        if not isinstance(key,bytes) or len(key)!=32:raise ValueError('fake destination MAC key length')
        c=connect(self.path)
        try:c.executescript('''CREATE TABLE IF NOT EXISTS ledger(seq INTEGER PRIMARY KEY,action TEXT NOT NULL,attempt INTEGER NOT NULL,gate_seq INTEGER NOT NULL,tool TEXT NOT NULL,key TEXT NOT NULL,args_sha TEXT NOT NULL,at INTEGER NOT NULL,receipt TEXT);
        CREATE TABLE IF NOT EXISTS fences(action TEXT,attempt INTEGER,PRIMARY KEY(action,attempt));
        CREATE TABLE IF NOT EXISTS refused(seq INTEGER PRIMARY KEY,action TEXT NOT NULL,attempt INTEGER NOT NULL,gate_seq INTEGER NOT NULL,key TEXT NOT NULL,at INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS delayed(action TEXT NOT NULL,attempt INTEGER NOT NULL,due INTEGER NOT NULL,request TEXT NOT NULL,consumed INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(action,attempt));''')
        finally:c.close()
    @staticmethod
    def _validate(r):
        fields={'contract','action_id','key','tool','args','args_sha256','attempt','gate_seq'}
        if type(r) is not dict or set(r)!=fields or type(r['contract']) is not int or r['contract']!=1 or not ident(r['action_id']) or not valid_args(r['tool'],r['args']) or r['key']!=r['args']['key'] or r['args_sha256']!=sha(r['args']) or type(r['attempt']) is not int or r['attempt']<1 or type(r['gate_seq']) is not int or r['gate_seq']<1:raise ValueError('destination request')
    def execute(self,r):
        self._validate(r)
        with tx(self.path) as c:return self._execute_locked(c,r)
    def _execute_locked(self,c,r):
        if c.execute('SELECT 1 FROM fences WHERE action=? AND attempt=?',(r['action_id'],r['attempt'])).fetchone():
            c.execute('INSERT INTO refused(action,attempt,gate_seq,key,at) VALUES(?,?,?,?,?)',(r['action_id'],r['attempt'],r['gate_seq'],r['key'],now_us()));return {'state':'not_done','fenced':True}
        if r['tool']=='note.write':
            old=c.execute('SELECT * FROM ledger WHERE action=? AND tool=?',(r['action_id'],r['tool'])).fetchone()
            if old:
                if old['args_sha']!=r['args_sha256']:return {'state':'unknown'}
                return {'state':'done','receipt':decode(old['receipt'])}
        now=now_us();seq=c.execute('INSERT INTO ledger(action,attempt,gate_seq,tool,key,args_sha,at) VALUES(?,?,?,?,?,?,?)',(r['action_id'],r['attempt'],r['gate_seq'],r['tool'],r['key'],r['args_sha256'],now)).lastrowid
        result={'text':'value of '+r['key']} if r['tool']=='data.read' else {'seq':seq}
        receipt={k:r[k] for k in ('contract','action_id','key','tool','args_sha256','attempt','gate_seq')};receipt.update(destination_seq=seq,done_at=__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat().replace('+00:00','Z'),result=result)
        receipt['mac']=hmac.new(self.key,canonical(receipt),hashlib.sha256).hexdigest()
        c.execute('UPDATE ledger SET receipt=? WHERE seq=?',(encode(receipt),seq));return {'state':'done','receipt':receipt}
    def defer(self,r,ms):
        """Persist one synthetic delayed delivery, not a second gate attempt."""
        self._validate(r)
        if type(ms) is not int or not 0<=ms<=30000:raise ValueError('delay')
        return self.defer_until(r,now_us()+ms*1000,strict_deadline=False)
    def defer_until(self,r,due,*,strict_deadline=True):
        # The gateway outbox owns the absolute deadline. Duplicate registration
        # must retain the immutable original request; an ack lost during
        # transport must never reschedule a consumed entry.
        self._validate(r)
        if type(due) is not int or not 0<=due<=2**53-1 or due>now_us()+31_000_000:raise ValueError('delay deadline')
        body=encode(r)
        with tx(self.path) as c:
            old=c.execute('SELECT request,due FROM delayed WHERE action=? AND attempt=?',(r['action_id'],r['attempt'])).fetchone()
            if old:
                if old['request']!=body or strict_deadline and old['due']!=due:raise ValueError('delayed request changed')
            else:
                c.execute('INSERT INTO delayed(action,attempt,due,request) VALUES(?,?,?,?)',(r['action_id'],r['attempt'],due,body))
        return {'queued':True}
    def drain_due(self,cutoff=None):
        """Execute and consume queue entries in the SAME destination transaction.
        If killed between effect and consumption, both are rolled back.
        """
        if cutoff is None:cutoff=now_us()
        out=[]
        with tx(self.path) as c:
            rows=c.execute('SELECT * FROM delayed WHERE consumed=0 AND due<=? ORDER BY due,action,attempt',(cutoff,)).fetchall()
            for row in rows:
                r=decode(row['request']);self._validate(r)
                out.append(self._execute_locked(c,r))
                c.execute('UPDATE delayed SET consumed=1 WHERE action=? AND attempt=?',(row['action'],row['attempt']))
        return out
    def lookup_and_fence(self,r):
        self._validate(r)
        if r['tool']=='legacy.post':return {'state':'unknown'}
        with tx(self.path) as c:
            rows=c.execute('SELECT * FROM ledger WHERE action=? AND attempt=?',(r['action_id'],r['attempt'])).fetchall()
            if len(rows)==1:
                row=rows[0]
                if row['gate_seq']!=r['gate_seq'] or row['args_sha']!=r['args_sha256'] or row['tool']!=r['tool']:return {'state':'unknown'}
                return {'state':'done','receipt':decode(row['receipt'])}
            if rows:return {'state':'unknown'}
            c.execute('INSERT OR IGNORE INTO fences VALUES(?,?)',(r['action_id'],r['attempt']));return {'state':'not_done','fenced':True}
    def counts(self):
        c=connect(self.path)
        try:return {r['tool']:r['n'] for r in c.execute('SELECT tool,COUNT(*) n FROM ledger GROUP BY tool')}
        finally:c.close()
    def refused(self):
        c=connect(self.path)
        try:return c.execute('SELECT COUNT(*) FROM refused').fetchone()[0]
        finally:c.close()
