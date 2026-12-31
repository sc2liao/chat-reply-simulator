"""Reading a chat export and preparing an import: shared by `chatsim import`/`sniff` and the desktop window.

The pipeline is the contract in AGENTS.md section 7: decode -> detect + parse -> stop on uncertain names ->
drop empty -> redact -> seq numbers -> Vault.add_import. Nothing here prints or logs message text.
"""
from __future__ import annotations

import codecs
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from .clean import assign_seq, redact_messages, redaction_profile
from .importers import IMPORTERS, ImporterError, detect, parser_id
from .models import KIND_EMPTY, Message
from .store import KIND_GROUP, KIND_PERSON, StoreError, Vault, slugify

# An import into a saved person stops when the file has at least this many messages inside the
# saved period and fewer than half of them are saved already: an export of the same chat repeats
# the saved messages there, a different chat with someone of the same display name does not (D20).
SAME_CHAT_MIN_OVERLAP = 3
SAME_CHAT_MIN_SHARE = 0.5

# Plain names of the importers, for the window and the web page.
FORMAT_NAMES = {"line_pc": "LINE (PC)", "line_phone": "LINE (phone)", "telegram_json": "Telegram",
                "whatsapp_txt": "WhatsApp"}

# An export: the path of the file, or its bytes (the web page sends the file itself, D27).
Source = Union[Path, str, bytes]

DATE_ORDER_MESSAGE = (
    "The dates in this file fit both day/month/year and month/day/year (every day in it is 12 or less), so the "
    "file cannot tell which one your phone uses. Add --date-order dmy if your phone writes 31/1/26 for 31 January, "
    "or --date-order mdy if it writes 1/31/26."
)


def read_export(path: Source) -> Tuple[str, bytes]:
    """Read an export file (or its bytes) as text: UTF-8 with or without BOM, or UTF-16 with BOM."""
    raw = bytes(path) if isinstance(path, (bytes, bytearray)) else Path(path).read_bytes()
    return decode_export(raw), raw


def decode_export(raw: bytes) -> str:
    if raw.startswith(b"PK\x03\x04"):
        raise ImporterError("This is a zip file. Unzip it first, then import the chat's text file (WhatsApp) "
                            "or result.json (Telegram) from inside it.")
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImporterError("The file is not UTF-8 text. Re-export it, or convert it to UTF-8 first.") from exc


def fmt_counts(d: Dict[str, int]) -> str:
    return ", ".join(f"{k} {v}" for k, v in d.items()) or "-"


def events_text(system_events: int, events: Dict[str, int]) -> str:
    """'3 (gift 1, unsent 2)': LINE notices that were skipped, by type."""
    return f"{system_events}" + (f" ({fmt_counts(events)})" if events else "")


def _kinds(messages: Sequence[Message]) -> Dict[str, int]:
    kinds: Dict[str, int] = {}
    for m in messages:
        kinds[m.kind] = kinds.get(m.kind, 0) + 1
    return dict(sorted(kinds.items()))


@dataclass
class Sniff:
    """What an export contains (counts and names only)."""
    file_name: str
    size: int
    lines: int
    scores: Dict[str, float]
    format: str = ""
    error: str = ""
    participants: Dict[str, int] = field(default_factory=dict)     # name -> messages
    messages: int = 0
    kinds: Dict[str, int] = field(default_factory=dict)
    system_events: int = 0
    events: Dict[str, int] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    uncertain_names: List[str] = field(default_factory=list)
    partner: Optional[str] = None       # the chat's name in the file's header (LINE phone): the other person or the group
    date_order: Optional[str] = None    # how dates were read ("dmy", "mdy", "ymd"; WhatsApp), else None
    uncertain_date_order: bool = False  # the file fits day first and month first: --date-order is needed

    @property
    def suggested_me(self) -> Optional[str]:
        """In a chat of two, the participant the header does not name: the one who saved the file."""
        if self.partner and len(self.participants) == 2 and self.partner in self.participants:
            return next(n for n in self.participants if n != self.partner)
        return None

    @property
    def looks_like_group(self) -> bool:
        """More than two people wrote. (A group in which only two people wrote looks like a chat of two: the
        owner says --group. A header name that is not a sender is no proof: it may be a nickname.)"""
        return len(self.participants) > 2


