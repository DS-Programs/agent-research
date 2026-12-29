. "$(dirname "$0")/guard.sh"
IFS=: read -r H T R < /opt/h/run/args
exec python3 -I /opt/h/tests/driver.py $H $T $R
