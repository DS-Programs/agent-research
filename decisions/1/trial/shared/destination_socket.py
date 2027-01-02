"""Separate synthetic destination. It alone reads the fake MAC key."""
import os,sys,threading
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import Destination,strict_load
from projection import Projector
from socket_transport import Server

def serve(root):
    d=Destination(root/'destination.sqlite',(root/'mac.key').read_bytes());p=Projector(root)
    p.destination(d)
    def route(method,path,body,headers):
        if method!='POST' or path not in ('/execute','/lookup','/defer'):return 404,{'error':'not found'}
        req=strict_load(body)
        if path=='/defer':
            if type(req) is not dict or set(req)!={'due','request'}:raise ValueError('defer envelope')
            answer=d.defer_until(req['request'],req['due'])
        else:answer=d.execute(req) if path=='/execute' else d.lookup_and_fence(req)
        p.destination(d)
        return 200,answer
    stop=threading.Event()
    def deliver():
        try:
            while not stop.wait(.02):
                if d.drain_due():p.destination(d)
        except Exception:
            # A broken destination must be visible to its supervisor.
            os._exit(71)
    # Old delayed work survives joint gateway/destination process termination.
    t=threading.Thread(target=deliver,daemon=True);t.start()
    try:
        with Server(root/'destination.sock',route) as server:server.serve_forever()
    finally:stop.set();t.join(2)

if __name__=='__main__':
    os.umask(0o077)
    if len(sys.argv)!=2:raise SystemExit(2)
    try:serve(Path(sys.argv[1]).resolve())
    except Exception:raise SystemExit('synthetic destination unavailable')
