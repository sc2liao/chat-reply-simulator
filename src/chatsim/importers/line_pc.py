"""LINE desktop (PC) "Save chat" text export, English interface.

Observed format (details and caveats in docs/LINE_PC_FORMAT.md):

    2026.01.05 Monday             day line: date + the English weekday of that date
    09:00 Name message text       HH:MM, one space, sender name, one space, text
    next line of the same msg     multi-line messages continue on plain lines
    09:12 Message unsent.         system line without a sender
    09:13 Name unsent a message.  a LINE notice under a name (skipped, like the line above)
    09:20 Name 12:34              the duration of a call that took place (kind call)
    09:21 Name notes.pdf          a file, shown as its bare name (kind file)

Because the sender is separated from the text by a single space, names are
learned from the file itself (or given with --names) instead of guessed per line.
A date inside a message ("2026.12.30 去台北") is not a day line: the weekday must match.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date
from typing import Dict, List, Optional, Sequence, Tuple

from ..models import KIND_CALL, KIND_EMPTY, KIND_FILE, KIND_PHOTO, KIND_STICKER, KIND_TEXT, KIND_VIDEO, Message
from .base import ImporterError, ParseResult

DATE_RE = re.compile(r"^(\d{4})\.(\d{1,2})\.(\d{1,2})(?:[ \t]+(\S+))?[ \t]*$")
TIMED_RE = re.compile(r"^(\d{1,2}):(\d{2}) (.*)$")
TAB_TIMED_RE = re.compile(r"^\d{1,2}:\d{2}\t")   # looks like the (unverified) mobile format

SYSTEM_LINES = frozenset({"Message unsent."})

# LINE notices that appear under a sender's name although nobody typed them. They are
# skipped and counted by type, like SYSTEM_LINES. Checked on the whole message body.
EVENT_FULL = (
    ("unsent", re.compile(r"unsent a message\.")),
    ("gift", re.compile(r"Gifted you .{1,60}")),
    ("announcement", re.compile(r"(?:.{1,60} )?made an <u>announcement</u>\.?")),
)
# LINE Pay transfer notices: Chinese system text with an amount ("...NT$500的轉帳", "轉帳給您").
# Searched anywhere in the body; a person typing "我轉帳給你" is not matched.
EVENT_SEARCH = (
    ("transfer", re.compile(r"NT\$ ?[\d,]+(?:\.\d+)?的轉帳|轉帳給您|轉帳失敗")),
)

# A call that took place shows only its duration as the whole message: "12:34" or "1:02:03".
# (A message that is only a typed time, "10:30", is read as a call too; rare, and it costs one message.)
CALL_DURATION_RE = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?")
# A file shows as its bare name: one line, no slash, a common extension.
FILE_RE = re.compile(
    r"[^\s/\\][^/\\\n]{0,150}\.(?:pdf|docx?|xlsx?|pptx?|txt|csv|md|zip|rar|7z|jpe?g|png|gif|heic|mp4|mov|m4a|mp3|wav|apk)",
    re.IGNORECASE,
)

# Whole-message bodies that stand for non-text content.
PLACEHOLDER_KINDS = {
    "Photos": KIND_PHOTO,
    "Stickers": KIND_STICKER,
    "Videos": KIND_VIDEO,
    "Missed call": KIND_CALL,
    "Canceled": KIND_CALL,
    "No answer": KIND_CALL,
}

MAX_AUTO_NAMES = 8        # at most this many participants are auto-detected
MIN_NAME_SHARE = 0.02     # a name must start at least 2% of the message lines
MIN_COVERAGE = 0.98       # detected names must explain at least 98% of message lines

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _weekday_matches(word: Optional[str], day: date) -> bool:
    """True if `word` is the English weekday of `day`, full or short ("Monday", "Mon"), any case."""
    if not word:
        return False
    name = WEEKDAYS[day.weekday()]
    return word.lower() in (name, name[:3])


def _classify(line: str) -> Tuple[str, object]:
    """Return ("date", date) | ("timed", (hour, minute, rest)) | ("datelike", None) | ("other", None).

    A day line is a date followed by its own English weekday ("2026.01.05 Monday").
    A real date without that weekday is "datelike": ordinary message text. This matters
    because Chinese has no spaces: "2026.12.30 去台北" inside a message looks like
    "date + one word", and reading it as a day line would give the following messages
    the wrong date.
    """
    m = DATE_RE.match(line)
    if m:
        try:
            day = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            day = None
        if day is not None:
            return ("date", day) if _weekday_matches(m.group(4), day) else ("datelike", None)
    m = TIMED_RE.match(line)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
        if hour < 24 and minute < 60:
            return "timed", (hour, minute, m.group(3))
    return "other", None


def _event_type(body: str) -> Optional[str]:
    """The kind of LINE notice this message body is ("unsent", "gift", ...), or None for a real message."""
    for name, pattern in EVENT_FULL:
        if pattern.fullmatch(body):
            return name
    for name, pattern in EVENT_SEARCH:
        if pattern.search(body):
            return name
    return None


def _body_kind(body: str) -> str:
    """Kind of a real message from its whole body: placeholder word, call duration, file name, or text."""
    if not body:
        return KIND_EMPTY
    if body in PLACEHOLDER_KINDS:
        return PLACEHOLDER_KINDS[body]
    if CALL_DURATION_RE.fullmatch(body):
        return KIND_CALL
    if FILE_RE.fullmatch(body):
        return KIND_FILE
    return KIND_TEXT


def _clean_names(names: Optional[Sequence[str]]) -> List[str]:
    out: List[str] = []
    for n in names or ():
        n = n.strip()
        if n and n not in out:
            out.append(n)
    return out


class LinePcImporter:
    name = "line_pc"
    # Bump `version` whenever the same export would give different messages (ts, sender,
    # text, kind or seq). Stored messages are de-duplicated by (ts, sender, text, seq), so
    # the vault refuses to mix parser versions (see importers.parser_id, Vault.add_import).
    #   v1 (2026-12-30): first version; not recorded in person.json.
    #   v2 (2026-12-31): a day line needs the matching English weekday.
    #   v3 (2026-12-31): LINE notices are skipped (unsent, gift, announcement, transfer);
    #                    call durations become kind call and bare file names kind file.
    version = 3

    # ------------------------------------------------------------------ sniff
    def sniff(self, text: str) -> float:
        head = text[:300_000].lstrip("\ufeff")
        dates = timed = tabbed = 0
        for raw in head.split("\n"):
            line = raw.rstrip("\r")
            kind, _ = _classify(line)
            if kind == "date":
                dates += 1
            elif kind == "timed":
                timed += 1
            elif TAB_TIMED_RE.match(line):
                tabbed += 1
        if not dates or not timed or tabbed > timed:
            return 0.0
        return 0.9 if timed >= 5 else 0.6

    # ------------------------------------------------------------------ names
    def _detect_names(self, timed_rests: List[str], warnings: List[str], uncertain: List[str]) -> List[str]:
        first_tokens: Counter = Counter()
        for rest in timed_rests:
            token = rest.split(" ", 1)[0]
            if token:
                first_tokens[token] += 1
        total = sum(first_tokens.values())
        if not total:
            raise ImporterError("No chat messages were found in the file.")
        candidates = [(t, c) for t, c in first_tokens.most_common(MAX_AUTO_NAMES) if c / total >= MIN_NAME_SHARE]
        covered = sum(c for _, c in candidates)
        if not candidates or covered / total < MIN_COVERAGE:
            raise ImporterError(
                'Could not tell who the participants are from the file. Pass them with --names "A,B" '
                "(in a group chat: every member who wrote, and add --group)."
            )
        names = [t for t, _ in candidates]
        # A name that contains a space shows up as "Mary" + the same second word every time.
        for name in names:
            following: Counter = Counter()
            for rest in timed_rests:
                if rest.startswith(name + " "):
                    tail = rest[len(name) + 1:].split(" ", 1)[0]
                    if tail:
                        following[tail] += 1
            n = sum(following.values())
            if n >= 5 and following.most_common(1)[0][1] / n >= 0.9:
                uncertain.append(name)
                warnings.append(
                    f"Every message from '{name}' starts with the same second word. "
                    "If the name contains a space, pass the full names with --names."
                )
        return names

    # ------------------------------------------------------------------ parse
    def parse(self, text: str, names: Optional[Sequence[str]] = None,
              date_order: Optional[str] = None) -> ParseResult:
        """Parse the whole export. `date_order` is ignored: the dates are written year first."""
        lines = [ln.rstrip("\r") for ln in text.lstrip("\ufeff").split("\n")]
        classified = [_classify(ln) for ln in lines]
        warnings: List[str] = []

        # Pass 1: collect the text after "HH:MM " on message-like lines to learn the names.
        timed_rests: List[str] = []
        seen_date = False
        for kind, data in classified:
            if kind == "date":
                seen_date = True
            elif kind == "timed" and seen_date:
                rest = data[2]  # type: ignore[index]
                if rest.strip() not in SYSTEM_LINES:
                    timed_rests.append(rest)

        explicit = _clean_names(names)
        uncertain: List[str] = []
        known = explicit if explicit else self._detect_names(timed_rests, warnings, uncertain)
        by_length = sorted(known, key=len, reverse=True)

        # Pass 2: build messages.
        messages: List[Message] = []
        events: Dict[str, int] = {}
        orphan_lines = 0
        attached_timed = 0
        datelike_text = 0
        current_date: Optional[date] = None
        cur: Optional[list] = None  # [ts, sender, [body lines]]

        def flush() -> None:
            nonlocal cur
            if cur is None:
                return
            ts, sender, body_lines = cur
            cur = None
            body = "\n".join(body_lines).strip()
            event = _event_type(body) if body else None
            if event:
                events[event] = events.get(event, 0) + 1
                return
            messages.append(Message(ts=ts, sender=sender, text=body, kind=_body_kind(body)))

        for line, (kind, data) in zip(lines, classified):
            if kind == "date":
                flush()
                current_date = data  # type: ignore[assignment]
                continue
            if kind == "timed":
                if current_date is None:
                    orphan_lines += 1
                    continue
                hour, minute, rest = data  # type: ignore[misc]
                if rest.strip() in SYSTEM_LINES:
                    flush()
                    events["unsent"] = events.get("unsent", 0) + 1
                    continue
                sender = None
                for name in by_length:
                    if rest == name or rest.startswith(name + " "):
                        sender = name
                        break
                if sender is not None:
                    flush()
                    body = rest[len(sender) + 1:]
                    ts = f"{current_date:%Y-%m-%d}T{hour:02d}:{minute:02d}"
                    cur = [ts, sender, [body]]
                elif cur is not None:
                    cur[2].append(line)
                    attached_timed += 1
                else:
                    orphan_lines += 1
                continue
            # plain line (or a date without its weekday): continuation of the current message
            if cur is not None:
                cur[2].append(line)
                if kind == "datelike":
                    datelike_text += 1
            elif line.strip():
                orphan_lines += 1
        flush()

        if orphan_lines > 5:
            warnings.append(f"{orphan_lines} lines could not be placed in any message and were ignored.")
        if datelike_text:
            warnings.append(
                f"{datelike_text} line(s) inside messages start with a date but have no matching English "
                "weekday, so they are not day lines; they were kept as message text."
            )
        if attached_timed:
            many = attached_timed > 5 and attached_timed > 0.02 * max(len(timed_rests), 1)
            warnings.append(
                f"{attached_timed} line(s) start with a time but not with a known sender name; "
                "they were attached to the previous message."
                + (" This may be a group chat or a wrong --names list." if many else "")
            )

        participants: List[str] = []
        seen = set()
        for m in messages:
            if m.sender not in seen:
                seen.add(m.sender)
                participants.append(m.sender)

        return ParseResult(
            format=self.name,
            messages=messages,
            participants=participants,
            system_events=sum(events.values()),
            warnings=warnings,
            uncertain_names=uncertain,
            events=dict(sorted(events.items())),
        )
