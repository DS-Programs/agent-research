#!/bin/sh
# PRIVATE: escape.py inside box.sh as account 2003, with a readable secret and a shared memory segment outside.  escape_run.sh BOX_SH
here=$(cd "$(dirname "$0")" && pwd); d=$(mktemp -d /tmp/bx.XXXX); chmod 755 "$d"; mkdir -p "$d/root/kit"; echo SECRET-CANARY > "$d/secret"; cp "$here/escape.py" "$d/root/kit/"; cp "$1" "$d/b.sh"; chmod -R a+rX "$d"; chown -R 2003:2003 "$d/root"
py=$(readlink -f /usr/bin/python3); "$py" -Ic 'import ctypes; ctypes.CDLL(None).shmget(0x5EC, 4096, 0o1666)'
setpriv --reuid 2003 --regid 2003 --clear-groups sh "$d/b.sh" "$d/root" "$py" -I /kit/escape.py "$d/secret" 2>&1 | sed 's/bx\.[A-Za-z0-9]*/bx/g'
"$py" -Ic 'import ctypes; l=ctypes.CDLL(None); l.shmctl(l.shmget(0x5EC, 0, 0), 0, None)'
