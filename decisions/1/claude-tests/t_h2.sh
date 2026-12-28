. "$(dirname "$0")/guard.sh"
cd /opt/h/inst/harness2; time python3 -m harness2.cli.demo --output /opt/h/run/demo --k 2 2>&1 | tail -25; find /opt/h/run/demo -maxdepth 3 | head -30
