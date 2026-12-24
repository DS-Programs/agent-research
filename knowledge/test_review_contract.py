"""Regression cases for review #1 that are independent of transport."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from kb import KnowledgeDB, build, validate

HERE = Path(__file__).resolve().parent
CORPUS = HERE / "corpus.jsonl"
ALPHA = HERE / "fixtures" / "alpha-2026-12-23.jsonl"


def isolated_git_env():
    # git -C alone does not override variables exported by Git hooks (in
    # particular GIT_DIR and GIT_INDEX_FILE). Scrub all inherited Git settings
    # before adding only the settings this disposable test intentionally needs.
    clean = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    return dict(clean, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
                GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.invalid")


class ReviewedContract(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.index = self.temp / "index.sqlite"
        self.revision = build(CORPUS, self.index)["revision"]
        self.db = KnowledgeDB(CORPUS, self.index)

    def variant(self, name, field, value):
        rows = [json.loads(line) for line in CORPUS.read_text(encoding="utf-8").splitlines()]
        next(r for r in rows if r["id"] == "source-cjk-alias")[field] = value
        p = self.temp / name
        p.write_bytes(("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)).encode("utf-8"))
        return p

    def test_fractional_second_validation_f08(self):
        # RFC3339 fractional seconds are arbitrary length; Python 3.10
        # fromisoformat originally accepted only 3 or 6 digits.
        for suffix in ("1", "12", "123", "1234", "12345", "123456", "123456789"):
            for tz in ("Z", "+08:00"):
                value = "2026-12-24T10:00:00." + suffix + tz
                with self.subTest(value=value):
                    p = self.variant("valid.jsonl", "accessed_at", value)
                    self.assertEqual(validate(p)["revision"], hashlib.sha256(p.read_bytes()).hexdigest())
        for value in ("2026-12-24T10:00:00.Z", "2026-02-30T10:00:00.1Z", "2026-12-24T10:00:00.1"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    validate(self.variant("invalid.jsonl", "accessed_at", value))

    def test_url_whitespace_f09(self):
        for ws in ("\n", "\r", "\t", " ", "\u00a0"):
            for url in ("https://example.org/path" + ws, "https://example.org/" + ws + "path"):
                with self.subTest(url=url):
                    with self.assertRaisesRegex(ValueError, "whitespace in URL"):
                        validate(self.variant("invalid.jsonl", "url", url))
        validate(self.variant("valid.jsonl", "url", "https://example.org/path%20name"))

    def test_punctuation_and_search_scope_f10_f19(self):
        for q in ("C++", "C#", "R&D", "LatestVersion", "2612.34253"):
            with self.subTest(q=q):
                r = self.db.search(q)
                self.assertEqual(r["search_scope"], "method_records_only")
                self.assertEqual(r["total"], 0)
        self.assertEqual(self.db.search("別名", limit=1)["items"][0]["id"], "method-cjk-alias")
        # Preserve meaningful punctuation and short ASCII aliases when present.
        rows = [json.loads(line) for line in CORPUS.read_text(encoding="utf-8").splitlines()]
        method = next(r for r in rows if r["id"] == "method-cjk-alias")
        method["aliases"] += ["C++", "C#", "R&D"]
        p = self.temp / "punctuation.jsonl"
        p.write_bytes(("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)).encode("utf-8"))
        build(p, self.index)
        db = KnowledgeDB(p, self.index)
        for q in ("C++", "C#", "R&D"):
            self.assertEqual([r["id"] for r in db.search(q)["items"]], ["method-cjk-alias"])

    def test_utf8_cli_under_non_utf8_locale_f11(self):
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        for args in (("search", "別名"), ("get-method", "method-cjk-alias")):
            with self.subTest(args=args):
                proc = subprocess.run(
                    [sys.executable, str(HERE/"kb.py"), "--corpus", str(CORPUS),
                     "--db", str(self.index), *args], capture_output=True, env=env, timeout=10)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                output = json.loads(proc.stdout.decode("utf-8"))
                self.assertEqual(output["revision"], self.revision)
                self.assertIn("別名", proc.stdout.decode("utf-8"))

    @unittest.skipUnless(shutil.which("git"), "Git checkout test requires Git")
    def test_git_lf_checkout_f06(self):
        # Use an isolated miniature repository, no network or user's Git settings.
        repo = self.temp / "repo"
        repo.mkdir()
        (repo / "knowledge" / "fixtures").mkdir(parents=True)
        shutil.copyfile(HERE.parent / ".gitattributes", repo / ".gitattributes")
        for src in (CORPUS, ALPHA):
            dest = repo / src.relative_to(HERE.parent)
            shutil.copyfile(src, dest)
        env = isolated_git_env()
        def git(*args):
            return subprocess.run(["git", "-C", str(repo), *args], env=env,
                                  capture_output=True, check=True, timeout=15)
        git("init", "-q")
        git("config", "core.autocrlf", "true")
        git("add", ".")
        git("commit", "-qm", "fixture")
        for src in (CORPUS, ALPHA):
            (repo / src.relative_to(HERE.parent)).unlink()
        git("checkout", "--", "knowledge")
        for src in (CORPUS, ALPHA):
            dest = repo / src.relative_to(HERE.parent)
            self.assertEqual(dest.read_bytes(), src.read_bytes())
            self.assertEqual(validate(dest)["revision"], validate(src)["revision"])

    @unittest.skipUnless(shutil.which("git"), "Git hook test requires Git")
    def test_git_hook_parent_repository_is_untouched_f23(self):
        # Never use the real caller repository: the outer project, its hook,
        # and the nested checkout test are all temporary disposable repositories.
        outer = self.temp / "outer"
        outer.mkdir()
        env = isolated_git_env()

        def git(*args):
            return subprocess.run(["git", "-C", str(outer), *args], env=env,
                                  capture_output=True, check=True, timeout=60)

        git("init", "-q")
        git("config", "core.autocrlf", "false")
        (outer / "README.md").write_text("old\n", encoding="utf-8")
        git("add", ".")
        git("commit", "-qm", "initial")
        before_head = git("rev-parse", "HEAD").stdout.strip()
        config = outer / ".git" / "config"
        before_config = config.read_bytes()

        runner = self.temp / "hook_runner.py"
        runner.write_text("""
