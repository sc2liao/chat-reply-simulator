"""Importer plug-in contract.

To support a new chat app, add a module in this package with a class that has
`name`, `version`, `sniff(text) -> float` and `parse(text, names=None) -> ParseResult`,
then register an instance in importers/__init__.py (IMPORTERS).

Bump `version` whenever the same file would parse into different messages: the
vault records "<name>-v<version>" per person and refuses to mix versions, because
the de-duplication key (ts, sender, text, seq) comes from the parser.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Protocol, Sequence

from ..models import Message


class ImporterError(Exception):
    """The file cannot be parsed. The message is safe to show to the user (no chat content)."""


@dataclass
class ParseResult:
    format: str
    messages: List[Message]
    participants: List[str]          # in order of first appearance
    # Notices from the chat app that nobody typed ("Message unsent.", "<name> unsent a message.",
    # gifts, announcements, payment notices). They are skipped, not stored; `events` counts
    # them by type (e.g. {"unsent": 2}) and `system_events` is the total.
    system_events: int = 0
    warnings: List[str] = field(default_factory=list)   # never contain message text
    # Auto-detected names that may be cut at a space ("Mary" of "Mary Ann"). `import` refuses
    # them until the user passes the full names, because the rest of the name would be
    # stored at the start of every message.
    uncertain_names: List[str] = field(default_factory=list)
    events: Dict[str, int] = field(default_factory=dict)
    # The other person (or the group) as the file's header names it, when the format has a header
    # (LINE phone: "[LINE] 與<name>的聊天記錄"). Used only to suggest which participant is "me".
    partner: Optional[str] = None


class Importer(Protocol):
    name: str
    version: int                     # parser version, see the module docstring

    def sniff(self, text: str) -> float:
        """Return 0.0 (not this format) .. 1.0 (certainly this format)."""
        ...

    def parse(self, text: str, names: Optional[Sequence[str]] = None) -> ParseResult:
        """Parse the whole export. `names` lists participant names when auto-detection is not possible."""
        ...
