#!/usr/bin/env python3
"""Launcher so the tool runs without installing anything:

    python run_chatsim.py --help
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from chatsim.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
