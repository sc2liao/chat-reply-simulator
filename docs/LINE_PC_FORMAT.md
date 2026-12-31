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
2026.01.05 Monday               <- date line: YYYY.MM.DD, then a weekday word (ignored)
09:00 小明 早安                   <- HH:MM, one space, sender name, one space, text
09:05 小明 第一行                 <- a message that continues on the next lines:
第二行                            <-   plain lines, no quote or indent; some may be blank
                                  <-
第四行
09:06 小華 Stickers              <- non-text content shows as a plain English word
09:12 Message unsent.            <- system line: time + text, no sender
2026.01.06 Tuesday
```

| Item | Rule |
|---|---|
| Encoding / newlines | UTF-8 (a BOM is tolerated), CRLF line endings. The importer splits on `\n` only and strips a trailing `\r`, so U+2028 and similar characters inside a message do not split it. |
| Header | None seen. Lines before the first date line are ignored (warning if more than 5). |
| Date line | `^YYYY.M.D` optionally followed by one word. Impossible dates are treated as ordinary text. |
| Message line | `HH:MM`, one space, then `<name> <text>`. Hour must be 0-23, minute 0-59, otherwise the line is ordinary text. |
| Continuation | Any other line belongs to the current message (blank lines too). A time-like line that does not start with a known name is also kept as continuation, with a warning. |
| Placeholders | Whole-body words: `Photos`, `Stickers`, `Videos` (kinds photo/sticker/video), `Missed call`, `Canceled`, `No answer` (kind call). Other kinds (voice messages, files, locations) were not seen; add them in `PLACEHOLDER_KINDS` when a sample shows up. |
| Unsent | `HH:MM Message unsent.` has no sender. Counted as a system event and skipped. |
| Resolution | Minutes. No seconds, no message IDs. |
| Empty body | A name with nothing after it. If the text starts on the next line it is a normal message; if nothing follows, kind `empty` (dropped by `import`). |

## Names

Sender and text are separated by a single space, so a line alone cannot say where the name ends.
The importer therefore learns the names from the file: the first word after the time, counted over all
message lines; words that start at least 2% of the lines are names (at most 8), and together they must explain
at least 98% of the lines, otherwise the import stops and asks for `--names "A,B"`.
A name that contains a space (for example "Mary Ann") is first detected as "Mary"; the importer warns when every
line of a name starts with the same second word. Fix it with `--names "Mary Ann,Bob"`.

## Merging several exports of one chat

A stored message is identified by `(ts, sender, text, seq)`. `seq` counts identical messages that the same sender
sent in the same minute (0 for the first, 1 for the second, ...), because there are no message IDs.
Importing an overlapping export adds only the messages that are not stored yet. `text` here is the stored,
**redacted** text, so every import of a person must use the same redaction profile (`REDACTION_VERSION` in
`clean.py`); the store refuses a mismatch.

## What the reference export contained

No content and no counts from the real export are kept here: numbers about a real chat describe real people too (AGENTS.md, rule 1).
It contained mostly text; photo, sticker, video and call placeholders; a few `Message unsent.` lines; multi-line messages
(continuation lines, some blank); a few messages whose text starts on the line after the sender; and the same text sent twice
in the same minute (hence `seq`).

## Not covered yet

* Chinese-language LINE PC exports and other locales: date, weekday and placeholder words probably differ. A sample is needed.
* LINE phone exports: reportedly tab-separated and different per language (unverified). A sample is needed (ROADMAP P8).
* Group chats: more than two names are detected, but `import` accepts exactly two for now.

## Adding another format

1. Create `src/chatsim/importers/<app>.py` with a class that has `name`, `sniff(text) -> float`, `parse(text, names=None) -> ParseResult` (see `importers/base.py`).
2. Register an instance in `importers/__init__.py` (`IMPORTERS`).
3. Add a small **invented** sample to `tests/samples.py` and tests next to `tests/test_line_pc.py`.
4. Document the observed format in a new file here. Never commit a real export.
