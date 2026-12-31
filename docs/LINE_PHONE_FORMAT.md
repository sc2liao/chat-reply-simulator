# LINE phone export format (observed)

This is what `importers/line_phone.py` implements (P8-1, parser `line_phone-v1`). It was derived from a short sample of a real export
made with the LINE phone app in the Traditional Chinese interface, given by the owner on 2027-01-01. Rules marked *expected* were not in that
sample: they come from how LINE writes the PC export and from other tools' reports, and the next sample must confirm them.
The examples below are invented.

## How the file is made

In the LINE app on the phone: open the chat, open its menu (top right), **設定** (Settings), **傳送聊天記錄** (Export chat history), and save
the text file. Menu names differ between LINE versions and between Android and iPhone.

Copy the file to the PC with a cable or a USB drive. Sending it by e-mail or through a cloud drive puts the chat on another company's server,
and a company cloud folder (OneDrive for work or school, SharePoint) is never the place for it (AGENTS.md, rule 2).

The phone keeps the history it has received since the app was installed or restored, so a phone export is usually longer than a PC export,
which holds only the messages loaded in the chat window (docs/LINE_PC_FORMAT.md).

## Layout

```
[LINE] 與小華的聊天記錄            <- header: "chat history with <the other person>"
儲存日期： 2026/02/01 10:00        <- header: when the file was saved (full-width colon, then a space)
                                   <- blank line
2026/01/05（一）                   <- day line: YYYY/MM/DD, then the Chinese weekday of that date in full-width parentheses
09:00→小明→早安                    <- HH:MM, TAB, sender, TAB, text   (→ stands for a tab character)
09:01→小華→[貼圖]                  <- non-text content: a word in square brackets
09:03→小華→[影片]
09:05→小明→☎ 您已取消通話          <- a call notice: the body starts with ☎ ("you cancelled the call")
                                   <- a blank line before each new day
2026/01/06（二）
08:30→小華→今天會下雨
```

| Item | Rule |
|---|---|
| Encoding / newlines | UTF-8. *Expected:* a BOM or CRLF line endings; handle them as the PC importer does (strip a BOM, split on `\n` only, strip a trailing `\r`). |
| Header | Line 1 `[LINE] 與<name>的聊天記錄` ("chat history with <name>"), line 2 `儲存日期： YYYY/MM/DD HH:MM` ("saved on"), then a blank line. The header is not a message. |
| Who is "me" | The name in line 1 is the other person, so the other participant is the one who saved the file. Notices are written from that side too: `☎ 您已取消通話` ("*you* cancelled the call") stands under the exporter's name. `sniff` prints this suggestion for `--me`, and the import window preselects it (a name you used before for "me" wins). |
| Day line | `YYYY/MM/DD` and the Chinese weekday of that date in full-width parentheses: `（日）` Sunday, `（一）` Monday, `（二）`, `（三）`, `（四）`, `（五）`, `（六）` Saturday. As on the PC (D14), a day line counts only when the weekday matches the date; otherwise the line is message text. In the sample every day line had its correct weekday. *Expected variants, accepted the same way:* half-width parentheses, `週一` or `星期一` inside them, `天` for Sunday. |
| Message line | `HH:MM`, a tab, the sender's name, a tab, the text. Split at the first two tabs only, so a tab inside the text stays. 24-hour time in the sample. *Expected variant:* `上午` or `下午` before the time on a phone set to 12-hour time (`下午9:05` is 21:05; `下午12:10` is 12:10; `上午12:10` is 00:10). |
| Names | Exact: the tabs show where a name ends, so a name with spaces needs no `--names`, and the cut-name check (D16) never applies. |
| Text | Emoji and other characters are kept. A message may end with spaces; they are removed, as on the PC. |
| Continuation | *Expected:* a message with several lines. A line that is not a day line, a message line or part of the header continues the current message; blank lines at its end are dropped. Other tools report that the phone app wraps such a message in double quotes (`"` before the first line, `"` after the last); when a message with several lines starts with `"` and ends with `"`, these two quotes are removed. Check this with the next sample. |
| Placeholders | Seen: `[貼圖]` sticker, `[影片]` video. *Expected:* `[照片]` photo; `[檔案]`, `[語音訊息]`, `[位置資訊]`, `[聯絡資訊]` file. Only these exact whole bodies. Any other body that is one word in square brackets stays text, and `sniff` and `import` count such messages in a warning (a count only, never the word: it could be typed text). |
| Calls | Seen: `☎ 您已取消通話`. Every body that starts with `☎` is kind `call`: missed, cancelled, or a finished call with its duration. |
| Notices | *Expected:* an unsent message (a body ending with `已收回訊息`) and LINE Pay texts, as on the PC (D18): skipped and counted by type. A line with a time and only one tab (no sender) is a notice too. |
| Resolution | Minutes. No seconds, no message IDs: `seq` numbers repeats in the same minute, as on the PC. |

## One person, one kind of export (D36)

The store refuses an import that was read by another parser (D15). A person saved from a LINE PC export (`line_pc-v3`) therefore cannot take a
phone export (`line_phone-v1`), and the other way round: the two apps write placeholders, calls and notices differently (`Stickers` against
`[貼圖]`), so the same message would get two different keys and be stored twice. `import` says so and explains what to do:
because the phone export is usually the longer one, import it as a new person (`--person NEW_ID`), compare the two with `stats`, and remove
the PC one when the phone one is complete.

## Parser versions

| Parser | Date | Change |
|---|---|---|
| `line_phone-v1` | 2027-01-01 | First version, as described above. |

## Not covered yet

* The English phone interface and other languages: header, day line, placeholder and call words differ. A sample is needed (like P8-2 for the PC).
* Group chats (P8-4, D37) are imported with `--group`: the header names the group (`[LINE] 週末小組的聊天記錄`, without 與), and the group's
  name becomes the id. *Expected, not seen yet*: group notices (someone joined, left, was invited, the group was renamed) are lines without a
  sender (`10:03` + tab + the notice), which the importer already skips as notices. A group sample would confirm it.
* Everything marked *expected* above.

## What the next sample should show

A few lines, **with names and text changed** (AGENTS.md, rule 1): a message with several lines, a photo, a file, a voice message, a finished
call and a missed call, an unsent message, and, if possible, an export from a phone set to 12-hour time and one from the English interface.
From a group chat: its first lines (the header) and a few notices (someone joined, left or was invited; the group's name or photo changed).
