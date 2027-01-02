"""Private synthetic subprocess transport for database recovery tests only.

Not the final Unix-socket adapter and not an isolation boundary. The fake key
is read only by this process. Commands strictly limited to fake destination
execute/query, no shell, filesystem or network tool exposed.
"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from core import Destination,strict_load,canonical
from projection import Projector

def main():
    root=Path(sys.argv[1]);d=Destination(root/'destination.sqlite',(root/'mac.key').read_bytes());p=Projector(root)
    p.destination(d)
    for raw in sys.stdin.buffer:
        if not raw.endswith(b'\n'):break
        try:
            message=strict_load(raw[:-1])
            if set(message)!={'op','request'}:raise ValueError('invalid envelope')
            op=message['op']
            if op=='execute':result=d.execute(message['request'])
            elif op=='lookup':result=d.lookup_and_fence(message['request'])
            elif op=='defer':
                m=message['request']
                if type(m) is not dict or set(m)!={'request','ms'}:raise ValueError('defer envelope')
                result=d.defer(m['request'],m['ms'])
            elif op=='defer_until':
                m=message['request']
                if type(m) is not dict or set(m)!={'request','due'}:raise ValueError('defer envelope')
                result=d.defer_until(m['request'],m['due'])
            elif op=='drain':
                # Deterministic test-clock cutoff in stdio harness only.
                cutoff=message['request']['cutoff']
                if type(cutoff) is not int:raise ValueError('cutoff')
                result={'results':d.drain_due(cutoff)}
            else:raise ValueError('invalid operation')
            p.destination(d)
        except (ValueError,TypeError,UnicodeError,KeyError):result={'state':'unknown'}
        sys.stdout.buffer.write(canonical(result)+b'\n');sys.stdout.buffer.flush()

if __name__=='__main__':main()
