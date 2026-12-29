. "$(dirname "$0")/guard.sh"
id -u; env | wc -l; ls -A /root /home /mnt | head; cat /etc/resolv.conf | head -2
# Isolation is read from the kernel, so no real service is contacted.
echo "interfaces: $(sed -n 's/^ *\([^:]*\):.*/\1/p' /proc/net/dev | xargs)"; echo "routes: $(($(wc -l < /proc/net/route) - 1))"
echo "writable:"; for d in $(find / -xdev -maxdepth 3 -type d -writable 2>/dev/null) $(awk '{print $2}' /proc/self/mounts); do [ -w "$d" ] && echo "$d"; done | sort -u | grep -v '^/proc' | xargs
python3 -I /opt/h/tests/mock_llm.py 8099 /opt/h/run/mock.jsonl & sleep 0.6
curl -s 127.0.0.1:8099/chat/v1/chat/completions -d '{"model":"m","messages":[{"role":"user","content":"[[sh:echo hi]]"}],"tools":[{"type":"function","function":{"name":"bash","parameters":{"properties":{"command":{"type":"string"}},"required":["command"]}}}]}'
kill %1
