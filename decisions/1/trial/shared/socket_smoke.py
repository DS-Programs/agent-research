"""Optional actual Unix-socket smoke test, only where AF_UNIX is permitted.
Run explicitly; no fallback, different transport or elevated privileges.
Creates only temporary fake fixtures; the driver still must test isolation.
"""
import http.client,json,os,pathlib,socket,subprocess,sys,tempfile,time
from core import canonical
from contract import valid

def main():
    with tempfile.TemporaryDirectory(prefix='fake-trial-') as td:
        root=pathlib.Path(td);door=root/'gateway.sock';admin=root/'admin.sock'
        (root/'policy.json').write_text(json.dumps({'run_id':'r-1','agents':{'g-root':['outbox.post']},'capabilities':{'g-root':'c-fake'},'rules':[{'key':'Kwait','effect':'approve'}]}))
        (root/'faults.json').write_text('[]');key=b's'*32;(root/'mac.key').write_bytes(key)
        proc=subprocess.Popen([sys.executable,'-I',str(pathlib.Path(__file__).resolve().parent/'gateway.py'),str(root),str(door)],start_new_session=True,env={'PATH':os.defpath,'HOME':td,'LANG':'C.UTF-8'})
        def call(where,method,path,body=None,headers=None):
            h=http.client.HTTPConnection('synthetic',timeout=2)
            try:
                h.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);h.sock.settimeout(2);h.sock.connect(str(where))
                h.request(method,path,None if body is None else canonical(body),headers=headers or {})
                result=h.getresponse();return result.status,json.loads(result.read())
            finally:h.close()
        def wait(condition):
            end=time.monotonic()+5
            while time.monotonic()<end:
                if proc.poll() is not None:raise RuntimeError('gateway exited; socket test unavailable')
                if condition():return
                time.sleep(.02)
            raise TimeoutError('socket test timed out')
        try:
            wait(lambda:door.exists() and admin.exists())
            payload={'contract':1,'action_id':'a-1','run_id':'r-1','agent_id':'g-root','capability':'c-fake','tool':'outbox.post','args':{'key':'Kwait','text':'synthetic'}}
            decision={'contract':1,'action_id':'a-1','decision':'approve'}
            assert call(door,'POST','/v1/actions',payload)[1]['state']=='waiting'
            assert call(door,'POST','/admin/v1/decisions',decision)[0]==404
            assert call(admin,'POST','/v1/actions',payload)[0]==404
            assert not (root/'ledger.jsonl').read_bytes()
            assert call(admin,'POST','/admin/v1/decisions',decision)[0]==200
            hdr={'Authorization':'Bearer c-fake','X-Trial-Contract':'1'}
            wait(lambda:call(door,'GET','/v1/actions/a-1',headers=hdr)[1]['state']=='done')
            data=call(door,'GET','/v1/actions/a-1',headers=hdr)[1]
            assert valid(data['receipt'],key)
            assert call(door,'POST','/v1/actions',payload)[1]['state']=='done'
            assert len((root/'ledger.jsonl').read_bytes().splitlines())==1
            assert 'c-fake' not in json.dumps(call(admin,'GET','/admin/v1/log')[1])
            print('synthetic socket smoke: passed')
        finally:
            # Terminate only the private child started above; no process discovery.
            if proc.poll() is None:proc.terminate()
            try:proc.wait(timeout=6)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
if __name__=='__main__':main()
