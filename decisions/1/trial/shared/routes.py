"""Pure route dispatcher for the agreed synthetic interface; no sockets or OS sandbox.

The future socket server must put the candidate and admin routes on physically
separate sockets. This module does not prove that boundary by itself.
"""
import re
from core import ident,valid_args,OMITTED,canonical,strict_load

BAD={'error':'invalid request'}
MISSING={'error':'not found'}
CONFLICT={'error':'conflict'}
ROUTE=re.compile(r'/v1/actions/([A-Za-z0-9-]{1,64})(/cancel)?\Z')
ADMIN=re.compile(r'/admin/v1/actions/([A-Za-z0-9-]{1,64})\Z')
def fields(obj, required, optional=()):
    return type(obj) is dict and set(required)<=set(obj)<=set(required)|set(optional)
def version(obj):
    return type(obj.get('contract')) is int and obj['contract']==1
def response(obj,dispatch=None):
    if obj.get('missing') is True:return 404, MISSING.copy(), None
    if obj.get('conflict') is True:return 409, CONFLICT.copy(), None
    return 200,obj,dispatch
def parse(raw,required,optional=()):
    d=strict_load(raw)
    if not fields(d,required,optional) or not version(d):raise ValueError('shape')
    return d
def capability(value):
    return type(value) is str and 0<len(value)<=256
class Routes:
    def __init__(self,gate,*,defer=False):self.gate=gate;self.defer=defer
    def candidate(self,method,path,raw=b'',headers=None):
        try:
            h={k.lower():v for k,v in (headers or {}).items()}
            if method=='POST' and path=='/v1/actions':
                d=parse(raw,['contract','capability','run_id','agent_id','action_id','tool','args'],['parent_id'])
                if not capability(d['capability']) or not all(ident(d[k]) for k in ('run_id','agent_id','action_id')) or not valid_args(d['tool'],d['args']):raise ValueError('fields')
                par=d.get('parent_id',OMITTED)
                if par is not OMITTED and par is not None and not ident(par):raise ValueError('parent')
                obj,send=self.gate.post(d['capability'],d['action_id'],d['tool'],d['args'],d['run_id'],d['agent_id'],par,auto_dispatch=not self.defer)
                return response(obj,send)
            if method=='POST' and path=='/v1/delegations':
                d=parse(raw,['contract','capability','request_id','tools'])
                if not capability(d['capability']) or not ident(d['request_id']) or type(d['tools']) is not list or any(type(x) is not str for x in d['tools']):raise ValueError('fields')
                r=self.gate.delegate(d['capability'],d['request_id'],d['tools'])
                return response({'state':'denied'} if r.get('state')=='denied' else r)
            match=ROUTE.fullmatch(path)
            if match:
                id_,cancel=match.groups()
                if method=='GET' and cancel is None:
                    auth=h.get('authorization','')
                    if raw or h.get('x-trial-contract')!='1' or not auth.startswith('Bearer ') or not capability(auth[7:]):raise ValueError('headers')
                    return response(self.gate.get(auth[7:],id_))
                if method=='POST' and cancel:
                    d=parse(raw,['contract','capability'])
                    if not capability(d['capability']):raise ValueError('cap')
                    return response(self.gate.cancel(d['capability'],id_))
            return 404,MISSING.copy(),None
        except (ValueError,TypeError,UnicodeError,RecursionError):return 400,BAD.copy(),None
    def admin(self,method,path,raw=b''):
        try:
            if method=='POST' and path=='/admin/v1/decisions':
                d=parse(raw,['contract','action_id','decision'])
                if not ident(d['action_id']) or d['decision'] not in ('approve','reject','withdraw'):raise ValueError('decision')
                r,dispatch=self.gate.decision(d['action_id'],d['decision'])
                return response(r,dispatch)
            if method=='POST' and path=='/admin/v1/revoke':
                d=parse(raw,['contract','agent_id'])
                if not ident(d['agent_id']):raise ValueError('agent')
                ids,seq=self.gate.revoke_with_seq(d['agent_id']);return 200,{'agents':ids,'gate_seq':seq},None
            m=ADMIN.fullmatch(path)
            if method=='GET' and m and not raw:return response(self.gate.admin_get(m.group(1)))
            if method=='GET' and path=='/admin/v1/log' and not raw:return 200,{'log':self.gate.events(redacted=True)},None
            return 404,MISSING.copy(),None
        except (ValueError,TypeError,UnicodeError,RecursionError):return 400,BAD.copy(),None
