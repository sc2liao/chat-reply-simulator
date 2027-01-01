#!/usr/bin/env python3
"""Launcher so the tool runs without installing chatsim itself:

    python run_chatsim.py --help

This file and chatsim.bat (Windows) are the only ways in (decision D44). When `chatsim setup` has created the
private environment .venv next to this file (for optional features such as packs), the command runs inside it.
`uninstall` never does, because it deletes .venv; CHATSIM_NO_VENV=1 turns the switch off for every command.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def venv_python(root: Path, argv, env, executable: str, prefix: str):
    """The .venv Python to run this command with, or None to run it here."""
    if env.get("CHATSIM_NO_VENV") == "1" or argv[:1] == ["uninstall"]:   # .venv cannot delete itself while it runs
        return None
    venv = root / ".venv"
    try:
        if Path(prefix).resolve() == venv.resolve():
            return None                                                 # already inside it
    except OSError:
        pass
    # Started without a console (pythonw, e.g. by a double-click on chatsim.bat): stay without one, or a black window opens.
    windowed = Path(executable).name.lower().startswith("pythonw")
    for rel in ((("Scripts", "pythonw.exe"),) if windowed else ()) + (("Scripts", "python.exe"), ("bin", "python")):
        candidate = venv.joinpath(*rel)
        if candidate.is_file():
            return candidate
    return None                                 # no .venv, or a broken one: this PC's Python runs everything but packs


if __name__ == "__main__":
    other = venv_python(ROOT, sys.argv[1:], os.environ, sys.executable, sys.prefix)
    if other:
        env = dict(os.environ, CHATSIM_NO_VENV="1")
        try:
            sys.exit(subprocess.call([str(other), str(ROOT / "run_chatsim.py"), *sys.argv[1:]], env=env))
        except KeyboardInterrupt:
            sys.exit(130)
    sys.path.insert(0, str(ROOT / "src"))
    from chatsim.cli import main
    sys.exit(main())
