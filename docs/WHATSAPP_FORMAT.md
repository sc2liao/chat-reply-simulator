# WhatsApp export format (expected)

This is what `importers/whatsapp_txt.py` implements (P8-3, parser `whatsapp_txt-v1`). It follows the layouts that WhatsApp writes on Android
and on the iPhone with **English** phone settings. No export from the owner has been checked yet: the first real one should be checked with
`chatsim sniff` and `chatsim import --dry-run` (both print counts and names only). A phone set to another language (for example Chinese)
writes dates, times and notices differently: send a short sample with names and text changed, as for LINE (P8-2). The examples are invented.

## How the file is made

On the phone, open the chat. Android: the menu (three dots) > **More** > **Export chat** > **Without media**. iPhone: tap the name at the top >
**Export Chat** > **Without Media**. The phone then asks where to send the file. E-mail, chat apps and cloud drives put the chat on another
company's server (AGENTS.md, rule 2): choose a way that keeps it on the phone (iPhone: **Save to Files** > On My iPhone; Android: a file manager
or "save to device", depending on the phone), then copy it to the PC with a cable or a USB drive.

The iPhone, and some Android phones, make a zip file (`WhatsApp Chat - 小華.zip`). Unzip it first (Windows: right-click > Extract All) and
import the text file inside (`_chat.txt`). chatsim says so when it is given a zip file. **Include media** works too: chatsim reads only the
text file and takes the attached file names as photos, videos or files.

## Layout

Every message starts with a header line: the date, the time, and the writer's name followed by `: `.

```
Android, 24-hour time      13/01/2026, 21:00 - 小明: 早安
Android, 12-hour time      1/13/26, 9:00 PM - 小明: 晚安          <- often a narrow no-break space (U+202F) before PM
iPhone                     [13/1/26, 21:00:10] 小明: 早安
iPhone, 12-hour time       [1/13/26, 9:00:10 PM] 小明: 晚安
```

* A line without a header continues the message above (a message of several lines keeps its line breaks).
* Seconds are dropped: times are kept to the minute, like every other export (`seq` numbers repeats in one minute).
* Hours with AM/PM become 24-hour times (12:05 AM is 00:05, 12:30 PM is 12:30). `a.m.` and `p.m.` are read too.
* The iPhone puts an invisible left-to-right mark (U+200E) before lines that WhatsApp wrote itself (media, calls, notices). chatsim removes
  the marks and reads narrow spaces as spaces.
* There is no header with the chat's name. On the iPhone the encryption notice is written under the chat's name (the other person, or the
  group): chatsim uses it like the LINE phone header (`sniff` suggests `--me`; a group gets its id from it).

## Day first or month first

The phone's settings decide whether `5/1/26` means 5 January or May 1, and the file does not say which. chatsim decides from the whole file:

1. A year written first (`2026-01-05`) is year, month, day.
2. A first number above 12 anywhere (`13/1/26`) means day first; a second number above 12 (`1/13/26`) means month first.
3. Otherwise the order in which the dates go forward through the file (the messages are in time order).
4. When both orders fit (a short chat in which every day is 12 or less), `sniff` says so and `import` stops until the owner adds
   `--date-order dmy` (the phone writes 31/1/26 for 31 January) or `--date-order mdy` (1/31/26). The window asks with two buttons.
   This is the same idea as `--names` for names cut at a space (D16): a wrong guess would store every message on a wrong date.

The order is recorded with the import (`person.json`, `imports[].date_order`). With `--date-order` given, a date that cannot be read that way
stops the import; dates that go back in time give a warning.

## Kinds

| In the file | Stored as |
|---|---|
| typed text | `text` (the suffix `<This message was edited>` is removed) |
| `<Media omitted>` (Android, without media) | `file` (WhatsApp does not say which kind of media) |
| `image omitted`; `video omitted`, `GIF omitted`; `sticker omitted` (iPhone) | `photo`; `video`; `sticker` |
| `audio omitted`, `Contact card omitted`, `notes.pdf • 2 pages document omitted` (iPhone) | `file` |
| `IMG-20260114-WA0001.jpg (file attached)` (Android), `<attached: 00000005-PHOTO-2026-01-14-08-31-00.jpg>` (iPhone) | by the file name: photo, video, sticker (`STK-`, `STICKER`) or file; a caption on the next lines becomes a second message (kind `text`) |
| `Missed voice call`, `Video call, 12 min`, ... | `call` |
| `location: https://maps...`, `Live location shared` | `file` |
| `null` (Android, for some view-once media) | `empty` (dropped by `import`) |

Typed text that only resembles these stays text: a placeholder must be the whole message.

## Skipped and counted

Like LINE's notices (D18), these are skipped and counted by type in `sniff` and `import` ("system lines skipped"):

* lines without `Name: ` after the header (Android): the encryption notice (`encryption`), security code changes (`security`), and group
  notices such as created, added, left, a new subject (`notice`). A "name" with quotes in it is a notice too
  (`阿美 changed the subject from "週末小組" to "週末小組: 爬山"`);
* iPhone lines with the invisible mark that are not media or calls, such as group notices under the group's name (`notice`);
* `This message was deleted`, `You deleted this message` (`deleted`); `Waiting for this message` (`waiting`).

## One person, one kind of export (D36)

A person saved from a LINE or Telegram export does not take a WhatsApp export, and the other way round: import it as a new person
(`--person NEW_ID`).

## Parser versions

* `whatsapp_txt-v1` (2027-01-01): first version.

## Not covered yet

* Other phone languages (Chinese, German, ...): dates such as `2026/1/5 下午9:05`, other placeholders and notices. A sample is needed.
* A message whose text contains a line that looks exactly like a header (`1/5/26, 9:05 PM - X: ...`) is read as a new message.
* Polls (`POLL:` with options) are kept as text.
