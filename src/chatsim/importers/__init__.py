"""Registry of chat-export importers."""
from __future__ import annotations

from typing import Dict

from .base import Importer, ImporterError, ParseResult
from .line_pc import LinePcImporter
from .line_phone import LinePhoneImporter
from .telegram_json import TelegramJsonImporter
from .whatsapp_txt import WhatsAppTxtImporter

IMPORTERS: Dict[str, Importer] = {
    LinePcImporter.name: LinePcImporter(),
    LinePhoneImporter.name: LinePhoneImporter(),
    TelegramJsonImporter.name: TelegramJsonImporter(),
    WhatsAppTxtImporter.name: WhatsAppTxtImporter(),
}

DETECT_THRESHOLD = 0.5


def detect(text: str) -> Importer:
    """Pick the importer that recognises `text` best, or raise ImporterError."""
    best, best_score = None, 0.0
    for importer in IMPORTERS.values():
        score = importer.sniff(text)
        if score > best_score:
            best, best_score = importer, score
    if best is None or best_score < DETECT_THRESHOLD:
        raise ImporterError(
            "Unrecognised chat export format. Supported: "
            + ", ".join(sorted(IMPORTERS))
            + ". See docs/ROADMAP.md (P8) for adding formats."
        )
    return best


def parser_id(importer: Importer) -> str:
    """Name and version of a parser, e.g. "line_pc-v3" (saved in person.json as `parser`)."""
    return f"{importer.name}-v{importer.version}"


__all__ = ["IMPORTERS", "Importer", "ImporterError", "ParseResult", "detect", "parser_id"]
