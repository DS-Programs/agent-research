#!/bin/sh
# PRIVATE: whole-process box from plain Linux namespaces.  box.sh ROOT CMD...
#   ROOT/project -> /work (its .git and .harness read-only), ROOT/kit -> /kit read-only, nothing else of the host but /usr
#   BOX_STRICT=1: /work read-only too.   BOX_SOCK=DIR: DIR -> /sock, the only way out
# To end a box, kill the child of this process (process 1 of the box) from outside: a program inside can switch off
# --kill-child for itself. See end_box() in runner.py.
# The command gets no capability, no new privileges and no new user namespace, and the old root is unmounted.
root=$1; shift; mkdir -p "$root/project/.harness" "$root/project/.git" "$root/newroot" "$root/kit"
exec unshare -Urmpfniu -C --kill-child --propagation private sh -ec '
  r=$1; shift; n=$r/newroot; mount -t tmpfs tmpfs $n; cd $n; mkdir usr proc dev tmp work kit sock old; ln -s usr/bin bin; ln -s usr/lib lib; ln -s usr/lib64 lib64
  mount --rbind /usr usr; mount -t proc proc proc; mount -t tmpfs tmpfs tmp; touch dev/null dev/urandom; mount --bind /dev/null dev/null; mount --bind /dev/urandom dev/urandom
  mount --bind $r/project work; mount --bind $r/project/.git work/.git; mount -o remount,bind,ro work/.git
  mount --bind $r/project/.harness work/.harness; mount -o remount,bind,ro work/.harness
  [ -z "$BOX_STRICT" ] || mount -o remount,bind,ro work
  mount --bind $r/kit kit; mount -o remount,bind,ro kit
  [ -z "$BOX_SOCK" ] || mount --bind $BOX_SOCK sock
  pivot_root . old; cd /; umount -l /old; rmdir /old; mount -o remount,bind,ro /; echo 0 > /proc/sys/user/max_user_namespaces; cd /work
  exec env -i PATH=/usr/local/bin:/usr/bin:/usr/sbin setpriv --no-new-privs --bounding-set=-all --inh-caps=-all --ambient-caps=-all "$@"' sh "$root" "$@"
