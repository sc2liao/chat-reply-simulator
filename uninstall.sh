#!/bin/sh
# chatsim uninstall for Linux and macOS: removes what setup installed (asks before every change).
# It runs with this PC's python3, not the one in .venv, because .venv is one of the things it removes.
cd "$(dirname "$0")" || exit 1
CHATSIM_NO_VENV=1 exec python3 run_chatsim.py uninstall "$@"
