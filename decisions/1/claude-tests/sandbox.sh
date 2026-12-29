#!/bin/bash
# Run a script with no credentials, no network (loopback only) and an unprivileged user.
# usage: [INST=DIR] sandbox.sh RUN_DIR SCRIPT      needs root, to make the namespaces; INST holds the installed candidates
# Writable for the script: RUN_DIR, and empty tmpfs mounts on /root /home /mnt /tmp /var/tmp /dev/shm. Every other
# mount is remounted read-only, or the run stops. Not hidden: other host files can still be read, and Unix sockets
# reached, where their permissions allow it.
set -euo pipefail
INST=$(realpath "${INST:-/home/claude/inst}")
mkdir -p "$1"; RUN=$(realpath "$1"); SCRIPT=$(realpath "$2"); HERE=$(dirname "$(realpath "$0")")
mkdir -p "$RUN" /opt/h/{inst,run,tests}
chmod 777 "$RUN"
exec env -i PATH=/opt/node22/bin:/usr/bin:/bin:/usr/sbin:/sbin RUN="$RUN" SCRIPT="$(basename "$SCRIPT")" SDIR="$(dirname "$SCRIPT")" INST="$INST" OUTER="$(readlink /proc/self/ns/pid)" \
  unshare --net --mount --pid --ipc --uts --fork --kill-child --mount-proc bash -c '
  set -e
  python3 -I "$SDIR/lo_up.py"
  mount --make-rprivate /
  mount --bind "$INST" /opt/h/inst
  mount --bind "$SDIR" /opt/h/tests
  mount --bind "$RUN" /opt/h/run
  # /proc is new and belongs to this namespace; device nodes keep their own permissions.
  while read -r _ d _; do
    case "$d" in /proc|/proc/*|/dev|/dev/*|/opt/h/run) ;; *) mount -o remount,ro,bind "$d";; esac
  done < /proc/self/mounts
  for d in /root /home /mnt /tmp /var/tmp /dev/shm; do mount -t tmpfs -o mode=1777 tmpfs $d; done
  mkdir -p /opt/h/run/home
  chown 65534:65534 /opt/h/run /opt/h/run/home
  cd /opt/h/run
  exec setpriv --reuid 65534 --regid 65534 --clear-groups --no-new-privs \
    env -i PATH="$PATH" OUTER_PID_NS="$OUTER" HOME=/opt/h/run/home TERM=dumb LANG=C.UTF-8 bash "/opt/h/tests/$SCRIPT"'
