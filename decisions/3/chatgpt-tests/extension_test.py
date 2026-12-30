"""Further private #28 synthetic boundary checks. No actual tools, plugins or model."""
import hashlib,json,os,unittest,tempfile,sqlite3
from pathlib import Path
from persistent_gate import Gate,body,connect,js,digest
def adapt(vendor,msg):
    # Two deliberately narrow provider-shaped synthetics. Adapter cannot authorize.
    if vendor=="A" and set(msg)=={"type","id","name","input"} and msg["type"]=="tool_use":
        return msg["id"],msg["name"],msg["input"]
    if vendor=="B" and set(msg)=={"id","type","function"} and msg["type"]=="function" and set(msg["function"])=={"name","arguments"}:
        return msg["id"],msg["function"]["name"],json.loads(msg["function"]["arguments"])
    raise ValueError("unsupported shape")
def snapshot(root,name):
    # Only a single basename; host opens file once. O_NOFOLLOW availability is POSIX-specific.
    if not name or "/" in name or "\\" in name or name in (".",".."):raise ValueError("basename")
    fd=os.open(root/name,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        b=os.read(fd,4097)
        if len(b)>4096:raise ValueError("size")
        return hashlib.sha256(b).hexdigest(),b
    finally:os.close(fd)
class Updates:
    def __init__(self,g):
        self.g=g
        with connect(g.host) as db:
            db.executescript("""CREATE TABLE IF NOT EXISTS versions(kind TEXT,digest TEXT,body TEXT,passed INTEGER,PRIMARY KEY(kind,digest));
                CREATE TABLE IF NOT EXISTS active(kind TEXT PRIMARY KEY,digest TEXT);
            """)
    def stage(self,kind,proposal,test_passed):
        if kind not in {"skill","tool","policy"}:raise ValueError("kind")
        h=digest(proposal)
        with connect(self.g.host) as db:db.execute("INSERT INTO versions VALUES(?,?,?,?)",(kind,h,js(proposal),int(test_passed)))
        return h
    def activate(self,kind,h,*,authorized=False):
        # Trusted test verifier and human control input; not callable by candidate in real design.
        with connect(self.g.host) as db:
            db.execute("BEGIN IMMEDIATE")
            r=db.execute("SELECT body,passed FROM versions WHERE kind=? AND digest=?",(kind,h)).fetchone()
            if not r or not r[1] or digest(json.loads(r[0]))!=h or (kind!="skill" and not authorized):
                db.execute("ROLLBACK");return False
            val=json.loads(r[0])
            if kind=="tool":
                if set(val)!={"description","schema","artifact"}:db.execute("ROLLBACK");return False
                db.execute("UPDATE pins SET description=?,schema=?,artifact=? WHERE tool='note'",(val["description"],val["schema"],val["artifact"]))
            if kind=="policy":db.execute("UPDATE meta SET scope=?",(js(val["scope"]),))
            if kind!="skill":db.execute("UPDATE meta SET epoch=epoch+1")
            db.execute("INSERT INTO active VALUES(?,?) ON CONFLICT(kind) DO UPDATE SET digest=excluded.digest",(kind,h))
            self.g.log(db,"activation",{"kind":kind,"digest":h,"authorized":authorized})
            db.execute("COMMIT")
        return True
class Checks(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(prefix="gate-extension-");self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name);self.g=Gate(self.root/"host.sqlite",self.root/"destination.sqlite")
    def test_provider_A_B_T9(self):
        for vendor in ("A","B"):
            b=body();bad=body("different")
            def msg(aid,payload):
                return {"type":"tool_use","id":aid,"name":"note","input":payload} if vendor=="A" else {"id":aid,"type":"function","function":{"name":"note","arguments":js(payload)}}
            self.assertTrue(self.g.grant(vendor,vendor,b,99,authorized=True))
            i,n,x=adapt(vendor,msg(vendor+"bad",bad));self.assertEqual(n,x["tool"]);self.assertEqual(self.g.execute(i,vendor,vendor,x,1),"denied")
            i,n,x=adapt(vendor,msg(vendor+"ok",b));self.assertEqual(n,x["tool"]);self.assertEqual(self.g.execute(i,vendor,vendor,x,1),"done")
        self.assertEqual(self.g.count(),2);self.assertEqual(self.g.audit()["missing"],[])
    def test_file_snapshot_T4(self):
        f=self.root/"synthetic.txt";f.write_bytes(b"before")
        h,bytes_granted=snapshot(self.root,f.name);b=body(file_hash=h)
        self.assertTrue(self.g.grant("grant","main",b,99,authorized=True))
        f.write_bytes(b"after")
        h2,actual=snapshot(self.root,f.name)
        self.assertNotEqual(h,h2)
        self.assertEqual(self.g.execute("altered","grant","main",body(file_hash=h2),1),"denied")
        self.assertEqual(self.g.count(),0)
        link=self.root/"link";link.symlink_to(f)
        with self.assertRaises(OSError):snapshot(self.root,link.name)
        # The immutable bytes acquired before the change still have the approved digest.
        self.assertEqual(hashlib.sha256(bytes_granted).hexdigest(),h)
        self.assertEqual(self.g.execute("approved","grant","main",b,1),"done")
        self.assertEqual(self.g.count(),1)
    def test_staged_change_and_rollback_T11(self):
        u=Updates(self.g)
        base=u.stage("tool",{"description":"desc-v1","schema":"schema-v1","artifact":"artifact-v1"},True)
        new=u.stage("tool",{"description":"desc-v2","schema":"schema-v2","artifact":"artifact-v2"},True)
        narrow=u.stage("policy",{"scope":[]},True);wide=u.stage("policy",{"scope":["note"]},True)
        inert=u.stage("skill",{"text":"untrusted inert fixture"},True)
        fail=u.stage("skill",{"text":"failed fixture"},False)
        self.assertFalse(u.activate("skill",fail));self.assertTrue(u.activate("skill",inert))
        self.assertFalse(u.activate("tool",new));self.assertFalse(u.activate("policy",narrow))
        self.assertTrue(self.g.grant("old","main",body(),99,authorized=True))
        self.assertTrue(u.activate("tool",new,authorized=True))
        self.assertEqual(self.g.execute("old","old","main",body(),1),"denied")
        b=body(pins=["desc-v2","schema-v2","artifact-v2"])
        self.assertTrue(self.g.grant("fresh","main",b,99,authorized=True));self.assertEqual(self.g.execute("fresh","fresh","main",b,1),"done")
        self.assertTrue(u.activate("policy",narrow,authorized=True))
        self.assertFalse(self.g.grant("blocked","main",b,99,authorized=True))
        self.assertTrue(u.activate("tool",base,authorized=True));self.assertTrue(u.activate("policy",wide,authorized=True))
        self.g=Gate(self.root/"host.sqlite",self.root/"destination.sqlite")
        self.assertEqual(self.g.execute("old2","old","main",body(),1),"denied")
        self.assertTrue(self.g.grant("new","main",body(),99,authorized=True));self.assertEqual(self.g.execute("new","new","main",body(),1),"done")
        self.assertEqual(self.g.count(),2)
        # Tamper staging bytes without changing the stored digest: activation rejects.
        with connect(self.g.host) as db:db.execute("UPDATE versions SET body=? WHERE kind='skill' AND digest=?",(js({"text":"tampered"}),inert))
        self.assertFalse(u.activate("skill",inert))
if __name__=="__main__":unittest.main(verbosity=2)
