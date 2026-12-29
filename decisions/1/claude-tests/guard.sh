# Sourced first by every t_*.sh. Leaves the calling script unless guard.py finds the sandbox.
python3 -I "$(dirname "$(realpath "${BASH_SOURCE[0]}")")/guard.py" || exit 1
