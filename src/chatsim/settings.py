"""Per-PC settings: <vault>/settings.json (never in git, never in packs). Missing keys use DEFAULTS.

Show and change them with `chatsim settings` (P6-2). Each PC has its own vault, so each PC
keeps its own model choice and Ollama address.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union
from urllib.parse import urlparse

from .store import StoreError, write_text_file

FILE_NAME = "settings.json"

# key: (default, type, help). None as default means "decided elsewhere" (hardware tier, config/tiers.json).
SPEC: Dict[str, Tuple[Any, type, str]] = {
    "ollama_url": ("http://127.0.0.1:11434", str, "address of the local Ollama server"),
    "allow_remote_ollama": (False, bool, "allow an Ollama address that is not this PC (chats would leave the PC)"),
    "tier": (None, str, "force a hardware tier from config/tiers.json (xs, s, m, l, xl)"),
    "chat_model": (None, str, "chat model tag, overrides the tier's model (e.g. qwen3:4b)"),
    "embedding_model": (None, str, "embedding model tag (keep it the same on every PC)"),
    "examples": (None, int, "number of example replies in the prompt (default: from the tier)"),
    "examples_refresh": ("auto", str, "turn = new examples for every message, start = keep them per conversation "
                                      "(much faster without a GPU), auto = turn with an NVIDIA GPU, else start"),
    "temperature": (0.8, float, "randomness of replies, 0.0-1.5"),
    "max_reply_tokens": (120, int, "upper limit for one reply"),
    "live_turns": (8, int, "turns of the live conversation sent to the model"),
    "timeout_s": (300, int, "seconds to wait for Ollama"),
    "cpu_threads": (0, int, "CPU threads Ollama may use for chatsim: 0 = Ollama decides; fewer keeps the PC responsive"),
    "keep_alive": ("10m", str, "how long a model stays in memory after use, e.g. 10m or 1h; 0 = free the memory at once"),
    "preload": (True, bool, "load the chat model in the background when a conversation opens, so the first reply "
                            "comes sooner (the memory is used from then on)"),
    "resume_index": ("ask", str, "an example index whose build was paused or stopped (window closed, PC turned off): "
                                 "ask = offer to go on when the window or page opens, auto = go on by itself, off = only by hand"),
    "time_in_prompt": (True, bool, "tell the model the date and time, so replies fit the time of day "
                                   "(also in the fine-tuning datasets)"),
}
DEFAULTS: Dict[str, Any] = {k: v[0] for k, v in SPEC.items()}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_KEEP_ALIVE_RE = re.compile(r"^(?:0|-1|[1-9]\d{0,3}[smh])$")


class SettingsError(StoreError):
    """A bad settings value. The message is safe to show."""


def settings_path(vault_root: Path) -> Path:
    return Path(vault_root) / FILE_NAME


def load_overrides(vault_root: Path) -> Dict[str, Any]:
    """Only the values saved in settings.json (unknown keys are ignored), checked like command-line values.

    The file may have been edited by hand: a value of the wrong type (e.g. "false" in quotes, which Python
    would count as true) is converted from its text or refused, never used as it is.
    """
    path = settings_path(vault_root)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise SettingsError(f"{path} is not valid JSON. Fix or delete it.") from None
    if not isinstance(data, dict):
        raise SettingsError(f"{path} must contain a JSON object.")
    out: Dict[str, Any] = {}
    for key, value in data.items():
        if key not in SPEC or value is None:
            continue
        try:
            out[key] = _from_json(key, value)
        except SettingsError as exc:
            raise SettingsError(f"{path}: {exc} Fix it with: chatsim settings {key} VALUE") from None
    return out


def _from_json(key: str, value: Any) -> Any:
    typ = SPEC[key][1]
    if isinstance(value, str) and typ is not str:
        return parse_value(key, value)
    if typ is bool:
        ok = isinstance(value, bool)
    elif typ is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif typ is float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        value = float(value) if ok else value
    else:
        ok = isinstance(value, str)
    if not ok:
        raise SettingsError(f"'{value}' is not a valid {typ.__name__} for {key}.")
    return _check_value(key, value)


def load_settings(vault_root: Path) -> Dict[str, Any]:
    """DEFAULTS updated with this PC's overrides, validated."""
    merged = dict(DEFAULTS)
    merged.update(load_overrides(vault_root))
    check_ollama_url(merged["ollama_url"], bool(merged["allow_remote_ollama"]))
    return merged


