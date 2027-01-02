BW=$1; D=$(mktemp -d); echo secret > $D/outside; mkdir $D/in
python3 -I - $D/in/s.sock <<'P' &
import socket,sys
s=socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(); c,_=s.accept(); c.send(b"via socket"); c.close()
P
sleep 0.5; sleep 300 & O=$!
env -i PATH=/usr/bin:/bin KEYTEST=leak $BW --unshare-all --die-with-parent --clearenv --setenv PATH /opt/node22/bin:/usr/bin:/bin --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 --ro-bind /opt/node22 /opt/node22 --proc /proc --dev /dev --tmpfs /tmp --bind $D/in /w --chdir /w bash -c '
echo "interfaces: $(tail -n +3 /proc/net/dev | cut -d: -f1 | xargs)"; echo "processes seen: $(ls /proc | grep -c "^[0-9]")"
[ -e '$D/outside' ] && echo "outside file: visible" || echo "outside file: hidden"; ls / | xargs; echo "KEYTEST=[$KEYTEST]"
curl -s -m 3 https://registry.npmjs.org >/dev/null && echo "internet: reachable" || echo "internet: blocked"
kill '$O' 2>/dev/null && echo "outside process: killed" || echo "outside process: out of reach"
node -e "require(\"net\").connect(\"/w/s.sock\").on(\"data\",d=>console.log(\"allowed door:\",String(d)))"'
kill -0 $O && echo "outside process still alive"; kill $O; rm -rf $D
