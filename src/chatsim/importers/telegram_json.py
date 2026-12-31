"""Telegram Desktop "Export chat history" of one chat, format "Machine-readable JSON": the file result.json.

Expected format (details in docs/TELEGRAM_FORMAT.md; built from Telegram Desktop's export layout, to be
checked with the owner's first real export):

    {
     "name": "小華",                          the chat's name: the other person, or the group
     "type": "personal_chat",                 or "private_group", "private_supergroup", ...
     "messages": [
      {"type": "message", "date": "2026-01-05T09:00:12", "from": "小明", "text": "早安"},
      {"type": "message", "date": "...", "from": "小華", "text": ["看 ", {"type": "link", "text": "https://example.com"}]},
      {"type": "message", "date": "...", "from": "小華", "photo": "photos/photo_1.jpg", "text": "a caption"},
      {"type": "message", "date": "...", "from": "小華", "media_type": "sticker", "sticker_emoji": "😂", "text": ""},
      {"type": "service", "date": "...", "actor": "小明", "action": "phone_call", "duration_seconds": 42, "text": ""}
     ]
    }

`date` is local time; it is cut to the minute like every other export (`seq` numbers repeats in one minute).
Names come whole from `from`, so --names is never needed. A photo or file with a caption becomes two
messages: the photo (kind photo) and the caption (text), because the caption is typed text and LINE
exports show them the same way. Forwarded messages are skipped and counted: nobody in the chat typed them (D18).
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Sequence, Set

from ..models import KIND_CALL, KIND_EMPTY, KIND_FILE, KIND_PHOTO, KIND_STICKER, KIND_TEXT, KIND_VIDEO, Message
from .base import ImporterError, ParseResult

DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})")
OBJECT_START_RE = re.compile(r"^\s*\{")
MESSAGES_RE = re.compile(r'"messages"\s*:\s*\[')
ITEM_TYPE_RE = re.compile(r'"type"\s*:\s*"(?:message|service)"')
ITEM_DATE_RE = re.compile(r'"date"\s*:\s*"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}')
# A whole-account export ("Export Telegram data"): many chats under "chats": {"about": ..., "list": [...]}.
ACCOUNT_RE = re.compile(r'"personal_information"\s*:\s*\{|"chats"\s*:\s*\{\s*"about"\s*:')

MEDIA_KINDS = {
    "sticker": KIND_STICKER,
    "video_file": KIND_VIDEO,
    "video_message": KIND_VIDEO,
    "animation": KIND_VIDEO,
    "voice_message": KIND_FILE,
    "audio_file": KIND_FILE,
}
# Other content without a kind of its own: "file" is the non-text catch-all, as for LINE.
OTHER_MEDIA_KEYS = ("file", "contact_information", "location_information", "poll", "game_title",
                    "invoice_information")
UNKNOWN_SENDER = "Deleted Account"

ACCOUNT_MESSAGE = (
    "This is an export of the whole Telegram account (it holds many chats). Export one chat instead: in "
    "Telegram Desktop open the chat, choose the menu (three dots) > Export chat history, format "
    "\"Machine-readable JSON\", and import the result.json it writes."
)


def _text(value: Any) -> str:
    """`text` is a string, or a list of strings and pieces like {"type": "link", "text": "..."}: join them."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        out = []
        for part in value:
            if isinstance(part, str):
                out.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                out.append(part["text"])
        return "".join(out)
    return ""


def _media_kind(item: Dict[str, Any]) -> Optional[str]:
    if "photo" in item:
        return KIND_PHOTO
    media = item.get("media_type")
    if isinstance(media, str) and media in MEDIA_KINDS:
        return MEDIA_KINDS[media]
    if media is not None or any(key in item for key in OTHER_MEDIA_KEYS):
        return KIND_FILE
    return None


def _name(value: Any) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else UNKNOWN_SENDER


