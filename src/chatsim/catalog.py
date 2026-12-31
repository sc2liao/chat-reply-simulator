"""Which models this PC has and could use (model manager, decision D34).

Installed models come from Ollama; suggestions come from config/tiers.json (the chat model of every tier, the
embedding model) plus the embedding alternative compared in D31. For each model: does this PC's hardware run it
well (its tier is this PC's hardware tier or a smaller one), and a plain note about speed and quality.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from . import hw
from .llm import OllamaClient, OllamaError, same_model

EMBEDDING_ALTERNATIVES = {"bge-m3": 1.2}      # D31: the compared alternative and its download size in GB

NOTE_DEFAULT = "this PC's default"
NOTE_FASTER = "faster, simpler replies"
NOTE_BETTER = "better replies, slower"
NOTE_TOO_BIG = "very slow on this PC; may not fit in memory"
NOTE_SEARCH = "finds the example replies"
NOTE_SEARCH_ALT = "alternative; build the index again after a change"


@dataclass
class ModelEntry:
    tag: str
    kind: str                       # "chat" (writes replies), "embedding" (example search) or "other"
    installed: bool
    size_gb: Optional[float]        # installed size, else the approximate download size
    params: str = ""                # e.g. "8.2B"
    tier: str = ""                  # the tier in config/tiers.json that uses it as its chat model
    fits: Optional[bool] = None     # True: this PC's hardware runs it well; None: not in the table
    default: bool = False           # this PC's default (settings, else the tier)
    current: bool = False           # used right now
    note: str = ""


def guess_kind(client: OllamaClient, tag: str) -> str:
    """'chat' or 'embedding', from what Ollama says the model can do (names as a fallback for old versions)."""
    try:
        caps = client.capabilities(tag)
    except OllamaError:
        caps = []
    if caps:
        if "completion" in caps:
            return "chat"
        return "embedding" if "embedding" in caps else "other"
    low = tag.lower()
    return "embedding" if "embed" in low or low.startswith("bge") else "chat"


def _find(entries: List[ModelEntry], tag: str) -> Optional[ModelEntry]:
    return next((e for e in entries if same_model(e.tag, tag)), None)


def catalog(client: OllamaClient, rt: Any, tiers: Optional[Dict[str, Any]] = None,
            current: Optional[str] = None) -> List[ModelEntry]:
    """All models worth showing: chat models (largest first), then embedding models. Raises OllamaError
    when Ollama does not answer. `rt` is a runtime.Runtime; `current` the chat model used right now."""
    tiers = tiers if tiers is not None else hw.load_tiers()
    table = tiers.get("tiers", [])
    order = [t["name"] for t in table]
    pc_tier = hw.choose_tier(rt.hardware, tiers)["name"]          # the hardware's tier, ignoring a forced one
    tier_of = {t["chat_model"]: t for t in table}
    default_chat = rt.settings.get("chat_model") or rt.tier["chat_model"]
    current = current or rt.chat_model

    entries: List[ModelEntry] = []
    for m in client.model_details():
        tag = str(m["name"])
        size = m.get("size")
        details = m.get("details") or {}
        entries.append(ModelEntry(tag=tag, kind=guess_kind(client, tag), installed=True,
                                  size_gb=round(size / 1e9, 1) if isinstance(size, (int, float)) else None,
                                  params=str(details.get("parameter_size") or "")))
    for t in table:
        if _find(entries, t["chat_model"]) is None:
            entries.append(ModelEntry(tag=t["chat_model"], kind="chat", installed=False, size_gb=t.get("download_gb")))
    embedding = rt.embedding_model
    if _find(entries, embedding) is None:
        entries.append(ModelEntry(tag=embedding, kind="embedding", installed=False,
                                  size_gb=tiers.get("embedding_download_gb")))
    for tag, gb in EMBEDDING_ALTERNATIVES.items():
        if _find(entries, tag) is None:
            entries.append(ModelEntry(tag=tag, kind="embedding", installed=False, size_gb=gb))

    default_entry = _find(entries, default_chat)
    default_size = default_entry.size_gb if default_entry else None
    for e in entries:
        if e.kind == "embedding":
            e.default = same_model(e.tag, embedding)
            e.current = e.default
            e.note = NOTE_SEARCH if e.default else NOTE_SEARCH_ALT if e.tag.split(":")[0] in EMBEDDING_ALTERNATIVES else ""
            continue
        if e.kind != "chat":
            continue
        tier = next((t for tag, t in tier_of.items() if same_model(tag, e.tag)), None)
        if tier is not None:
            e.tier = tier["name"]
            e.fits = order.index(tier["name"]) >= order.index(pc_tier)
        e.default = same_model(e.tag, default_chat)
        e.current = same_model(e.tag, current)
        if e.fits is False:
            e.note = NOTE_TOO_BIG
        elif e.default:
            e.note = NOTE_DEFAULT
        elif e.size_gb is not None and default_size is not None and e.size_gb != default_size:
            e.note = NOTE_FASTER if e.size_gb < default_size else NOTE_BETTER

    def rank(e: ModelEntry):
        return (0 if e.kind == "chat" else 1 if e.kind == "embedding" else 2, -(e.size_gb or 0.0), e.tag)
    return sorted(entries, key=rank)
