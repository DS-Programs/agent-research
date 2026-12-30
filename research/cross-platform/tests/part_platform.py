"""What this machine is. Everything here is information, not a verdict."""
import json, os, platform, shutil, sqlite3, subprocess, sys, tempfile
from pathlib import Path


def say(name, ok=None, **more):
    print(json.dumps({"name": name, "ok": ok, **more}, ensure_ascii=False), flush=True)


def tried(f):
    try:
        f()
        return True
    except (OSError, ValueError, sqlite3.Error) as e:
        return f"{type(e).__name__}: {str(e)[:80]}"


def long_path(d):
    folder = d / ("a" * 100) / ("b" * 100) / ("c" * 100)
    os.makedirs(folder)
    f = folder / ("f" * (400 - len(str(folder)) - 1))
    f.write_text("x")
    if len(str(f)) != 400 or f.read_text() != "x":
        raise ValueError(f"{len(str(f))} characters")


node = shutil.which("node")
nv = subprocess.run([node, "-p", "[process.version, process.platform, process.arch].join(' ')"], capture_output=True, text=True).stdout.strip() if node else None
say("system", system=platform.system(), release=platform.release(), machine=platform.machine(), python=sys.version.split()[0], node=nv, sqlite=sqlite3.sqlite_version)
db = sqlite3.connect(":memory:")
say("sqlite full text search", fts5=tried(lambda: db.execute("create virtual table a using fts5(x)")), trigram=tried(lambda: db.execute("create virtual table b using fts5(x, tokenize='trigram')")))
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
    d = Path(d)
    (d / "Case").write_text("x")
    (d / "t").mkdir()
    say("file system", symlink_to_folder=tried(lambda: os.symlink(d / "t", d / "link", target_is_directory=True)), upper_and_lower_case_are_the_same_name=(d / "case").exists(),
        path_of_400_characters=tried(lambda: long_path(d)),
        colon_in_name=tried(lambda: (d / "a:b").write_text("x")) is True and "a:b" in os.listdir(d))
    name = "caf\u00e9"
    (d / name).write_text("x")
    say("accented file name", listed_unchanged=name in os.listdir(d))
