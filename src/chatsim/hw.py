"""Hardware detection and the model tier for this PC (P3-1).

RAM comes from the operating system (Windows: GlobalMemoryStatusEx, Linux: sysconf, macOS: sysctl);
NVIDIA memory from `nvidia-smi` when it is installed. The tier table is config/tiers.json:
the first tier whose GPU or RAM limit is met wins; per-PC overrides live in <vault>/settings.json.
Read-only: nothing is installed or changed.
"""
from __future__ import annotations

import ctypes
import json
import os
import platform
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

GB = 1024 ** 3
# The operating system reports a little less RAM than is installed (firmware and devices reserve some):
# a 12 GB PC shows about 11.8 GB. A tier's RAM limit counts as met within this margin.
RAM_SLACK_GB = 0.5
DEFAULT_TIERS_PATH = Path(__file__).resolve().parents[2] / "config" / "tiers.json"


def total_ram_gb() -> Optional[float]:
    """Installed RAM in GB (1024^3 bytes), or None if it cannot be read."""
    try:
        if os.name == "nt":
            class MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            stat = MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(MemoryStatusEx)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                return None
            return round(stat.ullTotalPhys / GB, 1)
        if platform.system() == "Darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=10)
            return round(int(out.stdout.strip()) / GB, 1)
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / GB, 1)
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None


def parse_nvidia_smi(output: str) -> List[Dict[str, Any]]:
    """Lines "name, MiB" from `nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits`."""
    gpus = []
    for line in output.splitlines():
        if "," not in line:
            continue
        name, mib = line.rsplit(",", 1)
        try:
            gpus.append({"name": name.strip(), "vram_gb": round(float(mib.strip()) / 1024, 1)})
        except ValueError:
            continue
    return gpus


def nvidia_gpus() -> List[Dict[str, Any]]:
    """NVIDIA GPUs with their memory; empty when nvidia-smi is missing or fails."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=15,
            # no console window flashing up when the chatsim window (pythonw, no console) checks the GPU
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_nvidia_smi(out.stdout) if out.returncode == 0 else []


def detect() -> Dict[str, Any]:
    gpus = nvidia_gpus()
    return {
        "os": platform.system() or "unknown",
        "ram_gb": total_ram_gb(),
        "gpus": gpus,
        "max_vram_gb": max((g["vram_gb"] for g in gpus), default=0.0),
    }


def load_tiers(path: Optional[Path] = None) -> Dict[str, Any]:
    p = Path(path or os.environ.get("CHATSIM_TIERS") or DEFAULT_TIERS_PATH)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read the tier table {p}: {exc}") from None
    if not data.get("tiers"):
        raise ValueError(f"The tier table {p} has no tiers.")
    return data


def choose_tier(hw: Dict[str, Any], tiers: Dict[str, Any], forced: Optional[str] = None) -> Dict[str, Any]:
    """The first tier whose NVIDIA GPU or RAM limit the hardware meets (a tier without limits always matches).

    Returns the tier plus "reason" (why it matched). `forced` picks a tier by name (settings "tier").
    """
    table = tiers["tiers"]
    if forced:
        for t in table:
            if t["name"] == forced:
                return dict(t, reason="set in settings")
        raise ValueError(f"Unknown tier '{forced}'. Known: {', '.join(t['name'] for t in table)}")
    vram = hw.get("max_vram_gb") or 0.0
    ram = hw.get("ram_gb") or 0.0
    for t in table:
        gpu_min, ram_min = t.get("min_nvidia_gpu_gb"), t.get("min_ram_gb")
        if gpu_min is None and ram_min is None:
            return dict(t, reason="no limit (smallest tier)")
        if gpu_min is not None and vram >= gpu_min:
            return dict(t, reason=f"NVIDIA GPU {vram:g} GB >= {gpu_min}")
        if ram_min is not None and ram + RAM_SLACK_GB >= ram_min:
            return dict(t, reason=f"RAM {ram:g} GB >= {ram_min}")
    last = table[-1]
    return dict(last, reason="no tier matched; using the last one")
