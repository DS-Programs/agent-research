"""Bounded, single-request HTTP/1.1 framing for the synthetic Unix sockets.
No TCP, chunking, pipelining, redirect, proxy, or ambient credential support.
"""
import re
from core import canonical, strict_load

MAX_HEADER=16384
MAX_BODY=2*1024*1024
# The full, host-only admin log has a separate bound for the fixed trial.
MAX_ADMIN_LOG=32*1024*1024
TOKEN=re.compile(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
PATH=re.compile(rb"/[A-Za-z0-9/_-]+")
STATUS={200:'OK',400:'Bad Request',404:'Not Found',409:'Conflict',503:'Service Unavailable'}

def headers(stream):
    total=0; result={}
    while True:
        line=stream.readline(MAX_HEADER+1);total+=len(line)
        if total>MAX_HEADER or not line.endswith(b'\r\n'):raise ValueError('header framing')
        if line==b'\r\n':break
        key,sep,val=line[:-2].partition(b':')
        if not sep or not TOKEN.fullmatch(key) or key.lower() in result:raise ValueError('header syntax')
        val=val.strip(b' \t')
        if any(b<32 or b>=127 for b in val):raise ValueError('header bytes')
        result[key.lower()]=val
    if b'transfer-encoding' in result:raise ValueError('unsupported framing')
    raw=result.get(b'content-length',b'0')
    if not re.fullmatch(rb'0|[1-9][0-9]{0,7}',raw):raise ValueError('length')
    n=int(raw)
    if n>MAX_BODY:raise ValueError('body bounds')
    return {k.decode('ascii'):v.decode('ascii') for k,v in result.items()},n

def request(stream):
    first=stream.readline(4097)
    if len(first)>4096 or not first.endswith(b'\r\n'):raise ValueError('request line')
    parts=first[:-2].split(b' ')
    if len(parts)!=3 or parts[0] not in (b'GET',b'POST') or not PATH.fullmatch(parts[1]) or parts[2]!=b'HTTP/1.1':raise ValueError('request line')
    h,n=headers(stream)
    if parts[0]==b'POST' and ('content-length' not in h or h.get('content-type','application/json')!='application/json'):raise ValueError('body headers')
    if parts[0]==b'GET' and n:raise ValueError('GET body')
    body=stream.read(n)
    if len(body)!=n:raise ValueError('truncated')
    return parts[0].decode(),parts[1].decode(),body,h

def response_bytes(status,obj,*,limit=MAX_BODY):
    body=canonical(obj)
    if len(body)>limit:raise ValueError('response bounds')
    return (f'HTTP/1.1 {status} {STATUS[status]}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n'.encode()+body)

def client_bytes(path,obj):
    body=canonical(obj)
    if not PATH.fullmatch(path.encode('ascii')) or len(body)>MAX_BODY:raise ValueError('request bounds')
    return (f'POST {path} HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n'.encode()+body)

def read_response(stream):
    first=stream.readline(1025)
    if first!=b'HTTP/1.1 200 OK\r\n':raise ValueError('destination response')
    h,n=headers(stream)
    if 'content-length' not in h or h.get('content-type')!='application/json':raise ValueError('response type')
    raw=stream.read(n)
    if len(raw)!=n:raise ValueError('truncated response')
    return strict_load(raw)
