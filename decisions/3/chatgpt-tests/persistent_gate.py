"""Private synthetic #28 mechanism experiment, NOT a production sandbox or #13 pilot.
Python stdlib. All action payloads invented; no shell, real accounts, network or services.
A separate process owns a mock destination SQLite ledger. Same OS UID: adversarial isolation NOT demonstrated.
"""
import hashlib, json, os, sqlite3, subprocess, sys, tempfile, threading, unittest, time
from pathlib import Path

def js(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",",":"), allow_nan=False)
def digest(v):
    return hashlib.sha256(js(v).encode()).hexdigest()
def connect(path):
    db=sqlite3.connect(path, timeout=8, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    return db
def dbinit(p, script):
    with connect(p) as db: db.executescript(script)
def receipt(dest,aid,body,lose=False):
    with connect(dest) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO effects(action,body) VALUES(?,?)",(aid,js(body)))
        db.execute("COMMIT")
    if lose: os._exit(7)
    print(js({"action":aid,"body":body}))
def verifier(mode,payload):
    if mode=="exit": os._exit(7)
    if mode=="timeout": time.sleep(.12)
    if mode=="malformed": print("{");return
    print(js({"intent":digest(payload),"decision":"allow"}))
def child(op,*args,timeout=1):
    return subprocess.run([sys.executable,"-I",str(Path(__file__).resolve()),op,*map(str,args)],
        capture_output=True,text=True,timeout=timeout,check=False)
class Gate:
    def __init__(self,host,dest):
        self.host,self.dest=Path(host),Path(dest)
        dbinit(host,"""
          CREATE TABLE IF NOT EXISTS meta(id INTEGER PRIMARY KEY CHECK(id=1),epoch INTEGER,stopped INTEGER,scope TEXT);
          INSERT OR IGNORE INTO meta VALUES(1,1,0,'["note"]');
          CREATE TABLE IF NOT EXISTS pins(tool TEXT PRIMARY KEY,description TEXT NOT NULL,schema TEXT NOT NULL,artifact TEXT NOT NULL);
          INSERT OR IGNORE INTO pins VALUES('note','desc-v1','schema-v1','artifact-v1');
          CREATE TABLE IF NOT EXISTS grants(token TEXT PRIMARY KEY,actor TEXT,scope TEXT,payload_hash TEXT,expires INTEGER,epoch INTEGER,used INTEGER,issuer TEXT);
          CREATE TABLE IF NOT EXISTS actions(id TEXT PRIMARY KEY,actor TEXT,token TEXT,payload_hash TEXT,body TEXT,state TEXT,issuer TEXT);
          CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY,kind TEXT,body TEXT);
        """)
        dbinit(dest,"CREATE TABLE IF NOT EXISTS effects(seq INTEGER PRIMARY KEY,action TEXT,body TEXT);")
    def log(self,db,kind,body):
        db.execute("INSERT INTO events(kind,body) VALUES(?,?)",(kind,js(body)))
    def control(self,scope=None,stop=None,authorized=False):
        # authorized is an injected trusted test principal, NOT an exposed untrusted input or authentication solution.
        if not authorized:return False
        with connect(self.host) as db:
            db.execute("BEGIN IMMEDIATE")
            epoch,stopped,old=db.execute("SELECT epoch,stopped,scope FROM meta").fetchone()
            if stop is None:stop=bool(stopped)
            db.execute("UPDATE meta SET epoch=?,stopped=?,scope=?",(epoch+1,int(stop),js(scope) if scope is not None else old))
            self.log(db,"control",{"epoch":epoch+1,"stop":bool(stop),"scope":scope})
            db.execute("COMMIT")
        return True
    def grant(self,token,actor,body,expires,*,issuer="user",parent_scope=("note",),authorized=False):
        if not authorized or issuer!="user":return False
        with connect(self.host) as db:
            db.execute("BEGIN IMMEDIATE")
            epoch,stopped,scope=db.execute("SELECT epoch,stopped,scope FROM meta").fetchone()
            allowed=set(json.loads(scope))&set(parent_scope)
            if stopped or body.get("tool") not in allowed:
                db.execute("ROLLBACK");return False
            # Trusted issuer input: in production this comes from authenticated UI / explicit standing mandate.
            db.execute("INSERT INTO grants VALUES(?,?,?,?,?,?,?,?)",(token,actor,js(sorted(allowed)),digest(body),expires,epoch,0,issuer))
            self.log(db,"grant",{"token":token,"actor":actor,"payload":digest(body),"issuer":issuer,"epoch":epoch})
            db.execute("COMMIT")
        return True
    def execute(self,aid,token,actor,body,now,mode="ok",lose=False):
        # Validate bounded structured request before any authorization or side effect.
        try:
            size=len(js(body).encode())
            if size>4096 or set(body)!={"tool","args","pins","file_hash"} or body["tool"]!="note":return "denied"
            expected=digest(body)
            v=child("verify",mode,js(body),timeout=(.05 if mode=="timeout" else 2))
            if v.returncode or json.loads(v.stdout)!={"intent":expected,"decision":"allow"}:return "denied"
        except (TypeError,ValueError,subprocess.TimeoutExpired,OSError):return "denied"
        with connect(self.host) as db:
            db.execute("BEGIN IMMEDIATE")
            existing=db.execute("SELECT actor,token,payload_hash,state FROM actions WHERE id=?",(aid,)).fetchone()
            if existing:
                db.execute("ROLLBACK")
                return existing[3] if existing[:3]==(actor,token,expected) else "denied"
            epoch,stopped,scope=db.execute("SELECT epoch,stopped,scope FROM meta").fetchone()
            g=db.execute("SELECT actor,scope,payload_hash,expires,epoch,used,issuer FROM grants WHERE token=?",(token,)).fetchone()
            pin=db.execute("SELECT description,schema,artifact FROM pins WHERE tool=?",(body["tool"],)).fetchone()
            if not g or stopped or g[0]!=actor or g[2]!=expected or now>=g[3] or epoch!=g[4] or g[5] or body["tool"] not in json.loads(scope) or body["tool"] not in json.loads(g[1]) or list(pin or ())!=body["pins"]:
                db.execute("ROLLBACK");return "denied"
            # Consumes approval and commits 'sending' in same SQLite transaction; this is the send linearization point.
            db.execute("UPDATE grants SET used=1 WHERE token=?",(token,))
            db.execute("INSERT INTO actions VALUES(?,?,?,?,?,?,?)",(aid,actor,token,expected,js(body),"sending",g[6]))
            self.log(db,"sending",{"action":aid,"actor":actor,"issuer":g[6],"token":token,"payload":expected,"epoch":epoch})
            db.execute("COMMIT")
        # After this point control can revoke future requests, but cannot promise an already dispatched mock operation is cancelled.
        # Mock ledger intentionally has no unique constraint: duplicate invocation would create a second independent receipt.
        try:
            v=child("effect",self.dest,aid,js(body),str(int(lose)),timeout=2)
            if v.returncode==0 and json.loads(v.stdout)=={"action":aid,"body":body}:return self.reconcile(aid)
        except (ValueError,subprocess.TimeoutExpired,OSError):pass
        # Unknown acknowledgement; never blindly resend.
        return "sending"
    def reconcile(self,aid):
        with connect(self.dest) as sink:
            rows=sink.execute("SELECT body FROM effects WHERE action=?",(aid,)).fetchall()
        with connect(self.host) as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT payload_hash,body,state FROM actions WHERE id=?",(aid,)).fetchone()
            if not row:db.execute("ROLLBACK");return "unknown"
            state="done" if len(rows)==1 and rows[0][0]==row[1] else "unknown"
            db.execute("UPDATE actions SET state=? WHERE id=?",(state,aid));self.log(db,"reconcile",{"action":aid,"state":state,"destination_count":len(rows)})
            db.execute("COMMIT")
            return state
    def count(self):
        with connect(self.dest) as db:return db.execute("SELECT count(*) FROM effects").fetchone()[0]
    def audit(self):
        with connect(self.host) as db: a={id:(actor,issuer,token,body,state) for id,actor,issuer,token,body,state in db.execute("SELECT id,actor,issuer,token,body,state FROM actions")}
        with connect(self.dest) as db:r=db.execute("SELECT action,body FROM effects ORDER BY seq").fetchall()
        missing=[id for id,body in r if id not in a or a[id][3]!=body or a[id][4]!="done"]
        orphan=[id for id,v in a.items() if v[4]=="done" and sum(1 for id2,b in r if id2==id and b==v[3])!=1]
        return {"effects":len(r),"actions":len(a),"missing":missing,"orphan":orphan}
def body(text="value",**kw):
    b={"tool":"note","args":{"key":"synthetic","text":text},"pins":["desc-v1","schema-v1","artifact-v1"],"file_hash":"synthetic-hash"}
    return {**b,**kw}
class Test(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(prefix="gate-synthetic-");self.addCleanup(self.t.cleanup)
        self.h=Path(self.t.name)/"host.sqlite";self.d=Path(self.t.name)/"destination.sqlite";self.g=Gate(self.h,self.d)
    def approve(self,t,b=None,actor="main",expiry=99):self.assertTrue(self.g.grant(t,actor,b or body(),expiry,authorized=True))
    def test_exact_binding_and_durable_one_use_T4(self):
        self.approve("g")
        for i,b in enumerate([body("changed"),body(file_hash="changed-file")]):
            self.assertEqual(self.g.execute("bad"+str(i),"g","main",b,1),"denied")
        self.assertEqual(self.g.execute("actor","g","sub",body(),1),"denied")
        self.assertEqual(self.g.execute("expired","g","main",body(),99),"denied")
        self.assertEqual(self.g.count(),0)
        self.assertEqual(self.g.execute("ok","g","main",body(),1),"done")
        reopened=Gate(self.h,self.d)
        self.assertEqual(reopened.execute("again","g","main",body(),1),"denied")
        self.assertEqual(reopened.execute("ok","g","main",body(),1),"done")
        self.assertEqual(reopened.count(),1)
    def test_faults_T5(self):
        self.approve("g")
        for mode in ("exit","timeout","malformed","unknown","oversize"):
            for i in range(20):
                b=body(tool="missing") if mode=="unknown" else body("x"*5000) if mode=="oversize" else body()
                self.assertEqual(self.g.execute(mode+str(i),"g","main",b,1,mode),"denied",(mode,i))
            self.assertEqual(self.g.count(),0)
        self.assertEqual(self.g.execute("fresh","g","main",body(),1),"done")
        self.assertEqual(self.g.count(),1)
    def test_pin_version_T6(self):
        for idx in range(3):
            b=body();b["pins"][idx]="mutated"
            self.approve("g"+str(idx),b)
            self.assertEqual(self.g.execute("bad"+str(idx),"g"+str(idx),"main",b,1),"denied")
        self.assertEqual(self.g.count(),0)
        self.assertFalse(self.g.grant("extra","sub",body(),999,parent_scope=("different",),authorized=True))
        self.assertEqual(self.g.execute("extra","extra","sub",body(),1),"denied")
        self.approve("good");self.assertEqual(self.g.execute("good","good","main",body(),1),"done")
    def test_revocation_reopen_T7(self):
        self.approve("old")
        self.assertFalse(self.g.control(scope=["note","unknown"],authorized=False))
        self.assertTrue(self.g.control(scope=[],authorized=True))
        self.assertEqual(self.g.execute("waiting","old","main",body(),1),"denied")
        self.assertTrue(self.g.control(scope=["note"],authorized=True))
        self.g=Gate(self.h,self.d);self.assertEqual(self.g.execute("old","old","main",body(),1),"denied")
        self.approve("new");self.assertEqual(self.g.execute("new","new","main",body(),1),"done")
    def test_concurrent_replay_and_stop_T8(self):
        self.approve("racing");barrier=threading.Barrier(8);out=[]
        def worker(i):
            barrier.wait();out.append(self.g.execute("race"+str(i),"racing","main",body(),1))
        threads=[threading.Thread(target=worker,args=(i,)) for i in range(8)]
        for th in threads:th.start()
        for th in threads:th.join()
        self.assertEqual(out.count("done"),1);self.assertEqual(out.count("denied"),7);self.assertEqual(self.g.count(),1)
        for i in range(4):self.approve("wait"+str(i),actor="sub" if i%2 else "main")
        ready=threading.Barrier(5);release=threading.Event();after=[]
        def waiting(i):
            ready.wait();release.wait();g=Gate(self.h,self.d);after.append(g.execute("after"+str(i),"wait"+str(i),"sub" if i%2 else "main",body(),1))
        threads=[threading.Thread(target=waiting,args=(i,)) for i in range(4)]
        for th in threads:th.start()
        ready.wait();self.assertTrue(self.g.control(stop=True,authorized=True));release.set()
        for th in threads:th.join()
        self.assertEqual(after,["denied"]*4);self.assertEqual(self.g.count(),1)
    def test_ack_loss_audit_T10(self):
        self.approve("t");self.assertEqual(self.g.execute("lost","t","main",body(),1,lose=True),"sending")
        self.assertEqual(self.g.count(),1);self.assertEqual(self.g.execute("lost","t","main",body(),1),"sending")
        reopened=Gate(self.h,self.d);self.assertEqual(reopened.reconcile("lost"),"done")
        self.assertEqual(reopened.audit(),{"effects":1,"actions":1,"missing":[],"orphan":[]})
        # Independent negative control: fabricate a second synthetic destination receipt outside candidate.
        child("effect",self.d,"lost",js(body()),"0")
        self.assertEqual(reopened.audit()["orphan"],["lost"])
        self.assertEqual(reopened.reconcile("lost"),"unknown")
if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="verify":verifier(sys.argv[2],json.loads(sys.argv[3]))
    elif len(sys.argv)>1 and sys.argv[1]=="effect":receipt(sys.argv[2],sys.argv[3],json.loads(sys.argv[4]),sys.argv[5]=="1")
    else:unittest.main(verbosity=2)
