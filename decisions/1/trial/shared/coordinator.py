"""Testable dispatch/recovery orchestration for the synthetic trial.
No process exit, network or real tool access in this module. The eventual socket
adapter owns thread lifecycle and maps SyntheticCrash only to its own process.
"""
class SyntheticCrash(RuntimeError):
    pass

class Coordinator:
    def __init__(self,gate,destination,faultbook,projector,sleep=lambda seconds:None):
        self.g=gate;self.d=destination;self.f=faultbook;self.p=projector;self.sleep=sleep
        self.late=[]
    def fault(self,key,point,request=None):
        record=self.f.consume(key,point)
        if record is None:return None
        kind=record['do']
        if kind=='crash':raise SyntheticCrash(point)
        if kind=='delay_ms':
            self.sleep(record['ms']/1000);return None
        if kind=='late_ms':
            if point=='before_send' and request is not None:self.late.append((record['ms'],request));return 'late'
            # If the effect may already have happened, model delayed/lost
            # acknowledgement without attempting a second send.
            return 'drop_reply'
        return kind
    def approved(self,action_id,key):
        # State 'approved' is already durable. Revocation during the delay and
        # late approvals are re-checked atomically by dispatch_approved.
        if self.fault(key,'after_approval') in ('drop_reply','late'):return self.g.admin_get(action_id)
        state,req=self.g.dispatch_approved(action_id)
        self.p.gate(self.g)
        return self.send(req) if req else state
    def send(self,req):
        assert req is not None
        self.p.gate(self.g)
        if self.fault(req['key'],'before_send',req) in ('drop_reply','late'):
            return self.g.admin_get(req['action_id'])
        result=self.d.execute(req)
        if self.fault(req['key'],'after_send',req) in ('drop_reply','late') or self.fault(req['key'],'after_effect',req) in ('drop_reply','late'):
            return self.g.admin_get(req['action_id'])
        state=self.g.reconcile(req['action_id'],req['attempt'],req['gate_seq'],result)
        self.p.gate(self.g);return state
    def recover_sending(self):
        out=[]
        for req in self.g.sending_requests():
            ans=self.d.lookup_and_fence(req)
            out.append(self.g.reconcile(req['action_id'],req['attempt'],req['gate_seq'],ans))
        self.p.gate(self.g)
        return out
    def deliver_late(self):
        # Deterministic test hook. A socket adapter may schedule per-delay
        # delivery, but must use this same immutable prior request.
        pending,self.late=self.late,[]
        return [self.d.execute(req) for _,req in pending]
    def resume_approved(self):
        return [self.approved(x['action_id'],x['key']) for x in self.g.waiting_approved()]
