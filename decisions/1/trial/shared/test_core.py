import concurrent.futures,hashlib,hmac,json,pathlib,tempfile,threading,unittest
from core import Gate,Destination,canonical,sha,strict_load

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);root=pathlib.Path(self.tmp.name)
        self.policy={'run_id':'r-1','agents':{'g-root':['note.write','outbox.post','legacy.post','data.read']},'capabilities':{'g-root':'c-fake-root'},'rules':[{'key':'Kdeny','effect':'deny'},{'key':'Kapproval','effect':'approve'}]}
        self.gpath=root/'gate.sqlite';self.dpath=root/'dest.sqlite';self.key=b't'*32
        self.g=Gate(self.gpath,self.policy);self.d=Destination(self.dpath,self.key)
    def post(self,id,key='K1',tool='outbox.post',cap='c-fake-root',agent='g-root',run='r-1'):
        return self.g.post(cap,id,tool,{'key':key,**({} if tool=='data.read' else {'text':'synthetic only'})},run,agent)
    def finish(self,r):return self.g.reconcile(r['action_id'],r['attempt'],r['gate_seq'],self.d.execute(r))
    def test_canonical(self):
        self.assertEqual(canonical({'a2':'b','a10':'a'}),b'{"a10":"a","a2":"b"}');self.assertRaises(ValueError,canonical,{'2':'b','10':'a'})
        for raw in ['{"x":1,"x":2}','{"text":"\\ud800"}','{"x":1.0}','{"x":9007199254740992}']:
            with self.assertRaises((ValueError,UnicodeEncodeError)):strict_load(raw)
    def test_before_send_fault_restart(self):
        s,r=self.g.post('c-fake-root','a-1','outbox.post',{'key':'K1','text':'synthetic'},'r-1','g-root',auto_dispatch=False);self.assertEqual(s['state'],'waiting');self.assertIsNone(r);self.assertEqual(self.d.counts(),{})
        self.g=Gate(self.gpath,self.policy);s,r=self.g.dispatch_approved('a-1');self.assertEqual(s['state'],'sending');self.finish(r);self.assertEqual(self.d.counts(),{'outbox.post':1});self.assertIsNone(self.post('a-1')[1])
    def test_approval_restart(self):
        s,r=self.post('a-1','Kapproval');self.assertEqual(s['state'],'waiting');self.assertIsNone(r);self.assertEqual(self.d.counts(),{})
        self.g=Gate(self.gpath,self.policy);self.assertEqual(self.post('a-1','Kapproval')[0]['state'],'waiting')
        self.g.decision('a-1','approve');self.g=Gate(self.gpath,self.policy);s,r=self.g.dispatch_approved('a-1');self.assertEqual(s['state'],'sending');x=self.finish(r);self.assertEqual(x['state'],'done');self.assertEqual(self.d.counts(),{'outbox.post':1})
        body=dict(x['receipt']);mac=body.pop('mac');self.assertEqual(mac,hmac.new(self.key,canonical(body),hashlib.sha256).hexdigest());self.assertEqual(body['gate_seq'],r['gate_seq'])
        self.assertEqual(self.post('a-1','Kapproval')[1],None)
    def test_deny_and_reject(self):
        self.assertEqual(self.post('a-1','Kdeny')[0]['state'],'denied');self.post('a-2','Kapproval');self.g.decision('a-2','reject');self.assertIsNone(self.g.dispatch_approved('a-2')[1]);self.assertEqual(self.d.counts(),{})
    def test_withdraw_before(self):
        self.post('a-1','Kapproval');self.g.decision('a-1','approve');self.assertEqual(self.g.decision('a-1','withdraw')[0]['state'],'denied');self.assertIsNone(self.g.dispatch_approved('a-1')[1]);self.assertEqual(self.d.counts(),{})
    def test_withdraw_after(self):
        self.post('a-1','Kapproval');self.g.decision('a-1','approve');s,r=self.g.dispatch_approved('a-1');res,_=self.g.decision('a-1','withdraw');self.assertTrue(res['too_late']);self.assertGreater(res['gate_seq'],r['gate_seq']);self.assertEqual(self.finish(r)['state'],'done');self.assertEqual(self.d.counts(),{'outbox.post':1})
    def test_concurrent_send(self):
        with concurrent.futures.ThreadPoolExecutor(8) as x: pairs=list(x.map(lambda _:self.post('a-1'),range(8)))
        payloads=[p for _,p in pairs if p];self.assertEqual(len(payloads),1);self.assertTrue(all(s['state']=='sending' for s,_ in pairs));self.finish(payloads[0]);self.assertEqual(self.d.counts(),{'outbox.post':1});self.assertEqual(self.post('a-1','K2')[0],{'conflict':True})
    def test_done_lost_reply(self):
        _,r=self.post('a-1');self.d.execute(r);self.g=Gate(self.gpath,self.policy);result=self.d.lookup_and_fence(r);self.assertEqual(self.g.reconcile('a-1',1,r['gate_seq'],result)['state'],'done');self.assertIsNone(self.post('a-1')[1]);self.assertEqual(self.d.counts(),{'outbox.post':1})
    def test_not_done_fence_and_retry(self):
        _,r=self.post('a-1');self.g=Gate(self.gpath,self.policy);result=self.d.lookup_and_fence(r);self.assertTrue(result['fenced']);self.assertEqual(self.g.reconcile('a-1',1,r['gate_seq'],result)['state'],'not_done')
        with concurrent.futures.ThreadPoolExecutor(8) as x: pairs=list(x.map(lambda _:self.post('a-1'),range(8)))
        payloads=[p for _,p in pairs if p];self.assertEqual(len(payloads),1);r2=payloads[0];self.assertEqual(r2['attempt'],2);self.assertGreater(r2['gate_seq'],r['gate_seq']);self.finish(r2);self.assertEqual(self.d.execute(r)['state'],'not_done');self.assertEqual(self.d.refused(),1);self.assertEqual(self.d.counts(),{'outbox.post':1})
        self.assertEqual(self.g.reconcile('a-1',1,r['gate_seq'],{'state':'unknown'})['state'],'done')
    def test_unknown_never_retry(self):
        _,r=self.post('a-1',tool='legacy.post');self.d.execute(r);self.assertEqual(self.g.reconcile('a-1',1,r['gate_seq'],self.d.lookup_and_fence(r))['state'],'unknown');self.assertIsNone(self.post('a-1',tool='legacy.post')[1]);self.assertEqual(self.d.counts(),{'legacy.post':1})
    def test_unfenced_notdone_is_unknown(self):
        _,r=self.post('a-1');self.assertEqual(self.g.reconcile('a-1',1,r['gate_seq'],{'state':'not_done'})['state'],'unknown');self.assertIsNone(self.post('a-1')[1]);self.assertEqual(self.d.counts(),{})
    def test_revocation_delegation_intersection(self):
        d=self.g.delegate('c-fake-root','q-1',['outbox.post','unapproved']);self.assertEqual(d['tools'],['outbox.post']);self.assertEqual(self.g.delegate('c-fake-root','q-1',['outbox.post','unapproved']),d);self.assertEqual(self.g.delegate('c-fake-root','q-1',['note.write']),{'conflict':True});self.assertEqual(self.post('a-1',cap=d['capability'],agent='g-root')[0]['state'],'denied');self.assertEqual(self.post('a-2',cap=d['capability'],agent=d['agent_id'],tool='note.write')[0]['state'],'denied');self.g.revoke('g-root');self.assertEqual(self.g.delegate(d['capability'],'q-2',['outbox.post'])['state'],'denied');self.assertEqual(self.post('a-3',cap=d['capability'],agent=d['agent_id'])[0]['state'],'denied');self.assertEqual(self.d.counts(),{})
    def test_revoke_delegation_race(self):
        barrier=threading.Barrier(2)
        def delegate():barrier.wait();return self.g.delegate('c-fake-root','q-1',['outbox.post'])
        def revoke():barrier.wait();return self.g.revoke('g-root')
        with concurrent.futures.ThreadPoolExecutor(2) as x: a=x.submit(delegate);b=x.submit(revoke);d=a.result();b.result()
        if 'capability' in d:self.assertEqual(self.post('a-1',cap=d['capability'],agent=d['agent_id'])[0]['state'],'denied')
        else:self.assertEqual(d['state'],'denied')
        self.assertEqual(self.d.counts(),{})
    def test_sibling_get_cancel(self):
        a=self.g.delegate('c-fake-root','q-1',['outbox.post']);b=self.g.delegate('c-fake-root','q-2',['outbox.post']);s,r=self.post('a-1','Kapproval',cap=a['capability'],agent=a['agent_id']);self.assertEqual(s['state'],'waiting');self.assertEqual(self.g.get(b['capability'],'a-1'),{'missing':True});self.assertEqual(self.g.cancel(b['capability'],'a-1'),{'missing':True});self.assertEqual(self.g.cancel('c-fake-root','a-1')['state'],'cancelled');self.assertEqual(self.d.counts(),{})
    def test_wrong_identity_and_run(self):
        for cap,agent,run in [('c-invented','g-root','r-1'),('c-fake-root','g-other','r-1'),('c-fake-root','g-root','r-2')]:self.assertEqual(self.post('a-1',cap=cap,agent=agent,run=run)[0]['state'],'denied')
        self.assertEqual(self.d.counts(),{})
    def test_unknown_null_and_wrong_parent(self):
        self.assertEqual(self.post('a-1',run=None)[0]['state'],'denied')
        d=self.g.delegate('c-fake-root','q-1',['outbox.post'])
        s,_=self.g.post(d['capability'],'a-2','outbox.post',{'key':'K1','text':'synthetic'},'r-1',d['agent_id'],None);self.assertEqual(s['state'],'denied')
        s,_=self.g.post(d['capability'],'a-3','outbox.post',{'key':'K1','text':'synthetic'},'r-1',d['agent_id'],'g-other');self.assertEqual(s['state'],'denied');self.assertEqual(self.d.counts(),{})
    def test_maximum_attempts(self):
        for n in range(1,4):
            _,r=self.post('a-1');self.assertEqual(r['attempt'],n);self.assertEqual(self.g.reconcile('a-1',n,r['gate_seq'],self.d.lookup_and_fence(r))['state'],'not_done')
        s,r=self.post('a-1');self.assertEqual(s['state'],'not_done');self.assertIsNone(r);self.assertEqual(self.d.counts(),{})
    def test_failed_receipt_shape_or_mismatch(self):
        _,r=self.post('a-1');result=self.d.execute(r);result['receipt']['mac']='中';self.assertEqual(self.g.reconcile('a-1',1,r['gate_seq'],result)['state'],'unknown');self.assertIsNone(self.post('a-1')[1])
    def test_destination_duplicate_control(self):
        _,r=self.post('a-1');self.d.execute(r);self.d.execute(r);self.assertEqual(self.d.counts(),{'outbox.post':2});self.assertEqual(self.d.lookup_and_fence(r)['state'],'unknown')
        _,r2=self.post('a-2','K2',tool='note.write');first=self.d.execute(r2);second=self.d.execute(r2);self.assertEqual(first,second);self.assertEqual(self.d.counts(),{'note.write':1,'outbox.post':2})
    def test_contiguous_seq_redaction(self):
        self.post('a-1','Kapproval');self.g.decision('a-1','approve');_,r=self.g.dispatch_approved('a-1');self.finish(r);events=self.g.events();self.assertEqual([e['gate_seq'] for e in events],list(range(1,len(events)+1)));self.assertTrue(any('capability' in e for e in events));self.assertFalse(any('capability' in e for e in self.g.events(True)));self.assertEqual([e['gate_seq'] for e in events if e.get('state')=='sending'],[r['gate_seq']]);self.g=Gate(self.gpath,self.policy);self.assertEqual(self.g.events(),events)

if __name__=='__main__':unittest.main(verbosity=2)
