"""The existing knowledge base and its own tests, unchanged, in a temporary copy of the repository."""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(os.environ.get("REPO") or Path(__file__).resolve().parents[3])


def say(name, ok=None, **more):
    print(json.dumps({"name": name, "ok": ok, **more}, ensure_ascii=False), flush=True)


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
    repo = Path(d) / "repo"
    shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns("node_modules", "__pycache__", "*.sqlite*"))
    kb = repo / "knowledge"
    os.environ.pop("PYTHONIOENCODING", None)  # set by run.py; the tests must see the system's own default
    env = {**os.environ, "KB_MCP_TEST_DB": str(kb / "index.sqlite"), "KB_MCP_TEST_CORPUS": str(kb / "corpus.jsonl")}
    run = lambda *a, cwd=kb: subprocess.run([sys.executable, *a], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    say("corpus has unix line ends", b"\r" not in (kb / "corpus.jsonl").read_bytes())
    for args in (("validate",), ("build",), ("search", "\u6536\u6a94"), ("search", "prompt injection")):
        p = run("kb.py", *args)
        say("kb.py " + " ".join(args), p.returncode == 0 and bool(p.stdout.strip()), **({} if p.returncode == 0 else {"error": p.stderr[-400:]}))
    for folder in (kb, repo / "experiments" / "2026-12-18-durable-call-journal"):
        p = run("-m", "unittest", cwd=folder)
        m = re.search(r"Ran (\d+) tests?", p.stderr)
        bad = re.findall(r"^(?:ERROR|FAIL): (\S+)", p.stderr, re.M)
        say(f"unit tests in {folder.name}", p.returncode == 0 and bool(m), ran=m and int(m[1]), result=p.stderr.strip().split("\n")[-1], failed_tests=bad, **({"error": p.stderr[-900:]} if bad else {}))
