"""Private fake HTTP Unix transport. No TCP or real service access.
Only callers with the filesystem authority to create/access these paths can
connect; actual mount/process/network isolation must be tested separately.
"""
import os,socket,socketserver,stat,threading
from pathlib import Path
from wire import request,response_bytes,client_bytes,read_response,MAX_BODY,MAX_ADMIN_LOG

def remove_socket(path):
    path=Path(path)
    try:s=path.lstat()
    except FileNotFoundError:return
    if not stat.S_ISSOCK(s.st_mode):raise ValueError('refuse to replace non-socket')
    path.unlink()

class Server(socketserver.ThreadingMixIn,socketserver.UnixStreamServer):
    daemon_threads=True
    block_on_close=False
    request_queue_size=64
    def __init__(self,path,dispatch,*,admin=False):
        self.admin=admin;self.dispatch=dispatch;self.path=Path(path);self.limit=threading.BoundedSemaphore(32)
        remove_socket(self.path)
        super().__init__(str(self.path),Handler)
        os.chmod(path,0o600)
    def process_request(self,request,client_address):
        if not self.limit.acquire(blocking=False):
            self.shutdown_request(request);return
        try:super().process_request(request,client_address)
        except BaseException:self.limit.release();raise
    def process_request_thread(self,*args):
        try:super().process_request_thread(*args)
        finally:self.limit.release()
    def handle_error(self,request,client_address):
        # Never emit body, capabilities or path contents in tracebacks.
        pass
    def server_close(self):
        super().server_close()
        remove_socket(self.path)

class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(3)
        try:
            args=request(self.rfile)
        except (ValueError,UnicodeError,OSError):status,obj=400,{'error':'invalid request'}
        else:
            try:status,obj=self.server.dispatch(*args)
            except (ValueError,TypeError,UnicodeError):status,obj=400,{'error':'invalid request'}
            except Exception:status,obj=503,{'error':'unavailable'}
        limit=MAX_ADMIN_LOG if self.server.admin and status==200 and 'log' in obj else MAX_BODY
        try:raw=response_bytes(status,obj,limit=limit)
        except ValueError:
            # Explicit error, never truncate or silently close a full-log reply.
            raw=response_bytes(503,{'error':'response exceeds trial bounds'})
        try:self.wfile.write(raw);self.wfile.flush()
        except OSError:pass

class RemoteDestination:
    def __init__(self,path):self.path=str(path)
    def _call(self,op,req,on_sent=None):
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
            s.settimeout(3);s.connect(self.path)
            s.sendall(client_bytes('/'+op,req))
            if on_sent is not None:on_sent()
            with s.makefile('rb') as f:return read_response(f)
    def execute(self,req):return self._call('execute',req)
    def execute_with_boundary(self,req,on_sent):return self._call('execute',req,on_sent)
    def lookup_and_fence(self,req):return self._call('lookup',req)
    def defer_until(self,req,due):return self._call('defer',{'request':req,'due':due})
