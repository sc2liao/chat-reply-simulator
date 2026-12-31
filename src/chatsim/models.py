"""Core data types used by every module.

Timestamps are local wall-clock time at minute resolution, stored as
"YYYY-MM-DDTHH:MM" strings (no time zone: chat exports do not carry one).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Tuple

TS_FORMAT = "%Y-%m-%dT%H:%M"

KIND_TEXT = "text"
KIND_PHOTO = "photo"
KIND_STICKER = "sticker"
KIND_VIDEO = "video"
KIND_CALL = "call"
KIND_FILE = "file"
KIND_EMPTY = "empty"
KINDS = (KIND_TEXT, KIND_PHOTO, KIND_STICKER, KIND_VIDEO, KIND_CALL, KIND_FILE, KIND_EMPTY)

# How non-text messages are shown inside prompts and training datasets.
PLACEHOLDER_TAGS = {
    KIND_PHOTO: "[photo]",
    KIND_STICKER: "[sticker]",
    KIND_VIDEO: "[video]",
    KIND_CALL: "[call]",
    KIND_FILE: "[file]",
}

# What redaction (clean.redact) puts in place of an identifier.
URL_TOKEN = "<URL>"
EMAIL_TOKEN = "<EMAIL>"
ID_TOKEN = "<ID>"
NUMBER_TOKEN = "<NUMBER>"
REDACTION_TOKENS = (URL_TOKEN, EMAIL_TOKEN, ID_TOKEN, NUMBER_TOKEN)


def has_own_text(text: str) -> bool:
    """True if something the person typed is left once the redaction tokens are removed.

    A message that was only a link is just "<URL>" after redaction: it says nothing about
    how the person writes, so it must not count as a reply (emoji and "?" do count).
    """
    for token in REDACTION_TOKENS:
        text = text.replace(token, "")
    return bool(text.strip())


def ts_minutes(ts: str) -> int:
    """Minutes since 0001-01-01 for a "YYYY-MM-DDTHH:MM" string (no time-zone maths)."""
    d = date(int(ts[0:4]), int(ts[5:7]), int(ts[8:10]))
    return d.toordinal() * 1440 + int(ts[11:13]) * 60 + int(ts[14:16])


@dataclass(frozen=True)
class Message:
    """One chat message (one "bubble").

    `seq` numbers identical (ts, sender, text) messages inside the same minute
    (0 for the first, 1 for the second, ...). Exports have minute resolution and
    no message IDs, so (ts, sender, text, seq) is the de-duplication key when
    several exports of the same chat are merged.
    """

    ts: str
    sender: str
    text: str
    kind: str = KIND_TEXT
    seq: int = 0

    def key(self) -> Tuple[str, str, str, int]:
        return (self.ts, self.sender, self.text, self.seq)

    def display(self) -> str:
        """Text for prompts/datasets: the text itself, or a tag like [sticker]."""
        if self.kind == KIND_TEXT:
            return self.text
        return PLACEHOLDER_TAGS.get(self.kind, "")

    def to_dict(self) -> Dict[str, Any]:
        return {"ts": self.ts, "sender": self.sender, "text": self.text, "kind": self.kind, "seq": self.seq}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Message":
        return cls(
            ts=d["ts"],
            sender=d["sender"],
            text=d.get("text", ""),
            kind=d.get("kind", KIND_TEXT),
            seq=int(d.get("seq", 0)),
        )


@dataclass
class Turn:
    """Consecutive messages from one sender sent in a short burst (see clean.merge_bursts)."""

    sender: str
    parts: List[Message] = field(default_factory=list)

    @property
    def start(self) -> str:
        return self.parts[0].ts

    @property
    def end(self) -> str:
        return self.parts[-1].ts

    @property
    def bubbles(self) -> List[str]:
        """One string per message, in order (placeholders shown as tags)."""
        return [b for b in (m.display() for m in self.parts) if b]

    @property
    def text(self) -> str:
        return "\n".join(self.bubbles)

    @property
    def is_spoken(self) -> bool:
        """True if the turn contains real text (not only stickers/photos/calls/files or bare links)."""
        return any(m.kind == KIND_TEXT and has_own_text(m.text) for m in self.parts)


@dataclass
class Exchange:
    """A reply turn plus the turns just before it in the same session."""

    context: List[Turn]
    reply: Turn
