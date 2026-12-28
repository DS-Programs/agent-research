"""Refuse to run outside sandbox.sh. These tests SIGKILL every process they can see, to act out a dead container.

  guard.py                 exit 1 with the reasons unless this process is isolated
  guard.require()          the same from Python; driver.py also calls it right before every kill

The checks look at the kernel's view, not at a "trust me" flag: another PID namespace than the one sandbox.sh was
started from, an own PID 1, and no network interface but loopback. They stop accidents, not someone who fakes them.
"""
import os, sys


def problems(outer, pid_ns, init_uid, my_uid, net_dev):
    found = []
    if not outer.startswith("pid:["):
        found.append("not started by sandbox.sh (OUTER_PID_NS is missing)")
    elif outer == pid_ns:
        found.append("still in the PID namespace that sandbox.sh was started from")
    if my_uid == 0:
        found.append("running as root")
    if init_uid != my_uid:
        found.append("PID 1 belongs to another user, so this is not our own PID namespace")
    others = {line.split(":")[0].strip() for line in net_dev.splitlines() if ":" in line} - {"lo"}
    if others:
        found.append("a network interface besides loopback exists: " + ", ".join(sorted(others)))
    return found


def look():
    with open("/proc/net/dev") as f:
        net_dev = f.read()
    return problems(os.environ.get("OUTER_PID_NS", ""), os.readlink("/proc/self/ns/pid"), os.stat("/proc/1").st_uid, os.getuid(), net_dev)


def require():
    try:
        found = look()
    except OSError as e:
        found = [f"cannot check the isolation: {e}"]
    if found:
        sys.stderr.write("REFUSED, run this through sandbox.sh: " + "; ".join(found) + "\n")
        os._exit(1)


if __name__ == "__main__":
    require()