def sniff_file(path: Source, names: Optional[Sequence[str]] = None, date_order: Optional[str] = None) -> Sniff:
    """What an export holds (counts and names only); `path` may be the file's bytes."""
    text, raw = read_export(path)
    file_name = "" if isinstance(path, (bytes, bytearray)) else Path(path).name
    line_count = text.count("\n") + (0 if text.endswith("\n") or not text else 1)
    s = Sniff(file_name, len(raw), line_count, {name: imp.sniff(text) for name, imp in IMPORTERS.items()})
    try:
        importer = detect(text)
    except ImporterError as exc:
        s.error = str(exc)
        return s
    s.format = importer.name
    result = importer.parse(text, names=list(names) if names else None, date_order=date_order)
    for m in result.messages:
        s.participants[m.sender] = s.participants.get(m.sender, 0) + 1
    s.messages = len(result.messages)
    s.kinds = _kinds(result.messages)
    s.system_events, s.events = result.system_events, dict(result.events)
    s.warnings, s.uncertain_names = list(result.warnings), list(result.uncertain_names)
    s.partner = result.partner
    s.date_order, s.uncertain_date_order = result.date_order, result.uncertain_date_order
    return s


@dataclass
class ImportPlan:
    """A checked import that has not been saved yet (`save_import` saves it)."""
    raw: bytes
    format: str
    parser: str
    redact_mode: str
    profile: str
    participants: List[str]
    me: str
    other: str                     # the other person; "" in a group chat
    pid: str
    parsed: int
    dropped_empty: int
    system_events: int
    events: Dict[str, int]
    redactions: Dict[str, int]
    messages: List[Message]
    plan: Dict[str, Any]           # Vault.plan_import: exists, saved_total, would_add, duplicates, ...
    warnings: List[str]
    kind: str = KIND_PERSON        # KIND_GROUP for a group chat (D37)
    display_name: str = ""         # the other person's name, or the group's name (header) or id
    date_order: Optional[str] = None   # how the dates were read (WhatsApp), recorded with the import

    @property
    def kinds(self) -> Dict[str, int]:
        return _kinds(self.messages)

    @property
    def is_group(self) -> bool:
        return self.kind == KIND_GROUP

    @property
    def members(self) -> int:
        """People besides you in this file."""
        return len(self.participants) - 1

    @property
    def another_chat(self) -> bool:
        """True when the file looks like a different chat with someone of the same name (D20)."""
        n = self.plan["in_saved_period"]
        return bool(self.plan["exists"]) and n >= SAME_CHAT_MIN_OVERLAP and \
            self.plan["duplicates_in_saved_period"] < SAME_CHAT_MIN_SHARE * n

    def another_chat_text(self) -> str:
        return (f"{self.plan['in_saved_period']} messages of this file fall in the period already saved for '{self.pid}', "
                f"but only {self.plan['duplicates_in_saved_period']} of them are saved: this looks like a different chat "
                f"with someone of the same name.")


