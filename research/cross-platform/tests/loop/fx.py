"""The side effect used by the tests: one new file per call, on disk before it returns. usage: fx.py LEDGER_FOLDER KEY [WAIT_SECONDS]
It also leaves a file in LEDGER_FOLDER-started before it waits, so that a test can act while the tool really runs."""
import os, sys, time, uuid

ledger, key, wait = sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 0


run = uuid.uuid4().hex  # names this one run, in the ledger and in the receipt


def leave(folder):
    # a file of its own, because appending to a shared file is not safe between processes on Windows
    fd = os.open(os.path.join(folder, f"{key}.{run}"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    os.fsync(fd)
    os.close(fd)


leave(ledger + "-started")
time.sleep(wait)
leave(ledger)
print(f"receipt-{key}.{run}")
