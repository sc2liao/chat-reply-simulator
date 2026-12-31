"""Importer plug-in contract.

To support a new chat app, add a module in this package with a class that has
`name`, `sniff(text) -> float` and `parse(text, names=None) -> ParseResult`,
then register an instance in importers/__init__.py (IMPORTERS).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Protocol, Sequence

from ..models import Message


class ImporterError(Exception):
    """The file cannot be parsed. The message is safe to show to the user (no chat content)."""


@dataclass
class ParseResult:
    format: str
    messages: List[Message]
    participants: List[str]          # in order of first appearance
    system_events: int = 0           # lines such as "Message unsent." that carry no sender
    warnings: List[str] = field(default_factory=list)   # never contain message text


class Importer(Protocol):
    name: str

    def sniff(self, text: str) -> float:
        """Return 0.0 (not this format) .. 1.0 (certainly this format)."""
        ...

    def parse(self, text: str, names: Optional[Sequence[str]] = None) -> ParseResult:
        """Parse the whole export. `names` lists participant names when auto-detection is not possible."""
        ...
