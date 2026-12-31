"""WhatsApp "Export chat" (with or without media): the chat's text file (_chat.txt, "WhatsApp Chat with <name>.txt").

Expected layouts (details in docs/WHATSAPP_FORMAT.md; English phone settings; to be checked with the owner's
first real export):

    Android  5/1/26, 21:05 - 小明: 早安                 24-hour time
             1/5/26, 9:05 PM - 小明: 早安               12-hour time (often a narrow space before PM)
    iOS      [5/1/26, 21:05:30] 小明: 早安
             [1/5/26, 9:05:30 PM] 小明: 早安

A line without this header continues the message above. After the header, a line without "Name: " is a
notice (Android: the encryption notice, someone joined, a new group name): skipped and counted, like LINE's
(D18). iOS puts an invisible mark (U+200E) before the text of lines it wrote itself (media, calls, notices;
group notices carry the group's name as the writer): such a line that is not media or a call is a notice too.
The marks are removed and narrow spaces (U+202F) read as spaces.

Day or month first follows the phone's settings, so the file decides: a first number above 12 means day first,
a second number above 12 means month first; otherwise the order in which the dates go forward. When both orders
fit (a short chat in which every day is 12 or less), `import` stops until the owner gives --date-order dmy|mdy,
as it does for names cut at a space (D16). A year written first (2026-01-05) is read as year, month, day.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Dict, List, Optional, Sequence, Tuple

from ..models import KIND_CALL, KIND_EMPTY, KIND_FILE, KIND_PHOTO, KIND_STICKER, KIND_TEXT, KIND_VIDEO, Message
from .base import ImporterError, ParseResult

DATE_ORDERS = ("dmy", "mdy")                      # what the owner can give with --date-order
ORDER_TEXT = {"dmy": "day/month/year", "mdy": "month/day/year", "ymd": "year/month/day"}

MARK = "\u200e"
INVISIBLE_RE = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
NARROW_SPACE_RE = re.compile("[\u00a0\u2007\u202f]")
_DATE = r"(\d{1,4})[/.\-](\d{1,2})[/.\-](\d{1,4})"
_TIME = r"(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?(?: ?([AaPp])\.? ?[Mm]\.?)?"
ANDROID_RE = re.compile(rf"^{_DATE},? {_TIME} [-\u2013] (.*)$")
IOS_RE = re.compile(rf"^\[{_DATE},? {_TIME}\] (.*)$")
MAX_NAME = 60

EDITED_RE = re.compile(r"\s*<This message was edited>\s*$", re.I)
# Whole bodies under a name that nobody typed: skipped and counted by type.
EVENT_BODIES = (
    ("deleted", re.compile(r"(?:This message was deleted|You deleted this message)\.?", re.I)),
    ("encryption", re.compile(r"Messages and calls are end-to-end encrypted\b.*", re.I | re.S)),
    ("waiting", re.compile(r"Waiting for this message\b.*", re.I | re.S)),
)
# Lines without a name.
NOTICE_TYPES = (
    ("encryption", re.compile(r".*end-to-end encrypted.*", re.I | re.S)),
    ("security", re.compile(r".*security code.*", re.I | re.S)),
)
MEDIA_OMITTED_RE = re.compile(r"<Media omitted>", re.I)                                   # Android, without media
OMITTED_RE = re.compile(r"(image|video|GIF|sticker|audio|Contact card) omitted", re.I)    # iOS, without media
DOCUMENT_RE = re.compile(r"(?:\S.*\.\w{1,5}(?: \u2022 .*)? )?document omitted", re.I)     # iOS: "notes.pdf • 2 pages document omitted"
ATTACHED_IOS_RE = re.compile(r"<attached: ([^>]+)>", re.I)                                # iOS, with media
ATTACHED_ANDROID_RE = re.compile(r"(\S.*\.\w{1,5}) \(file attached\)", re.I)              # Android, with media
CALL_RE = re.compile(r"(?:Missed )?(?:group )?(?:voice|video) call(?:,.*)?", re.I)
LOCATION_RE = re.compile(r"location: https?://\S+|Live location shared", re.I)
OMITTED_KINDS = {"image": KIND_PHOTO, "video": KIND_VIDEO, "gif": KIND_VIDEO, "sticker": KIND_STICKER,
                 "audio": KIND_FILE, "contact card": KIND_FILE}

Header = Tuple[Tuple[str, str, str], int, int, str]       # (date numbers as written, hour, minute, rest of the line)


def _header(line: str) -> Optional[Header]:
    m = ANDROID_RE.match(line) or IOS_RE.match(line)
    if not m:
        return None
    a, b, c, hh, mm, _ss, ampm, rest = m.groups()
    hour, minute = int(hh), int(mm)
    if minute > 59:
        return None
    if ampm:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if ampm in "Pp" else 0)
    elif hour > 23:
        return None
    return (a, b, c), hour, minute, rest


def _to_date(numbers: Tuple[str, str, str], order: str) -> Optional[date]:
    a, b, c = numbers
    try:
        if order == "ymd":
            return date(int(a), int(b), int(c)) if len(a) == 4 else None
        if len(c) not in (2, 4):
            return None
        year = int(c) + (2000 if len(c) == 2 else 0)
        day, month = (int(a), int(b)) if order == "dmy" else (int(b), int(a))
        return date(year, month, day)
    except ValueError:
        return None


def _goes_forward(dates: Sequence[Tuple[str, str, str]], order: str) -> bool:
    prev: Optional[date] = None
    for numbers in dates:
        d = _to_date(numbers, order)
        if d is None or (prev is not None and d < prev):
            return False
        prev = d
    return True


def choose_order(dates: Sequence[Tuple[str, str, str]]) -> Tuple[str, bool]:
    """(order, certain) for the dates of a file, as written ("5", "1", "26"), in file order."""
    if dates and all(len(a) == 4 for a, _, _ in dates):
        return "ymd", True
    day_first = any(int(a) > 12 for a, _, _ in dates)
    month_first = any(int(b) > 12 for _, b, _ in dates)
    if day_first != month_first:
        return ("dmy" if day_first else "mdy"), True
    if not day_first:
        fits = [order for order in DATE_ORDERS if _goes_forward(dates, order)]
        if len(fits) == 1:
            return fits[0], True
    return "dmy", False


def _file_kind(name: str) -> str:
    lower = name.lower()
    ext = lower.rsplit(".", 1)[-1]
    if lower.startswith("stk-") or "sticker" in lower:
        return KIND_STICKER
    if ext in ("jpg", "jpeg", "png", "heic", "webp"):
        return KIND_PHOTO
    if ext in ("mp4", "mov", "3gp", "mkv", "avi", "gif"):
        return KIND_VIDEO
    return KIND_FILE


def _body_kind(body: str) -> str:
    if not body or body == "null":
        return KIND_EMPTY
    if MEDIA_OMITTED_RE.fullmatch(body) or DOCUMENT_RE.fullmatch(body) or LOCATION_RE.fullmatch(body):
        return KIND_FILE
    m = OMITTED_RE.fullmatch(body)
    if m:
        return OMITTED_KINDS[m.group(1).lower()]
    if CALL_RE.fullmatch(body):
        return KIND_CALL
    return KIND_TEXT


def _split_sender(rest: str) -> Tuple[Optional[str], str]:
    """("name", body) for "name: body"; (None, line) for a notice. A name never holds quotes: those are
    notices like 'X changed the subject from "A" to "B: C"'."""
    name, sep, body = rest.partition(": ")
    name = INVISIBLE_RE.sub("", name).strip()
    if not sep or not name or len(name) > MAX_NAME or any(q in name for q in '"\u201c\u201d'):
        return None, rest
    return name, body


class WhatsAppTxtImporter:
    name = "whatsapp_txt"
    # Bump `version` whenever the same export would give different messages (see importers/base.py).
    #   v1 (2027-01-01): first version (docs/WHATSAPP_FORMAT.md).
    version = 1

    def sniff(self, text: str) -> float:
        hits = 0
        for raw in text[:300_000].lstrip("\ufeff").split("\n")[:3000]:
            line = NARROW_SPACE_RE.sub(" ", raw.rstrip("\r")).lstrip(MARK)
            if _header(line):
                hits += 1
                if hits >= 3:
                    return 0.9
        return 0.6 if hits else 0.0

    def parse(self, text: str, names: Optional[Sequence[str]] = None,
              date_order: Optional[str] = None) -> ParseResult:
        """Parse the whole export. `names` is not needed (": " ends every name); `date_order` ("dmy" or "mdy")
        is needed only when the file fits both orders (ParseResult.uncertain_date_order)."""
        if date_order is not None and date_order not in DATE_ORDERS:
            raise ImporterError(f"--date-order must be one of: {', '.join(DATE_ORDERS)}.")
        lines = [NARROW_SPACE_RE.sub(" ", ln.rstrip("\r")) for ln in text.lstrip("\ufeff").split("\n")]
        heads = [_header(ln.lstrip(MARK)) for ln in lines]
        dates = [h[0] for h in heads if h is not None]
        if not dates:
            raise ImporterError("No chat messages were found in the file.")
        compact = [d for i, d in enumerate(dates) if i == 0 or d != dates[i - 1]]
        if date_order is not None:
            order, certain = date_order, True
        else:
            order, certain = choose_order(compact)
        unreadable = sum(1 for d in set(compact) if _to_date(d, order) is None)
        if unreadable:
            if date_order is not None:
                raise ImporterError(
                    f"{unreadable} date(s) in the file cannot be read as {ORDER_TEXT[order]}: use the other "
                    "--date-order, or leave it out and let the file decide."
                )
            raise ImporterError(f"{unreadable} date(s) in the file cannot be read: the dates seem to be written "
                                "in more than one way.")
        backwards, prev_day = 0, None
        for d in compact:
            day = _to_date(d, order)
            if prev_day is not None and day is not None and day < prev_day:
                backwards += 1
            prev_day = day

        messages: List[Message] = []
        events: Dict[str, int] = {}
        partner: Optional[str] = None
        orphan_lines = 0
        cur: Optional[list] = None     # [ts, sender, marked, [body lines]]

        def count(event: str) -> None:
            events[event] = events.get(event, 0) + 1

        def flush() -> None:
            nonlocal cur, partner
            if cur is None:
                return
            ts, sender, marked, body_lines = cur
            cur = None
            body = EDITED_RE.sub("", INVISIBLE_RE.sub("", "\n".join(body_lines))).strip()
            for event, pattern in EVENT_BODIES:
                if pattern.fullmatch(body):
                    count(event)
                    if event == "encryption" and partner is None:
                        partner = sender                 # iOS: the chat's name writes this notice
                    return
            first, _, caption = body.partition("\n")
            attached = ATTACHED_IOS_RE.fullmatch(first) or ATTACHED_ANDROID_RE.fullmatch(first)
            if attached:
                messages.append(Message(ts=ts, sender=sender, text=first, kind=_file_kind(attached.group(1))))
                if caption.strip():
                    messages.append(Message(ts=ts, sender=sender, text=caption.strip(), kind=KIND_TEXT))
                return
            kind = _body_kind(body)
            if marked and kind in (KIND_TEXT, KIND_EMPTY):
                count("notice")                          # iOS: a line WhatsApp wrote, e.g. "X added Y"
                return
            messages.append(Message(ts=ts, sender=sender, text=body, kind=kind))

        for line, head in zip(lines, heads):
            if head is None:
                if cur is not None:
                    cur[3].append(line)
                elif line.strip():
                    orphan_lines += 1
                continue
            flush()
            numbers, hour, minute, rest = head
            day = _to_date(numbers, order)
            ts = f"{day:%Y-%m-%d}T{hour:02d}:{minute:02d}"
            sender, body = _split_sender(rest)
            if sender is None:
                plain = INVISIBLE_RE.sub("", body)
                count(next((n for n, p in NOTICE_TYPES if p.fullmatch(plain)), "notice"))
                continue
            cur = [ts, sender, body.startswith(MARK), [body]]
        flush()

        if not messages and not events:
            raise ImporterError("No chat messages were found in the file.")
        warnings: List[str] = []
        if orphan_lines > 5:
            warnings.append(f"{orphan_lines} lines could not be placed in any message and were ignored.")
        if backwards:
            warnings.append(
                f"The date goes back {backwards} time(s) in the file. If day and month were read the wrong way round, "
                "import with the other --date-order."
            )
        participants: List[str] = []
        for m in messages:
            if m.sender not in participants:
                participants.append(m.sender)
        return ParseResult(
            format=self.name,
            messages=messages,
            participants=participants,
            system_events=sum(events.values()),
            warnings=warnings,
            events=dict(sorted(events.items())),
            partner=partner,
            date_order=order,
            uncertain_date_order=not certain,
        )
