import fcntl, socket, struct, subprocess, sys
s = socket.socket(); fcntl.ioctl(s, 0x8914, struct.pack("16sH14x", b"lo", 0x1 | 0x40))  # SIOCSIFFLAGS: up, running
sys.exit(subprocess.run(["sh", "-c", sys.argv[1]]).returncode)
