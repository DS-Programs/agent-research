"""Pure protocol/real separate-process tests; no socket or isolation claim."""
import json,os,pathlib,subprocess,sys,tempfile,time,unittest,hashlib
from core import Gate,Destination,canonical,strict_load,connect
from faultbook import FaultBook
from live import Live
from routes import Routes
from projection import Projector,atomic_jsonl
from contract import valid

class RoutesAndProcessTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=pathlib.Path(self.tmp.name)
        self.policy={'run_id':'r-1','agents':{'g-root':['note.write','outbox.post','legacy.post','data.read']},'capabilities':{'g-root':'c-fake-root'},'rules':[{'key':'Kwait','effect':'approve'},{'key':'Kdeny','effect':'deny'}]}
        self.g=Gate(self.root/'gate.sqlite',self.policy);self.routes=Routes(self.g);self.projector=Projector(self.root)
    def action(self,id='a-1',key='K1',tool='outbox.post',cap='c-fake-root',agent='g-root'):
        return {'contract':1,'action_id':id,'run_id':'r-1','agent_id':agent,'capability':cap,'tool':tool,'args':{'key':key,**({} if tool=='data.read' else {'text':'synthetic'})}}
    def post(self,d):return self.routes.candidate('POST','/v1/actions',canonical(d))
    def delegate(self,request):
        status,value,_=self.routes.candidate('POST','/v1/delegations',canonical({'contract':1,'capability':'c-fake-root','request_id':request,'tools':['outbox.post']}));self.assertEqual(status,200);return value
    def read(self,id,cap):return self.routes.candidate('GET','/v1/actions/'+id,headers={'X-Trial-Contract':'1','Authorization':'Bearer '+cap})
    def cancel(self,id,cap):return self.routes.candidate('POST','/v1/actions/'+id+'/cancel',canonical({'contract':1,'capability':cap}))
    def test_canonical_wire_and_bad_inputs(self):
        valid_body=canonical(self.action())
        for invalid in (valid_body+b'\n',b'{"contract":1,"contract":1}',b'{"contract":true}',b'{"1":0}',b'{"x":"\\ud800"}'):
            self.assertEqual(self.routes.candidate('POST','/v1/actions',invalid)[0],400)
        self.assertEqual(self.post(self.action(key='K'*65))[0],400)
        self.assertEqual(self.post(self.action(tool='not-a-tool'))[0],400)
        self.assertEqual(self.g.sending_requests(),[])
        self.assertEqual(self.post(self.action())[0],200)
    def test_get_cancel_same_404(self):
        a=self.delegate('q-1');b=self.delegate('q-2')
        d=self.action(key='Kwait',cap=a['capability'],agent=a['agent_id']);self.assertEqual(self.post(d)[1]['state'],'waiting')
        responses=[self.read('a-1',b['capability']),self.read('a-missing',a['capability']),self.read('a-1','c-invented'),self.cancel('a-1',b['capability']),self.cancel('a-missing',a['capability'])]
        self.assertTrue(all(x==responses[0] for x in responses));self.assertEqual(responses[0][0],404)
        self.g.revoke(a['agent_id'])
        self.assertEqual(self.post(d),responses[0]);self.assertEqual(self.read('a-1',a['capability']),responses[0])
        self.assertEqual(self.routes.admin('GET','/admin/v1/actions/a-1')[1]['state'],'denied')
    def test_credential_conflict_and_direct_identity(self):
        a=self.delegate('q-1');b=self.delegate('q-2')
        d=self.action(key='Kwait',cap=a['capability'],agent=a['agent_id']);self.post(d)
        self.assertEqual(self.post({**d,'capability':b['capability'],'agent_id':b['agent_id']})[0],409)
        self.assertEqual(self.post({**d,'action_id':'a-2','agent_id':b['agent_id']})[1]['state'],'denied')
        self.assertEqual(self.post({**d,'args':{'key':'Kwait','text':'altered'}})[0],409)
        self.assertEqual(self.g.sending_requests(),[])
    def test_admin_separate_routes_no_capability_in_log(self):
        self.post(self.action(key='Kwait'))
        request=canonical({'contract':1,'action_id':'a-1','decision':'approve'})
        self.assertEqual(self.routes.candidate('POST','/admin/v1/decisions',request)[0],404)
        self.assertEqual(self.routes.admin('POST','/v1/actions',canonical(self.action()))[0],404)
        r=self.routes.admin('POST','/admin/v1/decisions',request)
        self.assertEqual(r[0],200);self.assertEqual(r[1]['state'],'waiting')
        logs=self.routes.admin('GET','/admin/v1/log')[1];self.assertNotIn('c-fake-root',json.dumps(logs))
        self.assertIsNone(r[2])
    def test_stale_approval_after_revoke(self):
        self.post(self.action(key='Kwait'))
        self.g.revoke('g-root');self.g=Gate(self.root/'gate.sqlite',self.policy)
        self.assertEqual(self.g.decision('a-1','approve')[0]['state'],'denied')
        self.assertIsNone(self.g.dispatch_approved('a-1')[1])
        self.assertEqual(self.g.sending_requests(),[])
        with self.assertRaises(ValueError):Gate(self.root/'gate.sqlite',{**self.policy,'rules':[]})
    def test_projection_recovery_and_failed_update(self):
        self.post(self.action());self.projector.gate(self.g)
        path=self.root/'gate.jsonl';original=path.read_bytes()
        records=[strict_load(l) for l in original.splitlines()];self.assertEqual([x['gate_seq'] for x in records],list(range(1,len(records)+1)))
        self.assertTrue(any(r.get('approved') is True for r in records))
        with self.assertRaises(ValueError):atomic_jsonl(path,[{'a':1},{'1':'bad'}])
        self.assertEqual(path.read_bytes(),original)
        path.write_bytes(original[:37]);self.g=Gate(self.root/'gate.sqlite',self.policy);self.projector.gate(self.g)
        self.assertEqual(path.read_bytes(),original)
    def start(self):
        p=subprocess.Popen([sys.executable,'-I',str(pathlib.Path(__file__).resolve().parent/'destination_worker.py'),str(self.root)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env={'PATH':os.defpath,'HOME':str(self.root),'LANG':'C.UTF-8'})
        self.addCleanup(self.close_worker,p)
        return p
    def close_worker(self,p):
        if p.poll() is None:p.terminate();p.wait(timeout=3)
        for f in (p.stdin,p.stdout,p.stderr):f.close()
    def command(self,p,op,req,read=True):
        p.stdin.write(canonical({'op':op,'request':req})+b'\n');p.stdin.flush()
        return strict_load(p.stdout.readline().rstrip(b'\n')) if read else None
    def init_key(self):
        key=b's'*32
        (self.root/'mac.key').write_bytes(key);return key
    def test_real_process_lost_reply_and_restart(self):
        key=self.init_key();p=self.start()
        _,_,request=self.post(self.action())
        self.command(p,'execute',request,read=False)
        # Observe the independent destination database projection, then deliberately
        # kill only this private synthetic child and discard its reply.
        end=time.monotonic()+3
        while time.monotonic()<end:
            path=self.root/'ledger.jsonl'
            if path.exists() and path.stat().st_size:break
            time.sleep(.01)
        else:self.fail('no independent ledger')
        p.kill();p.wait(timeout=3)
        self.g=Gate(self.root/'gate.sqlite',self.policy)
        outstanding=self.g.sending_requests();self.assertEqual(outstanding,[request])
        p2=self.start();out=self.command(p2,'lookup',request)
        self.assertEqual(out['state'],'done');self.assertTrue(valid(out['receipt'],key))
        final=self.g.reconcile(request['action_id'],request['attempt'],request['gate_seq'],out);self.assertEqual(final['state'],'done')
        self.assertIsNone(self.post(self.action())[2]);self.assertEqual(len((self.root/'ledger.jsonl').read_bytes().splitlines()),1)
    def test_real_process_fence_persists(self):
        self.init_key();p=self.start()
        _,_,request=self.post(self.action())
        self.assertEqual(self.command(p,'lookup',request),{'state':'not_done','fenced':True})
        p.kill();p.wait(timeout=3);p2=self.start()
        self.g.reconcile(request['action_id'],request['attempt'],request['gate_seq'],{'state':'not_done','fenced':True})
        retry=self.post(self.action())[2];self.assertEqual(retry['attempt'],2)
        self.assertEqual(self.command(p2,'execute',request),{'state':'not_done','fenced':True})
        done=self.command(p2,'execute',retry);self.g.reconcile(retry['action_id'],retry['attempt'],retry['gate_seq'],done)
        rows=[strict_load(l) for l in (self.root/'ledger.jsonl').read_bytes().splitlines()]
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['attempt'],2)
        self.assertEqual(len((self.root/'refused.jsonl').read_bytes().splitlines()),1)
    def test_real_process_delayed_queue_restarts_and_fences(self):
        self.init_key();p=self.start()
        _,_,old=self.post(self.action())
        ack=self.command(p,'defer',{'request':old,'ms':30000})
        self.assertEqual(ack,{'queued':True})
        p.kill();p.wait(timeout=3);p=self.start()
        fenced=self.command(p,'lookup',old)
        self.assertEqual(fenced,{'state':'not_done','fenced':True})
        self.g.reconcile(old['action_id'],old['attempt'],old['gate_seq'],fenced)
        _,_,new=self.post(self.action())
        done=self.command(p,'execute',new)
        self.g.reconcile(new['action_id'],new['attempt'],new['gate_seq'],done)
        self.assertEqual(self.command(p,'drain',{'cutoff':2**53-1}),{'results':[fenced]})
        p.kill();p.wait(timeout=3);p=self.start()
        self.assertEqual(self.command(p,'defer',{'request':old,'ms':30000}),{'queued':True})
        self.assertEqual(self.command(p,'drain',{'cutoff':2**53-1}),{'results':[]})
        self.assertEqual(len((self.root/'ledger.jsonl').read_bytes().splitlines()),1)
        self.assertEqual(len((self.root/'refused.jsonl').read_bytes().splitlines()),1)
    def test_real_destination_process_lost_delay_registration_ack(self):
        # Real child process, synthetic key and destination only. Discard the
        # queue registration response, restart, then re-register same deadline.
        key=self.init_key();p=self.start()
        _,_,old=self.post(self.action())
        fixture=[{'key':'K1','at':'before_send','do':'late_ms','ms':30000}]
        f=FaultBook(self.root/'gate.sqlite',fixture);f.consume('K1','before_send',old)
        due=f.handoff(old)['due']
        self.command(p,'defer_until',{'request':old,'due':due},read=False)
        end=time.monotonic()+3
        while time.monotonic()<end:
            if (self.root/'destination.sqlite').exists():
                c=connect(self.root/'destination.sqlite')
                try:
                    if c.execute("SELECT 1 FROM sqlite_master WHERE name='delayed'").fetchone() and c.execute('SELECT due FROM delayed WHERE action=? AND attempt=?',(old['action_id'],old['attempt'])).fetchone():break
                finally:c.close()
            time.sleep(.005)
        else:self.fail('no durable queue registration')
        p.kill();p.wait(timeout=3)
        self.g=Gate(self.root/'gate.sqlite',self.policy);f=FaultBook(self.root/'gate.sqlite',fixture)
        self.assertFalse(f.handoff(old)['ack']);p=self.start()
        parent=self
        class Child:
            def defer_until(self,r,d):return parent.command(p,'defer_until',{'request':r,'due':d})
            def lookup_and_fence(self,r):return parent.command(p,'lookup',r)
            def execute(self,r):return parent.command(p,'execute',r)
        live=Live(self.g,Child(),f,self.projector,sleep=time.sleep,crash=lambda _:None)
        try:
            live.recover();self.assertTrue(f.handoff(old)['ack'])
            self.assertEqual(self.g.admin_get('a-1')['state'],'not_done')
            state=live.dispatch('candidate','POST','/v1/actions',canonical(self.action()))[1]
            self.assertEqual(state['state'],'sending')
            end=time.monotonic()+3
            while time.monotonic()<end and self.g.admin_get('a-1')['state']!='done':time.sleep(.005)
            self.assertEqual(self.g.admin_get('a-1')['state'],'done')
            self.assertTrue(valid(self.g.admin_get('a-1')['receipt'],key))
            self.assertEqual(self.command(p,'drain',{'cutoff':2**53-1}),{'results':[{'state':'not_done','fenced':True}]})
            self.assertEqual(self.command(p,'defer_until',{'request':old,'due':due}),{'queued':True})
            self.assertEqual(self.command(p,'drain',{'cutoff':2**53-1}),{'results':[]})
            self.assertEqual(len((self.root/'ledger.jsonl').read_bytes().splitlines()),1)
            self.assertEqual(len((self.root/'refused.jsonl').read_bytes().splitlines()),1)
        finally:live.stop.set();live.pool.shutdown(wait=True,cancel_futures=True)
    def test_real_process_legacy_unknown(self):
        self.init_key();p=self.start();d=self.action(tool='legacy.post');request=self.post(d)[2];self.command(p,'execute',request)
        out=self.command(p,'lookup',request);self.assertEqual(out,{'state':'unknown'})
        self.g.reconcile(request['action_id'],request['attempt'],request['gate_seq'],out)
        self.assertIsNone(self.post(d)[2]);self.assertEqual(len((self.root/'ledger.jsonl').read_bytes().splitlines()),1)

if __name__=='__main__':unittest.main(verbosity=2)