def prepare_import(
    vault: Vault,
    path: Source,
    me: str,
    person: Optional[str] = None,
    names: Optional[Sequence[str]] = None,
    redact: str = "standard",
    fmt: str = "auto",
    on_warning: Optional[Callable[[str], None]] = None,
    group: bool = False,
    date_order: Optional[str] = None,
) -> ImportPlan:
    """Parse, check, redact and compare with the vault; raises ImporterError when the import must stop.
    `group`: save the file as a group chat (D37); its id comes from `person`, else from the file's header.
    `date_order`: "dmy" or "mdy" for a file whose dates fit both (WhatsApp). `path` may be the file's bytes."""
    text, raw = read_export(path)
    importer = detect(text) if fmt == "auto" else IMPORTERS[fmt]
    result = importer.parse(text, names=[n for n in names] if names else None, date_order=date_order)
    for w in result.warnings:
        if on_warning is not None:
            on_warning(w)
    if result.uncertain_names:
        raise ImporterError(
            f"The name(s) {', '.join(result.uncertain_names)} may be cut at a space, which would store the rest "
            'of the name at the start of every message. Pass both names with --names "Name One,Name Two" '
            "(full names, exactly as LINE shows them)."
        )
    if result.uncertain_date_order:
        raise ImporterError(DATE_ORDER_MESSAGE)
    count, listed = len(result.participants), ", ".join(result.participants) or "none"
    if group and count < 2:
        raise ImporterError(f"Found {count} participant(s) ({listed}). A group chat needs at least two people who wrote.")
    if not group and count > 2:
        raise ImporterError(
            f"Found {count} participants ({listed}). If this is a group chat, add --group to save it as one "
            "(and name it with --person ID). If it is a chat between two people, a name was read wrongly: "
            'pass both names with --names "Name One,Name Two".'
        )
    if not group and count < 2:
        raise ImporterError(f"Found {count} participant(s) ({listed}). A chat needs two people who wrote.")
    me = me.strip()
    if me not in result.participants:
        raise ImporterError(f"--me '{me}' is not one of the participants: {listed}")
    if group:
        other = ""
        title = (result.partner or "").strip()                 # the group's name in the header (LINE phone)
        if person:
            pid = slugify(person)
        elif title:
            try:
                pid = slugify(title)
            except StoreError:
                raise ImporterError("Cannot make an id from the group's name; give one with --person ID.") from None
        else:
            raise ImporterError("Give the group chat an id with --person ID (letters, digits, '-' or '_'), "
                                "for example --person family.")
        display = title or pid
    else:
        other = next(p for p in result.participants if p != me)
        pid = slugify(person) if person else slugify(other)
        display = other
    kind = KIND_GROUP if group else KIND_PERSON
    kept = [m for m in result.messages if m.kind != KIND_EMPTY]
    redacted, red = redact_messages(kept, redact)
    messages = assign_seq(redacted)
    parser = parser_id(importer)
    profile = redaction_profile(redact)
    plan = vault.plan_import(pid, me_name=me, participants=result.participants, messages=messages,
                             redaction_profile=profile, parser=parser, kind=kind)
    return ImportPlan(
        raw=raw, format=result.format, parser=parser, redact_mode=redact, profile=profile,
        participants=list(result.participants), me=me, other=other, pid=pid, parsed=len(result.messages),
        dropped_empty=len(result.messages) - len(kept), system_events=result.system_events,
        events=dict(result.events), redactions=red, messages=messages, plan=plan, warnings=list(result.warnings),
        kind=kind, display_name=display, date_order=result.date_order,
    )


def save_import(vault: Vault, p: ImportPlan) -> Dict[str, Any]:
    """Save a prepared import (merge by message key). Returns Vault.add_import's counts."""
    info = {
        "sha256": hashlib.sha256(p.raw).hexdigest(),
        "bytes": len(p.raw),
        "format": p.format,
        "parser": p.parser,
        "parsed": p.parsed,
        "dropped_empty": p.dropped_empty,
        "system_events": p.system_events,
        "events": p.events,
        "redact_mode": p.redact_mode,
        "redactions": p.redactions,
    }
    if p.date_order:
        info["date_order"] = p.date_order
    return vault.add_import(
        p.pid, display_name=p.display_name or p.other, me_name=p.me, participants=p.participants,
        source_format=p.format, messages=p.messages, import_info=info, redaction_profile=p.profile, parser=p.parser,
        kind=p.kind,
    )
