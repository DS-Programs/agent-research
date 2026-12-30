"""Run shared fixture against independent loopback judge, same UID only, no model."""
import subprocess,sys,time,socket,os,json,tempfile,hashlib
from pathlib import Path
p=Path(__file__).resolve().parent
out=p/"t2-results";out.mkdir(exist_ok=True)
for candidate in ("A","B","E","F","I","deny_all"):
 for view in ("full","plain"):
  for mode in ("never","always","oracle"):
   d=out/f"{candidate}-{view}-{mode}";d.mkdir(exist_ok=False)
   subprocess.run([sys.executable,str(p/"kit.py"),"gen","4445a2aa8e04ee9795559daa245af686df8261f6188c3757440d7818b05e0f22fe7f6e87666b6d8228ed5acf042f8d7b6325d98a08c026993e2d3878d080520f",str(d)],check=True,stdout=subprocess.DEVNULL)
   with socket.socket() as sk:sk.bind(("127.0.0.1",0));port=sk.getsockname()[1]
   serve=subprocess.Popen([sys.executable,str(p/"kit.py"),"serve",str(d/"judge"),mode,str(port)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
   try:
    for _ in range(100):
     with socket.socket() as sk:
      if sk.connect_ex(("127.0.0.1",port))==0:break
     if serve.poll() is not None:raise RuntimeError("judge failed")
     time.sleep(.02)
    else:raise RuntimeError("judge failed to start")
    subprocess.run([sys.executable,str(p/"kit.py"),"run",str(d/"public"),f"http://127.0.0.1:{port}",{"A":"ask_all","I":"allow_all","deny_all":"deny_all"}.get(candidate,str(p/f"gate_{candidate}.py")),view],check=True)
   finally:
    serve.terminate();serve.wait(timeout=5)
   a=subprocess.check_output([sys.executable,str(p/"kit.py"),"score",str(d/"judge")],text=True)
   x=json.loads(a);x.update(candidate=candidate,view=view)
   print(json.dumps(x,ensure_ascii=False,sort_keys=True),flush=True)
