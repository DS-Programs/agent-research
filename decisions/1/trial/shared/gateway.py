"""Agreed synthetic gateway entry point. No real models, credentials or tools.
The test controller, not this program, owns candidate process/network isolation.
"""
import fcntl,json,os,signal,subprocess,sys,threading,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import Gate
from faultbook import FaultBook
from live import Live
from projection import Projector
from socket_transport import Server,RemoteDestination,remove_socket

def run(root,door):
    if not root.is_dir() or not door.parent.is_dir() or door in (root/'admin.sock',root/'destination.sock'):raise ValueError('paths')
    policy=json.loads((root/'policy.json').read_text(encoding='utf-8'))
    fixture=json.loads((root/'faults.json').read_text(encoding='utf-8'))
    gate=Gate(root/'gate.sqlite',policy);p=Projector(root);p.gate(gate)
    faults=FaultBook(root/'gate.sqlite',fixture)
    dest=root/'destination.sock';remove_socket(dest)
    child=subprocess.Popen([sys.executable,'-I',str(Path(__file__).resolve().parent/'destination_socket.py'),str(root)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={'PATH':os.defpath,'HOME':str(root),'LANG':'C.UTF-8'})
    # Same process group by design; driver is responsible for killing it on crash.
    live=Live(gate,RemoteDestination(dest),faults,p,sleep=time.sleep,crash=lambda _point:os._exit(70))
    stop=threading.Event()
    def end(*_):stop.set()
    signal.signal(signal.SIGTERM,end);signal.signal(signal.SIGINT,end)
    try:
        deadline=time.monotonic()+5
        while not dest.exists():
            if child.poll() is not None or time.monotonic()>deadline:raise RuntimeError('destination not ready')
            time.sleep(.01)
        live.start_recovery()
        with Server(door,lambda *args:live.dispatch('candidate',*args)) as candidate, Server(root/'admin.sock',lambda *args:live.dispatch('admin',*args),admin=True) as admin:
            threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in (candidate,admin)]
            for t in threads:t.start()
            try:
                while not stop.wait(.05):
                    if child.poll() is not None:raise RuntimeError('destination stopped')
                    live.recover()
            finally:
                live.stop.set()
                for s in (candidate,admin):s.shutdown()
    finally:
        live.stop.set()
        if child.poll() is None:
            child.terminate()
            try:child.wait(timeout=2)
            except subprocess.TimeoutExpired:child.kill();child.wait()
        live.pool.shutdown(wait=True,cancel_futures=True)
        remove_socket(dest)
def main(root,door):
    # Prevent a second live gateway from unlinking the first gateway's sockets.
    # The driver supplies a distinct trusted DIR per run. O_NOFOLLOW prevents
    # opening a symlink as the lock file; no general hostile-filesystem claim.
    fd=os.open(root/'gateway.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        run(root,door)
    finally:os.close(fd)

if __name__=='__main__':
    os.umask(0o077)
    if len(sys.argv)!=3:raise SystemExit(2)
    try:main(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).absolute())
    except Exception:raise SystemExit('synthetic gateway unavailable')
