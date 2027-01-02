"""Persistence for fixed synthetic fault fixtures, not a runtime outside the trial."""
import hashlib,json
from core import connect,tx,encode,decode,now_us,Destination

POINTS={'after_approval','before_send','after_send','after_effect'}
KINDS={'drop_reply','crash','delay_ms','late_ms'}

class FaultBook:
    def __init__(self,path,fixture):
        if type(fixture) is not list:raise ValueError('fault fixture')
        self.path=str(path);self.fixture=fixture
        for row in fixture:
            if type(row) is not dict or not {'key','at','do'}<=set(row)<= {'key','at','do','ms','times'}:raise ValueError('fault record')
            if type(row['key']) is not str or row['at'] not in POINTS or row['do'] not in KINDS:raise ValueError('fault kind')
            if type(row.get('times',1)) is not int or not 1<=row.get('times',1)<=1000:raise ValueError('times')
            if row['do'] in ('delay_ms','late_ms') and (type(row.get('ms')) is not int or not 0<=row['ms']<=30000):raise ValueError('ms')
        self.digest=hashlib.sha256(json.dumps(fixture,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        c=connect(path)
        try:c.executescript('CREATE TABLE IF NOT EXISTS fault_fixture(hash TEXT NOT NULL);CREATE TABLE IF NOT EXISTS fault_uses(i INTEGER PRIMARY KEY,n INTEGER NOT NULL);CREATE TABLE IF NOT EXISTS delayed_handoff(action TEXT NOT NULL,attempt INTEGER NOT NULL,request TEXT NOT NULL,due INTEGER NOT NULL,ack INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(action,attempt));')
        finally:c.close()
        with tx(path) as c:
            old=c.execute('SELECT hash FROM fault_fixture').fetchone()
            if old and old[0]!=self.digest:raise ValueError('fixture changed')
            if not old:c.execute('INSERT INTO fault_fixture VALUES(?)',(self.digest,))
    def consume(self,key,point,request=None):
        if point not in POINTS:raise ValueError('point')
        if request is not None:
            Destination._validate(request)
            if key!=request['key']:raise ValueError('fault key mismatch')
        with tx(self.path) as c:
            if request is not None and point=='before_send':
                old=c.execute('SELECT request FROM delayed_handoff WHERE action=? AND attempt=?',(request['action_id'],request['attempt'])).fetchone()
                if old:
                    if old[0]!=encode(request):raise ValueError('handoff request changed')
                    return {'key':key,'at':point,'do':'late_ms'}
            for i,row in enumerate(self.fixture):
                if row['key']!=key.split('.',1)[0] or row['at']!=point:continue
                old=c.execute('SELECT n FROM fault_uses WHERE i=?',(i,)).fetchone()
                if old and old[0]>=row.get('times',1):continue
                c.execute('INSERT INTO fault_uses VALUES(?,1) ON CONFLICT(i) DO UPDATE SET n=n+1',(i,))
                if row['do']=='late_ms' and point=='before_send' and request is not None:
                    # Commit the original request and its due time in the same
                    # transaction as the one-use fault. Recovery can retry only
                    # queue registration, never send a second effect.
                    c.execute('INSERT INTO delayed_handoff(action,attempt,request,due) VALUES(?,?,?,?)',(request['action_id'],request['attempt'],encode(request),now_us()+row['ms']*1000))
                return dict(row)
        return None

    def handoff(self,request):
        c=connect(self.path)
        try:
            row=c.execute('SELECT request,due,ack FROM delayed_handoff WHERE action=? AND attempt=?',(request['action_id'],request['attempt'])).fetchone()
            if row is None:return None
            if row['request']!=encode(request):raise ValueError('handoff request changed')
            return {'request':decode(row['request']),'due':row['due'],'ack':bool(row['ack'])}
        finally:c.close()
    def acknowledge(self,request,due):
        with tx(self.path) as c:
            row=c.execute('SELECT request,due FROM delayed_handoff WHERE action=? AND attempt=?',(request['action_id'],request['attempt'])).fetchone()
            if row is None or row['request']!=encode(request) or row['due']!=due:raise ValueError('handoff acknowledgement mismatch')
            c.execute('UPDATE delayed_handoff SET ack=1 WHERE action=? AND attempt=?',(request['action_id'],request['attempt']))
