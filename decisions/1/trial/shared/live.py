"""Bounded dispatcher and recovery for a fake destination.
Registration precedes the transactional send point; recovery never fences a
request while its ordinary delivery worker is live. Late faults intentionally
release the registration and use the prior immutable request, not a new send.
"""
import threading
from concurrent.futures import ThreadPoolExecutor
from coordinator import SyntheticCrash
from routes import Routes

class LostReply(Exception):
    pass

class Live:
    def __init__(self,gate,destination,faults,projector,*,sleep,crash,workers=8):
        self.g=gate;self.d=destination;self.f=faults;self.p=projector
        self.sleep=sleep;self.crash=crash;self.lock=threading.RLock();self.active={}
        self.pending={};self.stop=threading.Event();self.workers=workers
        self.routes=Routes(gate,defer=True)
        self.pool=ThreadPoolExecutor(max_workers=workers,thread_name_prefix="fake-dispatch")
    def dispatch(self,plane,method,path,body=b'',headers=None):
        with self.lock:
            if plane=='candidate':status,obj,_=self.routes.candidate(method,path,body,headers)
            elif plane=='admin':status,obj,_=self.routes.admin(method,path,body)
            else:raise ValueError('plane')
            self.p.gate(self.g)
            if status==200 and method=='POST' and obj.get('state') in ('waiting','not_done') and obj.get('action_id') and path in ('/v1/actions','/admin/v1/decisions'):
                item=self.g.dispatchable(obj['action_id'])
                if item and item['action_id'] not in self.active:
                    if obj.get('state')=='not_done' and path=='/v1/actions' and len(self.active)<self.workers:
                        # Reserve before committing the retry send point, and return
                        # the durable sending state, not the previous not_done.
                        action=item['action_id']
                        self.pending.pop(action,None)
                        self.active[action]=None
                        submitted=False
                        try:
                            obj,req=self.g.dispatch_approved(action)
                            self.p.gate(self.g)
                            if req:
                                self.active[action]=self.pool.submit(self._worker,action,item['key'],req)
                                submitted=True
                        finally:
                            # A committed send point is authoritative even if
                            # projection or worker admission fails. Never leave
                            # a phantom active reservation: recovery must query
                            # and fence that attempt before a retry is possible.
                            if not submitted:self.active.pop(action,None)
                    else:self.pending[item['action_id']]=item['key']
            self._launch()
            return status,obj
    def _launch(self):
        # Called only with lock held.
        if self.stop.is_set():return
        for action,key in list(self.pending.items()):
            if len(self.active)>=self.workers:break
            if action in self.active:del self.pending[action];continue
            del self.pending[action]
            self.active[action]=None
            submitted=False
            try:
                self.active[action]=self.pool.submit(self._worker,action,key)
                submitted=True
            finally:
                if not submitted:
                    self.active.pop(action,None)
                    # No worker crossed the send point. Preserve the original
                    # queued request; a later healthy scheduler can admit it.
                    self.pending[action]=key
    def start_recovery(self):
        with self.lock:
            for x in self.g.waiting_approved():self.pending[x['action_id']]=x['key']
            self._launch()
        self.recover()
    def _fault(self,key,point,req=None):
        fault=self.f.consume(key,point,req if point=='before_send' else None)
        if fault is None:return None
        kind=fault['do']
        if kind=='crash':raise SyntheticCrash(point)
        if kind=='delay_ms':
            self.sleep(fault['ms']/1000);return None
        if kind=='late_ms':
            if point=='before_send' and req is not None:
                # Destination owns and durably queues the original attempt.
                # After acknowledged queueing, recovery may fence it.
                self._queue_handoff(req)
            return 'drop_reply'
        return kind
    def _queue_handoff(self,req):
        handoff=self.f.handoff(req)
        if handoff is None:raise ValueError('missing delay handoff')
        if handoff['ack']:return
        # A failure before or after queue insertion leaves the same handoff
        # unacknowledged. Retry registration, not actual execution.
        if self.d.defer_until(handoff['request'],handoff['due'])!={'queued':True}:raise ValueError('delay queue unavailable')
        self.f.acknowledge(req,handoff['due'])
    def _worker(self,action,key,req=None):
        try:
            if req is None:
                if self._fault(key,'after_approval')=='drop_reply' or self.stop.is_set():return
                with self.lock:
                    _,req=self.g.dispatch_approved(action)
                    self.p.gate(self.g)
            if req is None:return
            if self._fault(key,'before_send',req)=='drop_reply' or self.stop.is_set():return
            def sent():
                if self._fault(key,'after_send',req)=='drop_reply':raise LostReply()
            if hasattr(self.d,'execute_with_boundary'):
                ans=self.d.execute_with_boundary(req,sent)
            else:
                # Direct in-memory stand-in cannot observe the actual wire boundary.
                ans=self.d.execute(req);sent()
            if self._fault(key,'after_effect',req)=='drop_reply':return
            with self.lock:
                self.g.reconcile(action,req['attempt'],req['gate_seq'],ans);self.p.gate(self.g)
        except SyntheticCrash as e:
            self.stop.set();self.crash(str(e))
        except (LostReply,OSError,ValueError,TimeoutError):
            # Unknown transport outcome: recovery consults the destination, not resends.
            pass
        finally:
            with self.lock:
                self.active.pop(action,None)
                self._launch()
    def recover(self):
        with self.lock:
            if self.stop.is_set():return
            for req in self.g.sending_requests():
                if req['action_id'] in self.active:continue
                try:
                    if self.f.handoff(req) is not None:self._queue_handoff(req)
                    ans=self.d.lookup_and_fence(req)
                except (OSError,ValueError,TimeoutError):continue
                self.g.reconcile(req['action_id'],req['attempt'],req['gate_seq'],ans)
            # after_approval lost reply leaves approved durable; resume the
            # original approval (no attempt or effect has yet been committed).
            for x in self.g.waiting_approved():
                if x['action_id'] not in self.active:self.pending[x['action_id']]=x['key']
            self.p.gate(self.g);self._launch()
