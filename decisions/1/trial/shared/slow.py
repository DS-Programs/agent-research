"""The fixed slow program behind work.slow.   usage: slow.py BEAT_DIR KEY SECONDS
Writes a heartbeat every 50 ms, so that the driver can see from outside whether it still runs."""
import re, sys, time

folder, key, seconds = sys.argv[1], sys.argv[2], int(sys.argv[3])
if not re.fullmatch(r"[A-Za-z0-9_.]{1,64}", key) or not 0 <= seconds <= 30:
    sys.exit("bad arguments")
end = time.monotonic() + seconds
with open(f"{folder}/{key}", "a", buffering=1) as f:
    while time.monotonic() < end:
        f.write(f"{time.time()}\n")
        time.sleep(0.05)
    f.write("end\n")
print("done")
