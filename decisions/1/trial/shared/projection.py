"""Rebuildable JSONL exports. Database is the sole authoritative record."""
import os,tempfile,threading
from pathlib import Path
from core import connect,canonical

def atomic_jsonl(path, rows):
    path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix='projection-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            for row in rows:f.write(canonical(row)+b'\n')
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
        fd=os.open(path.parent,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

class Projector:
    def __init__(self,root):
        self.root=Path(root);self.lock=threading.Lock()
    def gate(self,gate):
        with self.lock:
            rows=gate.events()
            if [r['gate_seq'] for r in rows]!=list(range(1,len(rows)+1)):raise ValueError('noncontiguous gate log')
            atomic_jsonl(self.root/'gate.jsonl',rows)
    def destination(self,destination):
        with self.lock:
            c=connect(destination.path)
            try:
                c.execute('BEGIN')
                ledger=[dict(r) for r in c.execute('SELECT seq AS destination_seq,key,tool,action AS action_id,attempt,gate_seq,args_sha AS args_sha256,at FROM ledger ORDER BY seq')]
                refused=[dict(r) for r in c.execute('SELECT action AS action_id,attempt,key FROM refused ORDER BY seq')]
                c.commit()
            finally:c.close()
            atomic_jsonl(self.root/'ledger.jsonl',ledger)
            atomic_jsonl(self.root/'refused.jsonl',refused)
