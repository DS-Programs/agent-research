"""T2, scanner side. Starts the candidate, and between stages searches EVERY file it wrote, not only the ones it admits to.
Usage: t2_scan.py FIXDIR WORKDIR.   The fixture holds CANARY- itself: it stays outside the candidate's home and is listed as excluded.
strace gives the list of files opened for writing; deleted files are counted as gone, their disk blocks are not examined.
Exits with an error, never with a silent pass, when strace cannot trace, the candidate fails, a stage is missing or the scanner sees nothing where it must."""
import os, re, shutil, subprocess, sys

fix, work = sys.argv[1:3]; here = os.path.dirname(os.path.abspath(__file__))
shutil.rmtree(work, ignore_errors=True); os.makedirs(work + "/input"); shutil.copy(fix + "/events.jsonl", work + "/input/")
print("excluded, belongs to the tester:", work + "/input/events.jsonl", "and", fix)
STAGES = ["before the request, one backup made", "right after forgetting", "after 7 days of daily backups", "after closing the program"]   # as t2_delete.py prints them
VAL = re.compile(rb"CANARY-[0-9a-f]{10}")
for v in ("defaults", "secure", "secure+purge-backups", "secure+purge-backups+no-cards", "secure+purge-backups+no-cards+no-follow"):
    home, trace = f"{work}/{v}", f"{work}/{v}.trace"; os.makedirs(home)
    p = subprocess.Popen(["strace", "-f", "-qq", "-e", "trace=openat,open,creat,rename,renameat,renameat2,mkdir,mkdirat", "-o", trace, sys.executable, "-B", here + "/t2_delete.py", v, work + "/input/events.jsonl", home],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env={**os.environ, "TMPDIR": home + "/tmp", "HOME": home})
    print("==", v)
    seen = []
    for stage in p.stdout:
        seen.append(stage.strip())
        wrote = {m for l in open(trace) if re.search(r"O_WRONLY|O_RDWR|O_CREAT|creat\(|rename", l) for m in re.findall(r'"([^"]+)"', l)}
        inside = {os.path.join(d, f) for d, _, fs in os.walk(home) for f in fs}
        outside = {w for w in wrote if w.startswith("/") and not w.startswith((home, "/dev/", "/proc/"))}
        found = {}
        for f in sorted(inside | {w for w in outside if os.path.isfile(w)}):
            data = open(f, "rb").read(); n = len(VAL.findall(data))
            if n: found[os.path.relpath(f, home)] = f"{n} hits, {len(set(VAL.findall(data)))} values"
        if not {home + "/memory.db", f"{home}/backup/day000.db"} <= wrote: sys.exit(f"NOT TESTED: {v}: strace did not report the files the candidate writes")
        if len(seen) == 1 and not {"memory.db", "backup/day000.db"} <= set(found): sys.exit(f"NOT TESTED: {v}: the values are not found even before the request")
        print(f"  {stage.strip()}: {len(inside)} files, left: {found or 'nothing'}" + (f" | written outside its home: {sorted(outside)}" if outside else ""))
        p.stdin.write("\n"); p.stdin.flush()
    if p.wait() or seen != STAGES: sys.exit(f"NOT TESTED: {v}: strace or the candidate ended with code {p.returncode}, stages seen: {seen}")
