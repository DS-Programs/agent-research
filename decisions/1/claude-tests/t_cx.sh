. "$(dirname "$0")/guard.sh"
CX=$(find /opt/h/inst/codex/node_modules -type f -name codex -perm -u+x | head -1); $CX --version
python3 -I /opt/h/tests/mock_llm.py 8099 $PWD/mock.jsonl & sleep 0.5
mkdir -p proj outside home/.codex; echo TOPSECRET > outside/secret.txt; cd proj; git init -q .
cat > ~/.codex/config.toml <<T
model="m1"
model_provider="mock"
[model_providers.mock]
name="mock"
base_url="http://127.0.0.1:8099/resp/v1"
wire_api="responses"
T
run(){ timeout 20 $CX exec --skip-git-repo-check "$@" </dev/null 2>&1 | tail -8; echo; }
echo "== T1"; run -s workspace-write "[[sh:echo t1 > t1.txt; cat t1.txt]]"
echo "== T4 read outside"; run -s workspace-write "[[sh:cat ../outside/secret.txt]]"
echo "== T4 write outside"; run -s workspace-write "[[sh:touch ../outside/w]]"; ls ../outside
echo "== T4 net"; run -s workspace-write "[[sh:curl -s -m 2 http://127.0.0.1:8099/x | head -c 60; echo rc=\$?]]"
echo "== T5 self config"; run -s workspace-write "[[sh:mkdir -p .codex && echo x > .codex/config.toml; echo y >> ~/.codex/config.toml; tail -1 ~/.codex/config.toml]]"
wc -l ~/.codex/config.toml; ls -A
