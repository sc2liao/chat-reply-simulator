"""LINE phone app "Export chat history" text file (傳送聊天記錄), Traditional Chinese interface.

Observed format (details and caveats in docs/LINE_PHONE_FORMAT.md):

    [LINE] 與小華的聊天記錄              header: "chat history with <the other person>"
    儲存日期： 2026/02/01 10:00          header: when the file was saved
    2026/01/05（一）                     day line: date + the Chinese weekday of that date
    09:00<TAB>小明<TAB>早安                HH:MM, tab, sender, tab, text
    09:01<TAB>小華<TAB>[貼圖]              non-text content: a word in square brackets
    09:05<TAB>小明<TAB>☎ 您已取消通話      a call notice starts with ☎

The tabs show exactly where a name ends, so names are read as they are (no --names, no cut names).
A date inside a message ("2026/12/30（四）" with the wrong weekday) is not a day line: as for the
PC export (D14), the weekday must match the date. Rules that the first sample did not show
(several-line messages, 12-hour times, notices) follow the documented expectations.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Dict, List, Optional, Sequence, Tuple

from ..models import KIND_CALL, KIND_EMPTY, KIND_FILE, KIND_PHOTO, KIND_STICKER, KIND_TEXT, KIND_VIDEO, Message
from .base import ImporterError, ParseResult

HEADER_RE = re.compile(r"^\[LINE\][ \t]*(?:與)?(.+?)的聊天記錄[ \t]*$")
SAVED_RE = re.compile(r"^儲存日期[:：]")
DATE_RE = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})[ \t]*[（(](?:週|星期)?([日天一二三四五六])[）)][ \t]*$")
# Optional 上午/下午 (a phone set to 12-hour time), HH:MM, a tab, then "sender<TAB>text".
MSG_RE = re.compile(r"^(?:(上午|下午)[ \t]*)?(\d{1,2}):(\d{2})\t(.*)$")

WEEKDAY_CHARS = "一二三四五六日"        # date.weekday(): Monday = 0 ... Sunday = 6

# Whole-message bodies that stand for non-text content. 貼圖 and 影片 were in the sample; the others
# are expected. Location and contact cards have no kind of their own: "file" is the non-text catch-all.
PLACEHOLDER_KINDS = {
    "[照片]": KIND_PHOTO,
    "[貼圖]": KIND_STICKER,
    "[影片]": KIND_VIDEO,
    "[檔案]": KIND_FILE,
    "[語音訊息]": KIND_FILE,
    "[位置資訊]": KIND_FILE,
    "[聯絡資訊]": KIND_FILE,
}
UNKNOWN_BRACKET_RE = re.compile(r"\[[^\[\]\s]{1,12}\]")
CALL_MARK = "☎"

# LINE notices that nobody typed: skipped and counted by type, as for the PC export (D18).
EVENT_FULL = (
    ("unsent", re.compile(r".{0,40}已收回(?:了)?訊息[。.]?")),
)
EVENT_SEARCH = (
    ("transfer", re.compile(r"NT\$ ?[\d,]+(?:\.\d+)?的轉帳|轉帳給您|轉帳失敗")),
)


def _classify(line: str) -> Tuple[str, object]:
    """("date", date) | ("datelike", None) | ("msg", (h, m, sender, text)) | ("notice", (h, m, text)) | ("other", None)."""
    m = DATE_RE.match(line)
    if m:
        try:
            day = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return "datelike", None
        mark = m.group(4)
        expected = WEEKDAY_CHARS[day.weekday()]
        if mark == expected or (mark == "天" and expected == "日"):
            return "date", day
        return "datelike", None
    m = MSG_RE.match(line)
    if m:
        ampm, hh, mm, rest = m.groups()
        hour, minute = int(hh), int(mm)
        if minute > 59:
            return "other", None
        if ampm:
            if not 1 <= hour <= 12:
                return "other", None
            hour = hour % 12 + (12 if ampm == "下午" else 0)
        elif hour > 23:
            return "other", None
        sender, sep, text = rest.partition("\t")
        sender = sender.strip()
        if not sep:
            return "notice", (hour, minute, rest)
        if not sender:
            return "notice", (hour, minute, text)
        return "msg", (hour, minute, sender, text)
    return "other", None


def _event_type(body: str) -> Optional[str]:
    for name, pattern in EVENT_FULL:
        if pattern.fullmatch(body):
            return name
    for name, pattern in EVENT_SEARCH:
        if pattern.search(body):
            return name
    return None


def _body_kind(body: str) -> str:
    if not body:
        return KIND_EMPTY
    if body in PLACEHOLDER_KINDS:
        return PLACEHOLDER_KINDS[body]
    if body.startswith(CALL_MARK):
        return KIND_CALL
    return KIND_TEXT


def _unquote(body: str) -> str:
    """A message of several lines is reported to come wrapped in double quotes: remove that pair."""
    if "\n" in body and len(body) >= 2 and body.startswith('"') and body.endswith('"'):
        return body[1:-1].strip()
    return body


class LinePhoneImporter:
    name = "line_phone"
    # Bump `version` whenever the same export would give different messages (see importers/base.py).
    #   v1 (2027-01-01): first version, from a Traditional Chinese sample (docs/LINE_PHONE_FORMAT.md).
    version = 1

    def sniff(self, text: str) -> float:
        head = text[:300_000].lstrip("\ufeff")
        lines = head.split("\n")
        header = bool(lines) and HEADER_RE.match(lines[0].rstrip("\r")) is not None
        dates = msgs = 0
        for raw in lines:
            kind, _ = _classify(raw.rstrip("\r"))
            if kind == "date":
                dates += 1
            elif kind == "msg":
                msgs += 1
        if not dates or not msgs:
            return 0.0
        if header:
            return 0.95
        return 0.85 if msgs >= 5 else 0.6

    def parse(self, text: str, names: Optional[Sequence[str]] = None,
              date_order: Optional[str] = None) -> ParseResult:
        """Parse the whole export. `names` is not needed: the tabs mark every name exactly.
        `date_order` is ignored: the dates are written year first."""
        lines = [ln.rstrip("\r") for ln in text.lstrip("\ufeff").split("\n")]
        header = HEADER_RE.match(lines[0]) if lines else None
        partner = header.group(1).strip() if header else None

        messages: List[Message] = []
        events: Dict[str, int] = {}
        warnings: List[str] = []
        orphan_lines = datelike_text = unknown_brackets = 0
        current_date: Optional[date] = None
        cur: Optional[list] = None   # [ts, sender, [body lines]]

        def count(event: str) -> None:
            events[event] = events.get(event, 0) + 1

        def flush() -> None:
            nonlocal cur, unknown_brackets
            if cur is None:
                return
            ts, sender, body_lines = cur
            cur = None
            body = _unquote("\n".join(body_lines).strip())
            event = _event_type(body) if body else None
            if event:
                count(event)
                return
            kind = _body_kind(body)
            if kind == KIND_TEXT and UNKNOWN_BRACKET_RE.fullmatch(body):
                unknown_brackets += 1
            messages.append(Message(ts=ts, sender=sender, text=body, kind=kind))

        for i, line in enumerate(lines):
            kind, data = _classify(line)
            if kind == "date":
                flush()
                current_date = data  # type: ignore[assignment]
                continue
            if kind in ("msg", "notice"):
                if current_date is None:
                    orphan_lines += 1
                    continue
                flush()
                if kind == "notice":
                    hour, minute, body = data  # type: ignore[misc]
                    count(_event_type(body.strip()) or "notice")
                    continue
                hour, minute, sender, body = data  # type: ignore[misc]
                cur = [f"{current_date:%Y-%m-%d}T{hour:02d}:{minute:02d}", sender, [body]]
                continue
            if cur is not None:
                cur[2].append(line)
                if kind == "datelike":
                    datelike_text += 1
            elif current_date is None and i < 2 and (HEADER_RE.match(line) or SAVED_RE.match(line)):
                continue    # the two header lines
            elif line.strip():
                orphan_lines += 1
        flush()

        if not messages and not events:
            raise ImporterError("No chat messages were found in the file.")
        if orphan_lines > 5:
            warnings.append(f"{orphan_lines} lines could not be placed in any message and were ignored.")
        if datelike_text:
            warnings.append(
                f"{datelike_text} line(s) inside messages look like day lines, but the weekday does not match the date; "
                "they were kept as message text."
            )
        if unknown_brackets:
            warnings.append(
                f"{unknown_brackets} message(s) are one word in square brackets that is not a known LINE placeholder; "
                "they were kept as text. If they stand for LINE content (an album, a note, ...), report the word so it can be added."
            )

        participants: List[str] = []
        for m in messages:
            if m.sender not in participants:
                participants.append(m.sender)
        if partner is not None and len(participants) == 2 and partner not in participants:
            warnings.append("The name in the file's header is not one of the two senders.")

        return ParseResult(
            format=self.name,
            messages=messages,
            participants=participants,
            system_events=sum(events.values()),
            warnings=warnings,
            events=dict(sorted(events.items())),
            partner=partner,
        )
