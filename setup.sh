#!/bin/sh
# chatsim setup for Linux and macOS: checks this PC and installs what chatsim needs (asks before every change).
cd "$(dirname "$0")" || exit 1
exec python3 run_chatsim.py setup "$@"
