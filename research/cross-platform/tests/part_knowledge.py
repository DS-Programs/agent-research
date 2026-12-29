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
    for args in (("validate",), ("build",), ("search", "\u9694\u96e2"), ("search", "prompt injection")):
        p = run("kb.py", *args)
        try:
            found = json.loads(p.stdout)
        except ValueError:
            found = {}
        want = {"validate": lambda: found["counts"]["method"] > 0, "build": lambda: found["counts"]["method"] > 0, "search": lambda: found["total"] >= len(found["items"]) > 0}[args[0]]
        try:
            good = p.returncode == 0 and want()
        except (KeyError, TypeError):
            good = False
        say("kb.py " + " ".join(args), good, **({"total": found.get("total")} if args[0] == "search" else {}), **({} if good else {"error": (p.stderr or p.stdout)[-400:]}))
    for folder in (kb, repo / "experiments" / "2026-12-18-durable-call-journal"):
        p = run("-m", "unittest", cwd=folder)
        m = re.search(r"Ran (\d+) tests?", p.stderr)
        bad = re.findall(r"^(?:ERROR|FAIL): (\S+)", p.stderr, re.M)
        say(f"unit tests in {folder.name}", p.returncode == 0 and bool(m), ran=m and int(m[1]), result=p.stderr.strip().split("\n")[-1], failed_tests=bad, **({"error": p.stderr[-900:]} if bad else {}))
