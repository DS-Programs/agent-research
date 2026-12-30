"""Does t2_scan.py fail when it could not scan? Runs it on fake candidates with a fake strace, so this needs no ptrace permission.
Usage: python3 test_t2_scan.py"""
import os, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
STRACE = '''#!/bin/sh
# options up to "-o FILE", then the command
while [ "$1" != -o ]; do shift; done; trace=$2; shift 2
%s
exec "$@"
'''
TRACE = 'for a; do home=$a; done; echo "openat(AT_FDCWD, \\"$home/memory.db\\", O_RDWR|O_CREAT) = 3" > "$trace"; echo "openat(AT_FDCWD, \\"$home/backup/day000.db\\", O_RDWR|O_CREAT) = 3" >> "$trace"'
CANDIDATE = '''import os, sys
home = sys.argv[3]; os.makedirs(home + "/backup"); files = [home + "/memory.db", home + "/backup/day000.db"]
def put(text):
    for f in files: open(f, "w").write(text)
def stage(name): print(name, flush=True); sys.stdin.readline()
put("CANARY-0123456789")
stage("before the request, one backup made"); put("")
stage("right after forgetting")
stage("after 7 days of daily backups")
stage("after closing the program")
'''


def write(path, text):
    with open(path, "w") as f: f.write(text)


class Scan(unittest.TestCase):
    def scan(self, candidate=CANDIDATE, strace=STRACE % TRACE):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d)
        os.makedirs(d + "/bin"); os.makedirs(d + "/fix"); write(d + "/fix/events.jsonl", "")
        shutil.copy(HERE + "/t2_scan.py", d); write(d + "/t2_delete.py", candidate)
        write(d + "/bin/strace", strace); os.chmod(d + "/bin/strace", 0o755)
        return subprocess.run([sys.executable, "-B", d + "/t2_scan.py", d + "/fix", d + "/work"], env={**os.environ, "PATH": d + "/bin:" + os.environ["PATH"]}, capture_output=True, text=True)

    def refused(self, why, **kw):
        r = self.scan(**kw); self.assertNotEqual(r.returncode, 0, r.stdout); self.assertIn("NOT TESTED", r.stderr); self.assertIn(why, r.stderr)

    def test_a_good_candidate_passes(self):
        r = self.scan(); self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(r.stdout.count("nothing"), 15)

    def test_strace_without_permission(self):
        self.refused("code 1, stages seen: []", strace="#!/bin/sh\necho 'strace: ptrace(PTRACE_TRACEME, ...): Operation not permitted' >&2; exit 1\n")

    def test_strace_that_sees_nothing(self):
        self.refused("did not report the files", strace=STRACE % ': > "$trace"')

    def test_candidate_that_fails_at_the_end(self):
        self.refused("code 3", candidate=CANDIDATE + "sys.exit(3)\n")

    def test_candidate_without_the_last_stage(self):
        self.refused("stages seen", candidate=CANDIDATE.replace('stage("after closing the program")\n', ""))

    def test_values_that_were_never_stored(self):
        self.refused("not found even before", candidate=CANDIDATE.replace("CANARY-0123456789", "nothing here"))


if __name__ == "__main__":
    unittest.main()