class TelegramJsonImporter:
    name = "telegram_json"
    # Bump `version` whenever the same export would give different messages (see importers/base.py).
    #   v1 (2027-01-01): first version (docs/TELEGRAM_FORMAT.md).
    version = 1

    def sniff(self, text: str) -> float:
        head = text[:200_000].lstrip("\ufeff")
        if not OBJECT_START_RE.match(head):
            return 0.0
        if MESSAGES_RE.search(head) and ITEM_TYPE_RE.search(head) and ITEM_DATE_RE.search(head):
            return 0.95
        if ACCOUNT_RE.search(head):
            return 0.9          # parse() explains that one chat must be exported
        return 0.0

    def parse(self, text: str, names: Optional[Sequence[str]] = None,
              date_order: Optional[str] = None) -> ParseResult:
        """Parse result.json. `names` and `date_order` are not needed: names are whole and dates are ISO."""
        try:
            data = json.loads(text.lstrip("\ufeff"))
        except ValueError:
            raise ImporterError("The file is not valid JSON. A Telegram export is the result.json written by "
                                "\"Export chat history\" with the format \"Machine-readable JSON\".") from None
        if not isinstance(data, dict):
            raise ImporterError("The file is not a Telegram chat export (no chat object).")
        if "messages" not in data and ("chats" in data or "personal_information" in data):
            raise ImporterError(ACCOUNT_MESSAGE)
        items = data.get("messages")
        if not isinstance(items, list):
            raise ImporterError("The file has no list of messages; it is not a Telegram chat export.")
        title = data.get("name")
        partner = title.strip() if isinstance(title, str) and title.strip() else None

        messages: List[Message] = []
        events: Dict[str, int] = {}
        accounts: Dict[str, Set[str]] = {}
        bad_dates = 0

        def count(event: str) -> None:
            events[event] = events.get(event, 0) + 1

        for item in items:
            if not isinstance(item, dict):
                continue
            m = DATE_RE.match(str(item.get("date") or ""))
            if not m:
                bad_dates += 1
                continue
            ts = f"{m.group(1)}T{m.group(2)}:{m.group(3)}"
            kind_of_item = item.get("type")
            if kind_of_item == "service":
                action = item.get("action")
                action = action if isinstance(action, str) and action else "service"
                if action == "phone_call":
                    messages.append(Message(ts=ts, sender=_name(item.get("actor")), text="", kind=KIND_CALL))
                else:
                    count(action)
                continue
            if kind_of_item != "message":
                count(str(kind_of_item or "unknown"))
                continue
            if "forwarded_from" in item:
                count("forwarded")
                continue
            sender = _name(item.get("from"))
            account = item.get("from_id")
            if isinstance(account, str):
                accounts.setdefault(sender, set()).add(account)
            body = _text(item.get("text")).strip()
            kind = _media_kind(item)
            if kind is not None:
                messages.append(Message(ts=ts, sender=sender, text="", kind=kind))
                if body:                                  # the caption is typed text
                    messages.append(Message(ts=ts, sender=sender, text=body, kind=KIND_TEXT))
            else:
                messages.append(Message(ts=ts, sender=sender, text=body, kind=KIND_TEXT if body else KIND_EMPTY))

        if not messages and not events:
            raise ImporterError("No chat messages were found in the file.")
        warnings: List[str] = []
        if bad_dates:
            warnings.append(f"{bad_dates} item(s) without a readable date were ignored.")
        shared = sum(1 for ids in accounts.values() if len(ids) > 1)
        if shared:
            warnings.append(
                f"{shared} name(s) belong to more than one Telegram account (two people with the same name); their "
                "messages are stored under one name. Give one of them another name in your Telegram contacts and "
                "export again."
            )
        participants: List[str] = []
        for msg in messages:
            if msg.sender not in participants:
                participants.append(msg.sender)
        return ParseResult(
            format=self.name,
            messages=messages,
            participants=participants,
            system_events=sum(events.values()),
            warnings=warnings,
            events=dict(sorted(events.items())),
            partner=partner,
        )
