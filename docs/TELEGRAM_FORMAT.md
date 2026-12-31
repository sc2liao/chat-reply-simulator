# Telegram export format (expected)

This is what `importers/telegram_json.py` implements (P8-3, parser `telegram_json-v1`). It follows the layout that Telegram Desktop writes
for "Export chat history" in the format "Machine-readable JSON". No export from the owner has been checked yet: the first real one should be
checked with `chatsim sniff` and `chatsim import --dry-run` (both print counts and names only). The examples below are invented.

## How the file is made

Only Telegram Desktop (the PC program) exports chats; the phone apps do not. In Telegram Desktop: open the chat, open its menu (the three
dots at the top right), **Export chat history**. Untick photos, videos, voice messages and files (chatsim does not need them, and the export
is smaller), set **Format** to **Machine-readable JSON**, and click **Export**. Telegram writes a folder such as
`Downloads\Telegram Desktop\ChatExport_2026-02-01` with the file `result.json`: import that file.

Keep the folder outside the chatsim code folder and out of company cloud folders (OneDrive for work or school, SharePoint): it is private
(AGENTS.md, rules 1 and 2).

"Export Telegram data" in the settings exports the whole account (many chats in one `result.json`). chatsim refuses that file and says to
export one chat. The HTML format (`messages.html`) is not read either: choose JSON.

## Layout

```
{
 "name": "小華",                                   <- the chat's name: the other person, or the group
 "type": "personal_chat",                          <- or private_group, private_supergroup, public_supergroup, ...
 "id": 1000001,
 "messages": [
  {"id": 1, "type": "message", "date": "2026-01-05T09:00:12", "from": "小明", "from_id": "user1", "text": "早安"},
  {"id": 2, "type": "message", "date": "2026-01-05T09:01:05", "from": "小華", "from_id": "user2",
   "text": ["看這個 ", {"type": "link", "text": "https://example.com/a"}]},
  {"id": 3, "type": "message", "date": "2026-01-05T09:01:40", "from": "小華", "photo": "photos/photo_1.jpg", "text": "海邊"},
  {"id": 4, "type": "message", "date": "2026-01-05T09:02:00", "from": "小明", "media_type": "sticker", "sticker_emoji": "😂", "text": ""},
  {"id": 5, "type": "service", "date": "2026-01-05T09:05:00", "actor": "小明", "action": "phone_call", "duration_seconds": 42, "text": ""}
 ]
}
```

| Field | How chatsim reads it |
|---|---|
| `name` | The chat's name. In a chat of two it is the other person, so `sniff` suggests the other name as `--me` (`partner`, like the LINE phone header). In a group it is the group's name, and `import --group` makes the group's id from it unless `--person` is given. |
| `date` | Local time of the PC that exported. Cut to the minute like every other export (`seq` numbers repeats in one minute); `date_unixtime` is not used. |
| `from` | The writer's name, whole (no `--names` needed). Missing or empty (a deleted account): `Deleted Account`. Two accounts with the same name (`from_id` differs) give a warning: their messages would be stored under one name. |
| `text` | A string, or a list of strings and pieces with a `text` field (links, bold, mentions, custom emoji): joined in order. An edited message holds its final text. |

## Kinds

| In the file | Stored as |
|---|---|
| text only | `text` |
| `photo` | `photo`; a caption becomes a second message (kind `text`, same time and writer), because the caption is typed text |
| `media_type` `sticker` | `sticker` (its `sticker_emoji` is not stored: nobody typed it) |
| `media_type` `video_file`, `video_message` (round video), `animation` (GIF) | `video` |
| `media_type` `voice_message`, `audio_file`; `file`; a contact, location, poll or game | `file` (the non-text catch-all, as for LINE) |
| service `action` `phone_call` | `call`, written by the `actor` (the caller) |
| no text and no media | `empty` (dropped by `import`) |

Captions follow every kind of media the same way (photo, video, file).

## Skipped and counted

Like LINE's notices (D18), these are skipped and counted by type in `sniff` and `import` ("system lines skipped"):

* every other service line, counted by its `action` (`pin_message`, `invite_members`, `create_group`, `edit_group_title`, `group_call`, ...);
* forwarded messages (`forwarded_from`), counted as `forwarded`: nobody in the chat typed them;
* items without a readable `date` (a warning gives their number).

## One person, one kind of export (D36)

A person saved from a LINE export does not take a Telegram export, and the other way round: the apps write stickers, calls and notices
differently, so the same message could be stored twice. Import the Telegram export as a new person (`--person NEW_ID`).

## Parser versions

* `telegram_json-v1` (2027-01-01): first version.

## Not covered yet

* Secret chats (Telegram Desktop cannot export them) and channels (one writer: `import` needs two people who wrote).
* Whether a deleted account really comes as a missing `from`: checked only when such a chat is exported.
