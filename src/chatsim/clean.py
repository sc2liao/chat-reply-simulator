"""Cleaning helpers: redaction, de-duplication numbering, bursts, sessions, exchanges.

Order used by `chatsim import`:  parse -> drop empty -> redact -> assign_seq -> store.
Later phases call merge_bursts / sessionize / iter_exchanges on stored messages.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from typing import Dict, Iterator, List, Sequence, Tuple

from .models import EMAIL_TOKEN, ID_TOKEN, KIND_EMPTY, KIND_TEXT, NUMBER_TOKEN, URL_TOKEN, Exchange, Message, Turn, ts_minutes

# --------------------------------------------------------------------- redaction
# Best effort only: it removes the obvious identifiers (links, e-mails, ID numbers,
# long digit runs). It cannot guarantee that no personal data remains.

_URL_CHARS = r"A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%"          # ASCII only: stops at CJK punctuation
URL_RE = re.compile(r"(?:https?://|www\.)[" + _URL_CHARS + r"]+", re.IGNORECASE)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")

# A link typed without http:// or www. ("shopee.tw", "youtu.be/abc"). People also skip the space
# after a full stop ("ok.me too", "thanks.be careful", "Apple.TV"), so (standard-v2):
#   * a common domain ending in lower case counts on its own: google.com, shopee.com.tw;
#   * any other listed ending counts only with a path after it: youtu.be/abc, lin.ee/x, t.me/x.
_STRONG_TLDS = "com|net|org|edu|gov|tw|jp|uk|cn|hk|kr"
_WEAK_TLDS = "me|be|tv|co|us|io|ly|gl|cc|app|info|dev|is|ee|to|in|dm|gle|gd|link|site|xyz|shop|page"
BARE_URL_RE = re.compile(
    r"(?<![A-Za-z0-9\-.@])(?:[A-Za-z0-9\-]+\.)+"
    r"(?:(?i:" + _STRONG_TLDS + "|" + _WEAK_TLDS + r")/[" + _URL_CHARS + r"]*"   # any listed ending + a path
    r"|(?:" + _STRONG_TLDS + r")(?![A-Za-z0-9\-]))"                               # common ending, lower case
)
TW_ID_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z][12]\d{8}(?![A-Za-z0-9])")

# A date such as 2026.12.30 is kept; other runs of 8+ digits become <NUMBER> (standard-v2):
#   * digits with hyphens or dots between them: 0912345678, 0912-345-678, 123-456-789012;
#   * spaces too when it looks like a phone number (starts with 0 or follows "+"): 0912 345 678, +886 912 345 678;
#   * card-like groups of four: 1234 5678 9012.
# A list such as "100 200 300" is not one number and is kept.
_DATE_ALT = r"(?:19|20)\d{2}[.\-/](?:0?[1-9]|1[0-2])[.\-/](?:0?[1-9]|[12]\d|3[01])"
_PHONE = r"(?:0|(?<=\+)\d|(?<=\+ )\d)(?:[ \-.]?\d){7,}"
_CARD = r"\d{4}(?: \d{4}){2,}"
_RUN = r"\d(?:[\-.]?\d){7,}"
LONG_NUM_RE = re.compile(
    r"(?<!\d)(?:(?P<date>" + _DATE_ALT + r")(?!\d)|(?P<run>" + _PHONE + "|" + _CARD + "|" + _RUN + r")(?!\d))"
)

# If the message talks about accounts, cards, passwords, codes..., even 4-digit runs are masked.
SENSITIVE_RE = re.compile(
    r"帳號|帳戶|账号|账户|轉帳|转账|匯款|汇款|末[三四五345]碼?|卡號|卡号|信用卡|金融卡|密碼|密码|驗證碼|验证码|身分證|身份證"
    r"|(?<![A-Za-z])(?:password|passcode|otp|iban|swift|pin)(?![A-Za-z])",
    re.IGNORECASE,
)
SHORT_NUM_RE = re.compile(r"(?<!\d)\d{4,}(?!\d)")

REDACT_MODES = ("standard", "off")

# Bump this whenever the redaction rules above change in a way that alters stored text.
# Stored text is part of the de-duplication key, so a person must always be imported with
# the same profile (store.add_import refuses a mismatch instead of silently duplicating).
#   1 (2026-12-30): first rules.
#   2 (2026-12-31): fewer false alarms: "ok.me", "Apple.TV", "100 200 300" are kept (see above).
REDACTION_VERSION = 2


def redaction_profile(mode: str) -> str:
    """Name of the redaction settings, e.g. "standard-v2" or "off"."""
    if mode not in REDACT_MODES:
        raise ValueError(f"redaction mode must be one of {REDACT_MODES}")
    return f"standard-v{REDACTION_VERSION}" if mode == "standard" else "off"


def redact(text: str) -> Tuple[str, Dict[str, int]]:
    """Mask identifiers in one message text. Returns (new_text, counts by kind)."""
    counts = {"url": 0, "email": 0, "id": 0, "number": 0}
    if not text:
        return text, counts

    def url_sub(m: "re.Match[str]") -> str:
        s = m.group(0)
        tail = ""
        while s and s[-1] in ".,;:!?)'\"]":
            tail = s[-1] + tail
            s = s[:-1]
        counts["url"] += 1
        return URL_TOKEN + tail

    def email_sub(_m: "re.Match[str]") -> str:
        counts["email"] += 1
        return EMAIL_TOKEN

    def id_sub(_m: "re.Match[str]") -> str:
        counts["id"] += 1
        return ID_TOKEN

    def num_sub(m: "re.Match[str]") -> str:
        if m.re is LONG_NUM_RE and m.group("date"):
            return m.group(0)
        counts["number"] += 1
        return NUMBER_TOKEN

    out = URL_RE.sub(url_sub, text)
    out = EMAIL_RE.sub(email_sub, out)
    out = BARE_URL_RE.sub(url_sub, out)
    out = TW_ID_RE.sub(id_sub, out)
    out = LONG_NUM_RE.sub(num_sub, out)
    if SENSITIVE_RE.search(out):
        out = SHORT_NUM_RE.sub(num_sub, out)
    return out, counts


def redact_messages(messages: Sequence[Message], mode: str = "standard") -> Tuple[List[Message], Dict[str, int]]:
    """Redact text messages. Returns (messages, totals). mode: "standard" or "off"."""
    if mode not in REDACT_MODES:
        raise ValueError(f"redaction mode must be one of {REDACT_MODES}")
    totals = {"url": 0, "email": 0, "id": 0, "number": 0, "messages_changed": 0}
    if mode == "off":
        return list(messages), totals
    out: List[Message] = []
    for m in messages:
        if m.kind != KIND_TEXT or not m.text:
            out.append(m)
            continue
        new_text, counts = redact(m.text)
        if new_text != m.text:
            totals["messages_changed"] += 1
            for k, v in counts.items():
                totals[k] += v
            m = replace(m, text=new_text)
        out.append(m)
    return out, totals


# --------------------------------------------------------------------- de-duplication
def assign_seq(messages: Sequence[Message]) -> List[Message]:
    """Number identical (ts, sender, text) messages 0, 1, 2... in file order.

    Run this AFTER redaction: two different links both become "<URL>" and must
    then be told apart.
    """
    seen: Counter = Counter()
    out: List[Message] = []
    for m in messages:
        k = (m.ts, m.sender, m.text)
        out.append(replace(m, seq=seen[k]))
        seen[k] += 1
    return out


# --------------------------------------------------------------------- turns / sessions
def merge_bursts(messages: Sequence[Message], gap_minutes: int = 2) -> List[Turn]:
    """Group consecutive messages from the same sender (each within `gap_minutes` of the previous)."""
    turns: List[Turn] = []
    last_minute = None
    for m in sorted(messages, key=lambda x: x.ts):  # stable: keeps file order inside a minute
        if m.kind == KIND_EMPTY:
            continue
        minute = ts_minutes(m.ts)
        if turns and turns[-1].sender == m.sender and last_minute is not None and minute - last_minute <= gap_minutes:
            turns[-1].parts.append(m)
        else:
            turns.append(Turn(sender=m.sender, parts=[m]))
        last_minute = minute
    return turns


def sessionize(turns: Sequence[Turn], gap_hours: float = 6) -> List[List[Turn]]:
    """Split turns into conversations wherever the silence is longer than `gap_hours`."""
    gap = gap_hours * 60
    sessions: List[List[Turn]] = []
    prev_end = None
    for t in turns:
        if sessions and prev_end is not None and ts_minutes(t.start) - prev_end <= gap:
            sessions[-1].append(t)
        else:
            sessions.append([t])
        prev_end = ts_minutes(t.end)
    return sessions


def iter_exchanges(
    sessions: Sequence[Sequence[Turn]],
    responder: str,
    context_turns: int = 4,
    replies_only: bool = True,
) -> Iterator[Exchange]:
    """Yield (previous turns -> reply) pairs where `responder` is the one answering.

    The reply must contain real text. With replies_only (default) it must also
    answer the other person, i.e. follow a turn from someone else; the person's
    own follow-up messages and conversation openers are skipped.
    """
    for turns in sessions:
        for i, turn in enumerate(turns):
            if turn.sender != responder or not turn.is_spoken:
                continue
            if replies_only and (i == 0 or turns[i - 1].sender == responder):
                continue
            yield Exchange(context=list(turns[max(0, i - context_turns):i]), reply=turn)
