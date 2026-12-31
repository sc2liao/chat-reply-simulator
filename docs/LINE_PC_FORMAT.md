# LINE PC export format (observed)

This is what `importers/line_pc.py` implements. It was derived from one real export made with
LINE for PC (English interface, Windows) and checked against it. The examples below are invented.

## How the file is made

In LINE for PC: open the chat, open the chat menu (top right), choose **Save chat**, save as a text file.
Menu names differ a little between LINE versions.

**Caveat:** the PC app saves only the messages that are currently loaded in the chat window. To export a long
history, scroll up until the old messages have loaded, then save. Exports of different dates may overlap;
importing them one after another into the same person is safe (duplicates are skipped, see "Merging").

## Layout

```
2026.01.05 Monday               <- day line: YYYY.MM.DD, then the English weekday of that date
09:00 小明 早安                   <- HH:MM, one space, sender name, one space, text
09:05 小明 第一行                 <- a message that continues on the next lines:
第二行                            <-   plain lines, no quote or indent; some may be blank
                                  <-
第四行
09:06 小華 Stickers              <- non-text content shows as a plain English word
09:07 小明 03:25                 <- a call that took place: only its duration
09:08 小華 報告 v2.pdf           <- a file: only its name
09:12 Message unsent.            <- system line: time + text, no sender
09:13 小華 unsent a message.     <- a LINE notice under a name: nobody typed it
2026.01.06 Tuesday
```

| Item | Rule |
|---|---|
| Encoding / newlines | UTF-8 (a BOM is tolerated). The reference export had LF line endings and no BOM; CRLF works too. The importer splits on `\n` only and strips a trailing `\r`, so U+2028 and similar characters inside a message do not split it. |
| Header | None seen. Lines before the first day line are ignored (warning if more than 5). |
| Day line | `YYYY.M.D` followed by the English weekday of that date (`Monday` or `Mon`, any case). A date with no weekday, a wrong one, or an impossible date is ordinary message text, counted in a warning (decision D14). The reason: Chinese has no spaces, so a line such as `2026.12.30 去台北` inside a message would otherwise look like "date + one word", and the following messages would get the wrong date. |
| Message line | `HH:MM`, one space, then `<name> <text>`. Hour must be 0-23, minute 0-59, otherwise the line is ordinary text. |
| Continuation | Any other line belongs to the current message (blank lines too). A time-like line that does not start with a known name is also kept as continuation, with a warning. |
| Placeholders | Whole-body words: `Photos`, `Stickers`, `Videos` (kinds photo/sticker/video), `Missed call`, `Canceled`, `No answer` (kind call). Since `line_pc-v3`: a body that is only a duration (`03:25`, `1:02:03`) is a call that took place (kind call; a message that is only a typed time such as `10:30` is read as a call too, which is rare), and a one-line body that is a file name with a common extension and no slash (`notes.pdf`) is kind file. Voice messages and locations were not seen; add them in `PLACEHOLDER_KINDS` when a sample shows up. |
| Notices | Nobody typed these, so they are skipped and counted by type (`sniff` and `import` print the counts; `person.json` keeps them per import as `events`): `HH:MM Message unsent.` (no sender) and `HH:MM <name> unsent a message.` (type `unsent`), `Gifted you ...` (`gift`), `... made an <u>announcement</u>.` (`announcement`), and LINE Pay notices: Chinese system text with `NT$<amount>的轉帳`, `轉帳給您` or `轉帳失敗` (`transfer`). A person typing about a transfer in their own words ("我等下轉帳給你") is not matched. |
| Resolution | Minutes. No seconds, no message IDs. |
| Empty body | A name with nothing after it. If the text starts on the next line it is a normal message; if nothing follows, kind `empty` (dropped by `import`). |

## Names

Sender and text are separated by a single space, so a line alone cannot say where the name ends.
The importer therefore learns the names from the file: the first word after the time, counted over all
message lines; words that start at least 2% of the lines are names (at most 8), and together they must explain
at least 98% of the lines, otherwise the import stops and asks for `--names "A,B"`.
A name that contains a space (for example "Mary Ann") is first detected as "Mary". The importer flags a name when at least
90% of its lines start with the same second word: `sniff` warns, and `import` stops until you pass the names, e.g.
`--names "Mary Ann,Bob"` (decision D16). Someone who starts almost every message with the same word is flagged too;
passing the names resolves that as well.

## Merging several exports of one chat

A stored message is identified by `(ts, sender, text, seq)`. `seq` counts identical messages that the same sender
sent in the same minute (0 for the first, 1 for the second, ...), because there are no message IDs.
Importing an overlapping export adds only the messages that are not stored yet. `text` here is the stored,
**redacted** text, so every import of a person must use the same redaction profile (`REDACTION_VERSION` in
`clean.py`); the store refuses a mismatch. The same holds for the parser, which produces `ts` and `text`
(`LinePcImporter.version`, saved as `parser` in `person.json`, decision D15):

| Parser | Date | Change |
|---|---|---|
| `line_pc-v1` | 2026-12-30 | First version (not recorded in `person.json`). |
| `line_pc-v2` | 2026-12-31 | A day line needs the matching English weekday. |
| `line_pc-v3` | 2026-12-31 | LINE notices are skipped and counted (unsent, gift, announcement, transfer); call durations become kind call, bare file names kind file. |

## What the reference export contained

No content and no counts from the real export are kept here: numbers about a real chat describe real people too (AGENTS.md, rule 1).
It contained mostly text; photo, sticker, video and call placeholders; a few `Message unsent.` lines; multi-line messages
(continuation lines, some blank); a few messages whose text starts on the line after the sender; and the same text sent twice
in the same minute (hence `seq`); the LINE notices, call durations and file names described above (handled since `line_pc-v3`);
LINE emoticon codes such as `(cool)` inside typed text (kept as text); and messages that are only a link (stored as `<URL>`
after redaction; they do not count as replies, see `models.has_own_text`).

## Not covered yet

* Chinese-language LINE PC exports and other locales: date, weekday, placeholder and notice words probably differ. A sample is needed.
  Since `line_pc-v2` such an export is not recognised (its day lines have no English weekday), which is safer than reading it with wrong placeholder kinds.
* Other LINE notices that were not in the reference export (album, note, poll, location, voice message, other payment texts):
  they are stored as typed text until a sample shows their exact form.
* LINE phone exports: a different, tab-separated format, described in `docs/LINE_PHONE_FORMAT.md` (importer `line_phone`, P8-1).
* Group chats (P8-4, D37): imported with `--group --person ID` (a PC export has no header with the group's name). Up to 8 writers are
  detected by themselves; in a bigger group, or when a quiet member writes under 2% of the lines, pass every writer with `--names`.
  Group notices (joined, left, invited, renamed) have not been seen in a PC export yet: until a sample shows their form, a notice written
  as `HH:MM <name> <notice>` is stored as if that member typed it. A group sample with names and text changed would settle it.

## Adding another format

1. Create `src/chatsim/importers/<app>.py` with a class that has `name`, `version`, `sniff(text) -> float`, `parse(text, names=None) -> ParseResult` (see `importers/base.py`).
2. Register an instance in `importers/__init__.py` (`IMPORTERS`).
3. Add a small **invented** sample to `tests/samples.py` and tests next to `tests/test_line_pc.py`.
4. Document the observed format in a new file here. Never commit a real export.
