#!/bin/bash
# Run a script with no credentials, no network (loopback only) and an unprivileged user.
# usage: sandbox.sh RUN_DIR SCRIPT      RUN_DIR is the only writable place besides /tmp.
set -euo pipefail
mkdir -p "$1"; RUN=$(realpath "$1"); SCRIPT=$(realpath "$2"); HERE=$(dirname "$(realpath "$0")")
mkdir -p "$RUN" /opt/h/{inst,run,tests}
chmod 777 "$RUN"
exec env -i PATH=/opt/node22/bin:/usr/bin:/bin:/usr/sbin:/sbin RUN="$RUN" SCRIPT="$(basename "$SCRIPT")" SDIR="$(dirname "$SCRIPT")" \
  unshare --net --mount --pid --ipc --uts --fork --kill-child --mount-proc bash -c '
  set -e
  python3 -I "$SDIR/lo_up.py"
  mount --make-rprivate /
  mount --bind /home/claude/inst /opt/h/inst; mount -o remount,ro,bind /opt/h/inst
  mount --bind "$SDIR" /opt/h/tests
  mount -o remount,ro,bind /opt/h/tests || true
  mount --bind "$RUN" /opt/h/run
  for d in /root /home /mnt /tmp; do mount -t tmpfs -o mode=1777 tmpfs $d; done
  mkdir -p /opt/h/run/home
  chown 65534:65534 /opt/h/run /opt/h/run/home
  cd /opt/h/run
  exec setpriv --reuid 65534 --regid 65534 --clear-groups --no-new-privs \
    env -i PATH="$PATH" HOME=/opt/h/run/home TERM=dumb LANG=C.UTF-8 bash "/opt/h/tests/$SCRIPT"'
