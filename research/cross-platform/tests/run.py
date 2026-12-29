"""Runs every part and prints one JSON line per result. Python standard library only.

usage: python run.py [PART ...]        parts: judges platform files swap loop knowledge
ok true or false counts; ok null only reports how this system behaves.
The exit code is 1 when any result is false or a part breaks. In GitHub Actions a table goes to the job summary.
"""
import json, os, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARTS = {"judges": 60, "platform": 60, "files": 180, "swap": 60, "loop": 420, "knowledge": 300}  # seconds allowed

sys.stdout.reconfigure(encoding="utf-8")
rows, failed = [], False
for part in sys.argv[1:] or PARTS:
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, str(HERE / f"part_{part}.py")], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=PARTS[part], env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        out, code, err = p.stdout, p.returncode, p.stderr
    except subprocess.TimeoutExpired as e:
        out, code, err = (e.stdout or b"").decode("utf-8", "replace"), "timeout", (e.stderr or b"").decode("utf-8", "replace")
    got = []
    for line in out.splitlines():
        try:
            got.append({"part": part, **json.loads(line)})
        except (ValueError, TypeError):
            print("?", line[:300])
    if code != 0 or not got:
        got.append({"part": part, "name": "part finished", "ok": False, "code": code, "error": err[-1500:]})
    got.append({"part": part, "name": "seconds", "ok": None, "value": round(time.time() - t0, 1)})
    for r in got:
        print(json.dumps(r, ensure_ascii=False), flush=True)
        failed |= r["ok"] is False
    rows += got

if os.environ.get("GITHUB_STEP_SUMMARY"):
    mark = {True: "pass", False: "**FAIL**", None: "info"}
    cell = lambda r: json.dumps({k: v for k, v in r.items() if k not in ("part", "name", "ok")}, ensure_ascii=False)[:300].replace("|", "\\|")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
        f.write("| part | test | result | details |\n|---|---|---|---|\n" + "".join(f"| {r['part']} | {r['name']} | {mark[r['ok']]} | {cell(r)} |\n" for r in rows))
sys.exit(failed)