import os
from pathlib import Path
import subprocess
import sys

outer = Path(os.getcwd())
git_dir = outer / ".git"
index = Path(os.environ.get("GIT_INDEX_FILE", str(git_dir / "index")))
if not index.is_absolute():
    index = outer / index

def snapshot():
    # Capture the actual staging index used by the active commit, not just
    # .git/index. Also include the worktree and all refs and config.
    paths = [index, git_dir / "index", git_dir / "HEAD", git_dir / "config",
             outer / "README.md", *sorted((git_dir / "refs").rglob("*"))]
    return {str(p): p.read_bytes() for p in paths if p.is_file()}

before = snapshot()
env = dict(os.environ, GIT_DIR=str(git_dir), GIT_INDEX_FILE=str(index),
           KB_F23_NESTED="1")
proc = subprocess.run(
    [sys.executable, "-m", "unittest", "test_review_contract.ReviewedContract.test_git_lf_checkout_f06"],
    cwd=os.environ["KB_F23_TEST_DIR"], env=env, capture_output=True, timeout=40)
if proc.returncode or b"skipped=" in proc.stderr:
    sys.stderr.buffer.write(proc.stderr)
    sys.exit(1)
if snapshot() != before:
    sys.exit("F23: nested test modified the outer repository")
print("F23: outer repository unchanged during hook")
""".lstrip(), encoding="utf-8")
        hook = outer / ".git" / "hooks" / "pre-commit"
        # The guard also prevents unbounded recursion when testing a mutant.
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b'#!/bin/sh\n[ -n "$KB_F23_NESTED" ] && exit 1\nexec "$KB_F23_PYTHON" "$KB_F23_RUNNER"\n')
        hook.chmod(0o755)
        env.update(KB_F23_PYTHON=Path(sys.executable).as_posix(),
                   KB_F23_RUNNER=runner.as_posix(), KB_F23_TEST_DIR=str(HERE))
        (outer / "README.md").write_text("old\nnew\n", encoding="utf-8")
        commit = git("commit", "-qam", "only README")
        self.assertIn(b"F23: outer repository unchanged during hook", commit.stderr)
        self.assertEqual(git("rev-parse", "HEAD^").stdout.strip(), before_head)
        self.assertEqual(git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").stdout.strip(),
                         b"README.md")
        self.assertEqual(git("status", "--porcelain").stdout, b"")
        self.assertEqual(config.read_bytes(), before_config)


if __name__ == "__main__":
    unittest.main()
