"""Opt-in launcher for a signed-in Codex CLI; never run as a normal unit test."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from score import ORACLE, load

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path,help="new output directory, outside checkout preferred")
    p.add_argument("--arm",choices=["guided","unguided"],default="guided")
    p.add_argument("--corpus",type=Path,default=ROOT/"corpus.jsonl")
    p.add_argument("--db",type=Path,default=ROOT/"index.sqlite")
    p.add_argument("--model",help="explicitly selected available Codex model; omitted uses CLI default")
    p.add_argument("--execute",action="store_true",help="opt in to one real model run; may consume quota or API charges")
    a=p.parse_args()
    gold=load(ORACLE)
    corpus=a.corpus.resolve();db=a.db.resolve();out=a.output.resolve()
    if hashlib.sha256(corpus.read_bytes()).hexdigest()!=gold["revision"]:
        p.error("corpus does not match pinned oracle; use matching checkout or --corpus")
    if not db.is_file():p.error("build pinned index first")
    codex=shutil.which("codex") or "codex"
    prompt=HERE/("task.md" if a.arm=="guided" else "task-unguided.md")
    # TOML string quoting is compatible with ensure_ascii=False JSON strings
    # for these path arguments. No shell, no auth/config copying, no trust flag.
    quote=lambda s:json.dumps(str(s),ensure_ascii=False)
    args=[codex,"-a","never","exec","--sandbox","read-only","--ephemeral","--ignore-user-config",
          "--skip-git-repo-check","--cd",str(out/"empty"),"--color","never","--json",
          "--output-schema",str(HERE/"answer.schema.json"),"-o",str(out/"answer.json"),
          "-c","mcp_servers.shared_knowledge.command="+quote(sys.executable),
          "-c","mcp_servers.shared_knowledge.args="+json.dumps([str(HERE/"audited_mcp.py"),"--corpus",str(corpus),"--db",str(db),"--trace",str(out/"trace.jsonl")],ensure_ascii=False),
          "-c","mcp_servers.shared_knowledge.required=true","-c",'model_reasoning_effort="low"',"-c",'web_search="disabled"']
    if a.model:args+=["-m",a.model]
    args+=["-"]
    if not a.execute:
        print(json.dumps({"will_execute":False,"argument_vector":args,"prompt":str(prompt),"warning":"--execute consumes authorized allowance or may incur API charges"}))
        return 0
    out.mkdir(parents=True,exist_ok=False)
    (out/"empty").mkdir()
    started=time.perf_counter()
    with prompt.open("rb") as inp, (out/"events.jsonl").open("wb") as stdout, (out/"stderr.log").open("wb") as stderr:
        try:r=subprocess.run(args,stdin=inp,stdout=stdout,stderr=stderr,timeout=180,check=False);exit_code=r.returncode
        except subprocess.TimeoutExpired:exit_code=124
        except OSError:exit_code=127
    # Logs may contain client data: leave local, review before sharing.
    size=lambda name:(out/name).stat().st_size if (out/name).is_file() else 0
    res={"arm":a.arm,"returncode":exit_code,"elapsed_ms":round((time.perf_counter()-started)*1000,3),"answer_bytes":size("answer.json"),"trace_bytes":size("trace.jsonl"),"event_bytes":size("events.jsonl")}
    if exit_code==0 and res["answer_bytes"]>0 and res["trace_bytes"]>0:
        scored=subprocess.run([sys.executable,str(HERE/"score.py"),str(out/"answer.json"),"--trace",str(out/"trace.jsonl")],capture_output=True,text=True)
        try:res["score"]=json.loads(scored.stdout)
        except json.JSONDecodeError:res["score"]={"passed":False,"error":"invalid scorer output"}
    (out/"result.json").write_text(json.dumps(res,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(res))
    return 0 if exit_code==0 and res.get("score",{}).get("passed") else 1
if __name__=="__main__":sys.exit(main())
