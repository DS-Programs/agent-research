. "$(dirname "$0")/guard.sh"
export PATH=/opt/h/inst/opencode/node_modules/@opencode/cli-linux-x64/bin:$PATH
ls /opt/h/inst/opencode/node_modules/@opencode/cli-linux-x64/bin
OC=$(ls /opt/h/inst/opencode/node_modules/@opencode/cli-linux-x64/bin/* | head -1)
$OC --version; $OC --help </dev/null 2>&1 | head -60; $OC run --help </dev/null 2>&1 | head -50
