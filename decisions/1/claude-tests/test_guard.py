"""Offline check of guard.py. usage, as root: python3 -I test_guard.py     needs no installed candidate and no network

Re-runs itself in a throwaway PID and network namespace first, so a broken guard could only kill this test.
"""
import glob, os, re, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import guard

LO = "Inter-| Receive\n face |bytes\n    lo: 0 0\n"
SCRIPTS = sorted(glob.glob(f"{HERE}/t_*.sh"))


class Guard(unittest.TestCase):
    def setUp(self):
        self.decoy = subprocess.Popen(["sleep", "300"])  # same user, never registered with any test

    def tearDown(self):
        self.decoy.kill()
        self.decoy.wait()

    def test_each_reason(self):
        ok = ("pid:[1]", "pid:[2]", 65534, 65534, LO)
        self.assertEqual(guard.problems(*ok), [])
        for at, bad in ((0, ""), (0, "yes"), (0, "pid:[2]"), (2, 0), (4, LO + "  eth0: 0 0\n")):
            self.assertEqual(len(guard.problems(*ok[:at], bad, *ok[at + 1:])), 1, (at, bad))
        self.assertEqual(guard.problems("pid:[1]", "pid:[2]", 0, 0, LO), ["running as root"])

    def refused(self, command, env):
        with tempfile.TemporaryDirectory() as empty:
            r = subprocess.run(command, cwd=empty, env={"PATH": os.environ["PATH"], **env}, capture_output=True, text=True, timeout=20)
            self.assertEqual((r.returncode, r.stdout, os.listdir(empty)), (1, "", []), command)
            self.assertIn("REFUSED", r.stderr)
        self.assertIsNone(self.decoy.poll(), f"{command} killed a process that is not its own")

    def test_outside_the_sandbox_nothing_starts_and_nothing_is_killed(self):
        same = {"OUTER_PID_NS": os.readlink("/proc/self/ns/pid")}
        for env in ({}, same):
            for test in ("t3", "t4", "t6"):
                self.refused([sys.executable, f"{HERE}/driver.py", "scratch", test], env)
            self.refused([sys.executable, f"{HERE}/pilot.py", "own", "retry"], env)
            for script in SCRIPTS:
                self.refused(["bash", script], env)

    def test_every_script_starts_with_the_guard_and_every_kill_sits_behind_it(self):
        self.assertGreater(len(SCRIPTS), 20)
        for script in SCRIPTS:
            with open(script) as f:
                self.assertEqual(f.readline(), '. "$(dirname "$0")/guard.sh"\n', script)
        for path in glob.glob(f"{HERE}/*.py") + glob.glob(f"{HERE}/*.mjs"):
            with open(path) as f:
                text = f.read()
            # common.mjs may stop the process group that it started itself, nothing else
            if os.path.basename(path) == "common.mjs":
                text = text.replace('process.kill(-p.pid, "SIGKILL")', "")
            if path != os.path.realpath(__file__) and re.search(r"os\.kill|pkill|process\.kill", text):
                self.assertIn(os.path.basename(path), ("driver.py", "pilot.py"))
                self.assertLess(text.index("\nguard.require()"), text.index("class World"))
                self.assertIn("guard.require()\n        keep =", text)

    def test_inside_the_sandbox_a_kill_of_everything_stays_inside(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(f"{d}/tests")
            os.makedirs(f"{d}/inst")
            for name in ("guard.py", "guard.sh", "sandbox.sh", "lo_up.py"):
                shutil.copy(f"{HERE}/{name}", f"{d}/tests/{name}")
            with open(f"{d}/tests/t_kill.sh", "w") as f:
                f.write('. "$(dirname "$0")/guard.sh"\nsleep 300 & mine=$!\nkill -9 -1\nwait $mine 2>/dev/null\necho "own child ended with $?"\n')
            r = subprocess.run(["bash", f"{d}/tests/sandbox.sh", f"{d}/run", f"{d}/tests/t_kill.sh"], env={"INST": f"{d}/inst", "PATH": os.environ["PATH"]},
                               capture_output=True, text=True, timeout=60)
            self.assertEqual((r.returncode, r.stdout), (0, "own child ended with 137\n"), r.stderr)
        self.assertIsNone(self.decoy.poll())


if __name__ == "__main__":
    if os.environ.get("THROWAWAY") != "1":
        os.execvpe("unshare", ["unshare", "--pid", "--net", "--mount", "--fork", "--kill-child", "--mount-proc", sys.executable, "-I", os.path.realpath(__file__)],
                   {**os.environ, "THROWAWAY": "1"})
    unittest.main()
