#!/usr/bin/env python3
"""Launcher so the tool runs without installing chatsim itself:

    python run_chatsim.py --help

When `chatsim setup` has created the private environment .venv next to this file (for optional
features such as packs), the command runs inside it. CHATSIM_NO_VENV=1 turns that off.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _venv_python():
    # Started without a console (pythonw, e.g. by chatsim-gui.bat): stay without one, or a black window opens.
    windowed = Path(sys.executable).name.lower().startswith("pythonw")
    for rel in ((("Scripts", "pythonw.exe"),) if windowed else ()) + (("Scripts", "python.exe"), ("bin", "python")):
        candidate = ROOT.joinpath(".venv", *rel)
        if candidate.is_file():
            return candidate
    return None


def _in_venv() -> bool:
    try:
        return Path(sys.prefix).resolve() == (ROOT / ".venv").resolve()
    except OSError:
        return False


if __name__ == "__main__":
    venv_python = _venv_python()
    if venv_python and not _in_venv() and os.environ.get("CHATSIM_NO_VENV") != "1":
        env = dict(os.environ, CHATSIM_NO_VENV="1")
        try:
            sys.exit(subprocess.call([str(venv_python), str(ROOT / "run_chatsim.py"), *sys.argv[1:]], env=env))
        except KeyboardInterrupt:
            sys.exit(130)
    sys.path.insert(0, str(ROOT / "src"))
    from chatsim.cli import main
    sys.exit(main())