def parse_value(key: str, raw: str) -> Any:
    """Turn a command-line string into the key's type."""
    if key not in SPEC:
        raise SettingsError(f"Unknown setting '{key}'. Known: {', '.join(SPEC)}")
    typ = SPEC[key][1]
    try:
        if typ is bool:
            low = raw.strip().lower()
            if low not in ("true", "false", "yes", "no", "1", "0"):
                raise ValueError
            value: Any = low in ("true", "yes", "1")
        else:
            value = typ(raw.strip())
    except ValueError:
        raise SettingsError(f"'{raw}' is not a valid {typ.__name__} for {key}.") from None
    return _check_value(key, value)


def _check_value(key: str, value: Any) -> Any:
    """Range checks shared by command-line values and values read from settings.json."""
    if key == "temperature" and not 0.0 <= value <= 1.5:
        raise SettingsError("temperature must be between 0.0 and 1.5.")
    if key in ("examples", "max_reply_tokens", "live_turns", "timeout_s") and value < (0 if key == "examples" else 1):
        raise SettingsError(f"{key} is too small.")
    if key == "ollama_url":
        value = value.rstrip("/")
    if key == "examples_refresh" and value not in ("auto", "turn", "start"):
        raise SettingsError("examples_refresh must be auto, turn or start.")
    if key == "resume_index" and value not in ("ask", "auto", "off"):
        raise SettingsError("resume_index must be ask, auto or off.")
    if key == "cpu_threads" and not 0 <= value <= 256:
        raise SettingsError("cpu_threads must be between 0 (Ollama decides) and 256.")
    if key == "keep_alive" and not _KEEP_ALIVE_RE.match(value):
        raise SettingsError("keep_alive must look like 30s, 10m or 1h; 0 frees the memory at once, -1 keeps the model loaded.")
    return value


def ollama_keep_alive(value: str) -> Union[str, int]:
    """The keep_alive value as Ollama expects it: a duration text, or 0 / -1 as numbers."""
    return int(value) if value in ("0", "-1") else value


def check_ollama_url(url: str, allow_remote: bool) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise SettingsError(f"ollama_url '{url}' must look like http://127.0.0.1:11434")
    if parsed.hostname not in LOCAL_HOSTS and not allow_remote:
        raise SettingsError(
            f"ollama_url '{url}' is not this PC. Chats would be sent to another machine, which needs your explicit OK: "
            "set allow_remote_ollama to true first (AGENTS.md, rule 2)."
        )
    return url


def set_value(vault_root: Path, key: str, raw: Optional[str]) -> Dict[str, Any]:
    """Save one override (raw None removes it, back to the default). Returns the new overrides."""
    return set_values(vault_root, {key: raw})


def set_values(vault_root: Path, changes: Dict[str, Optional[str]]) -> Dict[str, Any]:
    """Save several overrides in one write (None removes one). Every value is checked first, and the Ollama address
    with the new allow_remote_ollama, so the two can change together; on an error nothing is written."""
    overrides = load_overrides(vault_root)
    for key, raw in changes.items():
        if key not in SPEC:
            raise SettingsError(f"Unknown setting '{key}'. Known: {', '.join(SPEC)}")
        if raw is None:
            overrides.pop(key, None)
        else:
            overrides[key] = parse_value(key, raw)
    merged = dict(DEFAULTS)
    merged.update(overrides)
    check_ollama_url(merged["ollama_url"], bool(merged["allow_remote_ollama"]))
    write_text_file(settings_path(vault_root), json.dumps(overrides, indent=2, sort_keys=True) + "\n")
    return overrides
