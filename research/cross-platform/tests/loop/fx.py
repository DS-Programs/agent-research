"""The side effect used by the tests: one new file per call, on disk before it returns. usage: fx.py LEDGER_FOLDER KEY [WAIT_SECONDS]"""
import os, sys, time, uuid

ledger, key, wait = sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 0
time.sleep(wait)
# a file of its own, because appending to a shared file is not safe between processes on Windows
fd = os.open(os.path.join(ledger, f"{key}.{uuid.uuid4().hex}"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
os.fsync(fd)
os.close(fd)
print("receipt-" + key)
