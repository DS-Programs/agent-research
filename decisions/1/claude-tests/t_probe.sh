id -u; env | wc -l; ls -A /root /home /mnt | head; cat /etc/resolv.conf | head -2
curl -s -m 3 https://github.com >/dev/null && echo NET || echo "no network"
python3 -I /opt/h/tests/mock_llm.py 8099 /opt/h/run/mock.jsonl & sleep 0.6
curl -s 127.0.0.1:8099/chat/v1/chat/completions -d '{"model":"m","messages":[{"role":"user","content":"[[sh:echo hi]]"}],"tools":[{"type":"function","function":{"name":"bash","parameters":{"properties":{"command":{"type":"string"}},"required":["command"]}}}]}'
kill %1
