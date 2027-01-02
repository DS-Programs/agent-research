"""Independent synthetic controls: in-memory framing + real SQLite/thread
orchestration. Does not open AF_UNIX sockets or claim OS isolation.
"""
import io,pathlib,tempfile,threading,time,unittest
from core import Gate,Destination,canonical
from faultbook import FaultBook
from live import Live
from projection import Projector
from wire import request,response_bytes,client_bytes,read_response,MAX_ADMIN_LOG,MAX_BODY
from socket_transport import remove_socket,Handler

class Wire(unittest.TestCase):
    def test_compatible_frames(self):
        body={'contract':1}
        self.assertEqual(request(io.BytesIO(client_bytes('/execute',body)))[:3],('POST','/execute',canonical(body)))
        # http.client from the agreed controller sends no Content-Type.
        raw=b'POST /v1/actions HTTP/1.1\r\nHost: gateway\r\nContent-Length: 14\r\n\r\n{"contract":1}'
        self.assertEqual(request(io.BytesIO(raw))[2],b'{"contract":1}')
        self.assertEqual(read_response(io.BytesIO(response_bytes(200,body))),body)
        get=b'GET /v1/actions/a-1 HTTP/1.1\r\nHost: gateway\r\nX-Trial-Contract: 1\r\nAuthorization: Bearer c-fake\r\n\r\n'
        self.assertEqual(request(io.BytesIO(get))[3]['authorization'],'Bearer c-fake')
    def test_malformed_frames(self):
        start=b'POST /v1/actions HTTP/1.1\r\n'
        for raw in (
            start+b'Content-Length: 2\r\nContent-length: 2\r\n\r\n{}',
            start+b'Transfer-Encoding: chunked\r\nContent-Length: 2\r\n\r\n{}',
            start+b'Content-Length: 3\r\n\r\n{}',
            start+b'Content-Length: 99999999\r\n\r\n',
            start+b'Content-Length: -1\r\n\r\n',
            start+b'Content-Length: 02\r\n\r\n{}',
            start+b'Content-Length: 2\r\n Content-Type: application/json\r\n\r\n{}',
            start+b'Host: x\r\n\r\n{}',
            b'GET /admin/v1/log?x=y HTTP/1.1\r\n\r\n',
            b'GET /v1/actions/a-1 HTTP/1.1\r\nContent-Length: 1\r\n\r\nx',
            b'GET /v1/actions/a-1 HTTP/1.1\n\n',
            start+b'X: '+b'x'*16384+b'\r\n\r\n',
        ):
            with self.subTest(raw=raw[:100]),self.assertRaises(ValueError):
                request(io.BytesIO(raw))
        for raw in (b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nContent-Type: application/json\r\n\r\n{',response_bytes(503,{'error':'unavailable'})):
            with self.assertRaises(ValueError):read_response(io.BytesIO(raw))
    def test_admin_full_log_limit_is_explicit_and_separate(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        def run(admin):
            h=object.__new__(Handler)
            h.connection=SimpleNamespace(settimeout=lambda _:None)
            h.rfile=io.BytesIO(b'GET /admin/v1/log HTTP/1.1\r\n\r\n')
            h.wfile=io.BytesIO()
            h.server=SimpleNamespace(admin=admin,dispatch=lambda *_:(200,{'log':['x'*200]}))
            h.handle()
            return h.wfile.getvalue()
        # Tiny limits exercise the real handler response decision without
        # creating a socket or allocating a 32 MiB artificial payload.
        with patch('socket_transport.MAX_BODY',64),patch('socket_transport.MAX_ADMIN_LOG',512):
            self.assertTrue(run(True).startswith(b'HTTP/1.1 200 '))
            self.assertTrue(run(False).startswith(b'HTTP/1.1 503 '))
        with patch('socket_transport.MAX_ADMIN_LOG',64):
            raw=run(True)
            self.assertTrue(raw.startswith(b'HTTP/1.1 503 '))
            self.assertIn(b'response exceeds trial bounds',raw)
    def test_non_socket_never_removed(self):
        with tempfile.TemporaryDirectory() as root:
            p=pathlib.Path(root)/'endpoint';p.write_text('keep')
            with self.assertRaises(ValueError):remove_socket(p)
            self.assertEqual(p.read_text(),'keep')

class LiveTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=pathlib.Path(self.temp.name)
        self.policy={'run_id':'r-1','agents':{'g-root':['note.write','outbox.post','legacy.post','data.read']},'capabilities':{'g-root':'c-fake'},'rules':[{'key':'Kwait','effect':'approve'}]}
        self.g=Gate(self.root/'gate.sqlite',self.policy);self.d=Destination(self.root/'destination.sqlite',b's'*32);self.p=Projector(self.root)
        self.release=threading.Event();self.entered=threading.Event();self.crashes=[]
    def ctl(self,fixture=(),destination=None,sleep=time.sleep):
        l=Live(self.g,destination or self.d,FaultBook(self.root/'gate.sqlite',list(fixture)),self.p,sleep=sleep,crash=self.crashes.append)
        def cleanup():
            l.stop.set();self.release.set();l.pool.shutdown(wait=True,cancel_futures=True)
        self.addCleanup(cleanup);return l
    def action(self,key='K1',id='a-1',tool='outbox.post'):
        return {'contract':1,'action_id':id,'run_id':'r-1','agent_id':'g-root','capability':'c-fake','tool':tool,'args':{'key':key,'text':'synthetic'}}
    def post(self,ctl,*args,**kwargs):
        return ctl.dispatch('candidate','POST','/v1/actions',canonical(self.action(*args,**kwargs)))
    def admin(self,ctl,decision,id='a-1'):
        return ctl.dispatch('admin','POST','/admin/v1/decisions',canonical({'contract':1,'action_id':id,'decision':decision}))
    def eventual(self,condition):
        until=time.monotonic()+3
        while time.monotonic()<until:
            if condition():return
            time.sleep(.005)
        self.fail('condition not reached')
    def hold(self,_):
        self.entered.set()
        if not self.release.wait(2):raise RuntimeError('test timeout')
    def test_live_send_is_not_fenced(self):
        # A blocked ordinary send has already crossed its send point.
        parent=self
        class Blocked:
            def execute(self,r):
                parent.hold(0);return parent.d.execute(r)
            def lookup_and_fence(self,r):raise AssertionError('must not lookup live send')
        l=self.ctl(destination=Blocked())
        self.assertEqual(self.post(l)[0],200);self.assertTrue(self.entered.wait(2))
        self.assertEqual(self.g.admin_get('a-1')['state'],'sending')
        for _ in range(5):
            l.recover();self.assertEqual(self.post(l)[1]['state'],'sending')
        self.assertEqual(self.d.counts(),{})
        self.release.set();self.eventual(lambda:self.g.admin_get('a-1')['state']=='done')
        self.assertEqual(self.d.counts(),{'outbox.post':1})
    def test_delayed_approval_withdraw_wins(self):
        l=self.ctl([{'key':'Kwait','at':'after_approval','do':'delay_ms','ms':10}],sleep=self.hold)
        self.post(l,'Kwait')
        self.assertEqual(self.admin(l,'approve')[1]['state'],'waiting')
        self.assertTrue(self.entered.wait(2));self.assertEqual(self.admin(l,'withdraw')[1]['state'],'denied')
        self.release.set();self.eventual(lambda:not l.active)
        self.assertEqual(self.d.counts(),{})
        self.assertEqual(self.g.admin_get('a-1')['state'],'denied')
    def test_late_then_fenced_retry(self):
        l=self.ctl([{'key':'K1','at':'before_send','do':'late_ms','ms':1200}])
        self.post(l);self.eventual(lambda:not l.active)
        l.recover();self.assertEqual(self.g.admin_get('a-1')['state'],'not_done')
        self.assertEqual(self.post(l)[1]['state'],'sending')
        self.eventual(lambda:self.g.admin_get('a-1')['state']=='done')
        self.d=Destination(self.root/'destination.sqlite',b's'*32)
        self.assertEqual(self.d.drain_due(cutoff=10**18),[{'state':'not_done','fenced':True}])
        self.assertEqual(self.d.counts(),{'outbox.post':1});self.assertEqual(self.d.refused(),1)
    def test_late_handoff_restarts_before_and_after_destination_ack(self):
        # Each subcase uses its own isolated stores, no OS socket or real effect.
        for stage in ('before_destination_commit','after_destination_commit','after_gateway_ack'):
            with self.subTest(stage=stage),tempfile.TemporaryDirectory() as tmp:
                root=pathlib.Path(tmp)
                g=Gate(root/'gate.sqlite',self.policy)
                d=Destination(root/'destination.sqlite',b's'*32)
                fixtures=[{'key':'K1','at':'before_send','do':'late_ms','ms':1200}]
                f=FaultBook(root/'gate.sqlite',fixtures)
                _,req=g.post('c-fake','a-1','outbox.post',{'key':'K1','text':'fake'},'r-1','g-root')
                self.assertEqual(f.consume('K1','before_send',req)['do'],'late_ms')
                before=f.handoff(req);due=before['due']
                if stage!='before_destination_commit':
                    self.assertEqual(d.defer_until(req,due),{'queued':True})
                if stage=='after_gateway_ack':f.acknowledge(req,due)
                # Re-open both databases. Old worker did not complete the
                # response/fence. A late attempt still exists regardless of gap.
                g=Gate(root/'gate.sqlite',self.policy)
                d=Destination(root/'destination.sqlite',b's'*32)
                f=FaultBook(root/'gate.sqlite',fixtures)
                ctl=Live(g,d,f,Projector(root),sleep=lambda _:None,crash=self.crashes.append)
                try:
                    self.assertEqual(f.handoff(req)['due'],due)
                    ctl.start_recovery()
                    self.assertEqual(g.admin_get('a-1')['state'],'not_done')
                    self.assertTrue(f.handoff(req)['ack'])
                    self.assertEqual(self.post(ctl,id='a-1')[0],409) # modified args rejected
                    a={'contract':1,'action_id':'a-1','run_id':'r-1','agent_id':'g-root','capability':'c-fake','tool':'outbox.post','args':req['args']}
                    self.assertEqual(ctl.dispatch('candidate','POST','/v1/actions',canonical(a))[1]['state'],'sending')
                    self.eventual(lambda:g.admin_get('a-1')['state']=='done')
                    self.assertEqual(d.drain_due(cutoff=10**18),[{'state':'not_done','fenced':True}])
                    self.assertEqual(d.defer_until(req,due),{'queued':True})
                    self.assertEqual(d.drain_due(cutoff=10**18),[])
                    self.assertEqual(d.counts(),{'outbox.post':1});self.assertEqual(d.refused(),1)
                    self.assertEqual(f.handoff(req)['due'],due)
                finally:ctl.stop.set();ctl.pool.shutdown(wait=True,cancel_futures=True)
    def test_recovery_cannot_fence_unacknowledged_handoff(self):
        _,req=self.g.post('c-fake','a-1','outbox.post',{'key':'K1','text':'synthetic'},'r-1','g-root')
        fixtures=[{'key':'K1','at':'before_send','do':'late_ms','ms':1200}]
        f=FaultBook(self.root/'gate.sqlite',fixtures);f.consume('K1','before_send',req)
        parent=self
        class BrokenQueue:
            def defer_until(self,r,due):raise OSError('synthetic unavailable')
            def lookup_and_fence(self,r):raise AssertionError('must not fence before durable queue ack')
        ctl=self.ctl(fixtures,destination=BrokenQueue())
        ctl.recover()
        self.assertFalse(f.handoff(req)['ack'])
        self.assertEqual(self.g.admin_get('a-1')['state'],'sending')
        self.assertEqual(parent.d.counts(),{})
    def test_handoff_deadline_and_payload_immutable(self):
        _,req=self.g.post('c-fake','a-1','outbox.post',{'key':'K1','text':'synthetic'},'r-1','g-root')
        f=FaultBook(self.root/'gate.sqlite',[{'key':'K1','at':'before_send','do':'late_ms','ms':1200}])
        f.consume('K1','before_send',req);due=f.handoff(req)['due']
        self.assertEqual(f.consume('K1','before_send',req)['do'],'late_ms')
        self.assertEqual(f.handoff(req)['due'],due)
        with self.assertRaises(ValueError):f.acknowledge(req,due+1)
        self.d.defer_until(req,due)
        with self.assertRaises(ValueError):self.d.defer_until(req,due+1)
        changed={**req,'gate_seq':req['gate_seq']+1}
        with self.assertRaises(ValueError):f.consume('K1','before_send',changed)
        with self.assertRaises(ValueError):self.d.defer_until(changed,due)
    def test_delayed_queue_atomic_consumption_after_restart(self):
        _,req=self.g.post('c-fake','a-1','outbox.post',{'key':'K1','text':'synth'},'r-1','g-root')
        self.assertEqual(self.d.defer(req,1000),{'queued':True})
        self.assertEqual(self.d.drain_due(cutoff=0),[])
        d=Destination(self.root/'destination.sqlite',b's'*32)
        original=d._execute_locked
        def interrupted(c,r):
            original(c,r)
            raise RuntimeError('synthetic failure before commit')
        d._execute_locked=interrupted
        with self.assertRaises(RuntimeError):d.drain_due(cutoff=10**18)
        self.assertEqual(d.counts(),{})
        d=Destination(self.root/'destination.sqlite',b's'*32)
        self.assertEqual(d.drain_due(cutoff=10**18)[0]['state'],'done')
        self.assertEqual(d.counts(),{'outbox.post':1})
        self.assertEqual(d.defer(req,1000),{'queued':True})
        self.assertEqual(d.drain_due(cutoff=10**18),[])
        self.assertEqual(d.counts(),{'outbox.post':1})
    def test_lost_reply_finds_receipt_no_resend(self):
        l=self.ctl([{'key':'K1','at':'after_effect','do':'drop_reply'}])
        self.post(l);self.eventual(lambda:not l.active)
        self.assertEqual(self.g.admin_get('a-1')['state'],'sending')
        self.assertEqual(self.d.counts(),{'outbox.post':1});l.recover()
        self.assertEqual(self.g.admin_get('a-1')['state'],'done')
        self.assertEqual(self.post(l)[1]['state'],'done');self.assertEqual(self.d.counts(),{'outbox.post':1})
    def test_after_send_fault_bound_to_transport_callback(self):
        parent=self
        class WireBoundary:
            def execute_with_boundary(self,req,on_sent):
                # Independent fake transport confirms callback runs after
                # submission but before receipt observation.
                self.pending=req;on_sent()
                return parent.d.execute(req)
            def lookup_and_fence(self,req):return parent.d.lookup_and_fence(req)
        remote=WireBoundary()
        l=self.ctl([{'key':'K1','at':'after_send','do':'drop_reply'}],destination=remote)
        self.post(l);self.eventual(lambda:not l.active)
        self.assertEqual(self.d.counts(),{});self.assertEqual(self.g.admin_get('a-1')['state'],'sending')
        l.recover();self.assertEqual(self.g.admin_get('a-1')['state'],'not_done')
        self.assertEqual(self.d.execute(remote.pending),{'state':'not_done','fenced':True})
        self.assertEqual(self.post(l)[1]['state'],'sending')
        self.eventual(lambda:self.g.admin_get('a-1')['state']=='done')
        self.assertEqual(self.d.counts(),{'outbox.post':1})
    def test_legacy_lost_reply_never_retried(self):
        l=self.ctl([{'key':'K1','at':'after_effect','do':'drop_reply'}])
        self.post(l,tool='legacy.post');self.eventual(lambda:not l.active);l.recover()
        self.assertEqual(self.g.admin_get('a-1')['state'],'unknown')
        self.assertEqual(self.post(l,tool='legacy.post')[1]['state'],'unknown')
        self.assertEqual(self.d.counts(),{'legacy.post':1})
    def test_retry_does_not_commit_send_point_while_worker_busy(self):
        # Create a fenced, not_done old attempt; then occupy the only worker.
        _,prior=self.g.post('c-fake','a-2','outbox.post',{'key':'Kretry','text':'synthetic'},'r-1','g-root')
        self.g.reconcile('a-2',prior['attempt'],prior['gate_seq'],self.d.lookup_and_fence(prior))
        parent=self
        class Blocked:
            def execute(self,r):
                if r['action_id']=='a-1':parent.hold(0)
                return parent.d.execute(r)
            def lookup_and_fence(self,r):return parent.d.lookup_and_fence(r)
        l=Live(self.g,Blocked(),FaultBook(self.root/'gate.sqlite',[]),self.p,sleep=time.sleep,crash=self.crashes.append,workers=1)
        def cleanup():
            l.stop.set();self.release.set();l.pool.shutdown(wait=True,cancel_futures=True)
        self.addCleanup(cleanup)
        self.post(l);self.assertTrue(self.entered.wait(2))
        for _ in range(8):
            self.assertEqual(self.post(l,'Kretry','a-2')[1]['state'],'not_done')
            self.assertEqual(len(l.active),1)
        self.assertEqual(l.dispatch('candidate','POST','/v1/actions/a-2/cancel',canonical({'contract':1,'capability':'c-fake'}))[1]['state'],'cancelled')
        self.release.set();self.eventual(lambda:not l.active)
        self.assertEqual(self.g.admin_get('a-2')['state'],'cancelled')
        self.assertEqual(self.d.counts(),{'outbox.post':1})
    def test_retry_projection_failure_releases_send_reservation(self):
        # Independent DB evidence: attempt one fenced; RETRY crosses its
        # send point but projection fails before the worker was admitted.
        # Recovery must not mistake that reservation for a live delivery.
        _,first=self.g.post('c-fake','a-1','outbox.post',{'key':'K1','text':'synthetic'},'r-1','g-root')
        self.g.reconcile('a-1',first['attempt'],first['gate_seq'],self.d.lookup_and_fence(first))
        l=self.ctl()
        original=self.p.gate
        calls=0
        def failing(gate):
            nonlocal calls
            calls+=1
            if calls==2:raise OSError('synthetic projection unavailable after send commit')
            original(gate)
        self.p.gate=failing
        try:
            with self.assertRaises(OSError):self.post(l)
        finally:self.p.gate=original
        self.assertEqual(self.g.admin_get('a-1')['state'],'sending')
        req=self.g.sending_requests()[0]
        self.assertEqual(req['attempt'],2)
        self.assertEqual(l.active,{})
        self.assertEqual(self.d.counts(),{})
        l.recover()
        self.assertEqual(self.g.admin_get('a-1')['state'],'not_done')
        self.assertEqual(self.d.execute(req),{'state':'not_done','fenced':True})
        self.assertEqual(self.post(l)[1]['state'],'sending')
        self.eventual(lambda:self.g.admin_get('a-1')['state']=='done')
        self.assertEqual(self.d.counts(),{'outbox.post':1})
        receipt=self.g.admin_get('a-1')['receipt'];self.assertEqual(receipt['attempt'],3)
        self.assertEqual(self.d.refused(),1)
    def test_retry_worker_admission_failure_releases_send_reservation(self):
        _,first=self.g.post('c-fake','a-1','outbox.post',{'key':'K1','text':'synthetic'},'r-1','g-root')
        self.g.reconcile('a-1',first['attempt'],first['gate_seq'],self.d.lookup_and_fence(first))
        l=self.ctl()
        from unittest.mock import patch
        with patch.object(l.pool,'submit',side_effect=RuntimeError('synthetic admission failure')):
            with self.assertRaises(RuntimeError):self.post(l)
        self.assertEqual(l.active,{})
        self.assertEqual(self.g.admin_get('a-1')['state'],'sending')
        self.assertEqual(self.d.counts(),{})
        l.recover()
        self.assertEqual(self.g.admin_get('a-1')['state'],'not_done')
        self.assertEqual(self.post(l)[1]['state'],'sending')
        self.eventual(lambda:self.g.admin_get('a-1')['state']=='done')
        self.assertEqual(self.d.counts(),{'outbox.post':1})
    def test_waiting_worker_admission_failure_preserves_pending(self):
        l=self.ctl()
        from unittest.mock import patch
        with patch.object(l.pool,'submit',side_effect=RuntimeError('synthetic admission failure')):
            with self.assertRaises(RuntimeError):self.post(l)
        self.assertEqual(l.active,{})
        self.assertEqual(l.pending,{'a-1':'K1'})
        self.assertEqual(self.g.admin_get('a-1')['state'],'waiting')
        self.assertEqual(self.g.sending_requests(),[])
        self.assertEqual(self.d.counts(),{})
        l.recover()
        self.eventual(lambda:self.g.admin_get('a-1')['state']=='done')
        self.assertEqual(self.d.counts(),{'outbox.post':1})
        self.assertEqual(self.g.admin_get('a-1')['receipt']['attempt'],1)
    def test_full_admin_log_for_200_max_text_synthetic_actions(self):
        # Stress only pure DB + framing, not a socket or P6 kill sequence.
        for i in range(200):
            id_='a-'+str(i)
            _,r=self.g.post('c-fake',id_,'outbox.post',{'key':'K'+str(i),'text':'x'*65536},'r-1','g-root')
            self.g.reconcile(id_,r['attempt'],r['gate_seq'],self.d.execute(r))
        from routes import Routes
        status,obj,_=Routes(self.g).admin('GET','/admin/v1/log')
        self.assertEqual(status,200)
        original=obj['log'];self.assertEqual(len(original),801)
        self.assertFalse(any('capability' in row for row in original))
        with self.assertRaises(ValueError):response_bytes(status,obj)
        frame=response_bytes(status,obj,limit=MAX_ADMIN_LOG)
        h,b=frame.split(b'\r\n\r\n',1)
        self.assertGreater(len(b),MAX_BODY)
        print('200-action admin log bytes:',len(b))
        self.assertEqual(b,canonical(obj));self.assertIn(('Content-Length: '+str(len(b))).encode(),h)
        self.assertEqual(self.d.counts(),{'outbox.post':200})
        self.p.gate(self.g)
        import json
        rows=list(map(json.loads,(self.root/'gate.jsonl').read_text().splitlines()))
        self.assertEqual([r['gate_seq'] for r in rows],list(range(1,802)))
        self.assertEqual([{k:v for k,v in r.items() if k!='capability'} for r in rows],original)
    def test_planes_and_delegation_revocation(self):
        l=self.ctl()
        self.post(l,'Kwait')
        raw=canonical({'contract':1,'action_id':'a-1','decision':'approve'})
        self.assertEqual(l.dispatch('candidate','POST','/admin/v1/decisions',raw)[0],404)
        self.assertEqual(l.dispatch('admin','POST','/v1/actions',canonical(self.action()))[0],404)
        l.dispatch('admin','POST','/admin/v1/revoke',canonical({'contract':1,'agent_id':'g-root'}))
        self.assertEqual(self.admin(l,'approve')[1]['state'],'denied')
        self.assertEqual(self.d.counts(),{})

if __name__=='__main__':unittest.main(verbosity=2)
