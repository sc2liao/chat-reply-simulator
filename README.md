# chatsim - chat-reply simulator

Reads a chat export, saves the other person, and simulates how they would reply, with a local AI model (Ollama) on your own PC.
**Status:** setup and uninstall scripts, importing (LINE PC and phone exports, Telegram and WhatsApp exports, chats of two and group chats),
saving people, chat statistics,
simulated chat (desktop window, web page and terminal), asking questions about a chat, changing the model while it runs, example search,
evaluation, per-PC settings and
encrypted packs to move people to another PC work.
Fine-tuning comes next (see `docs/ROADMAP.md`; the plan is in `docs/TRAINING.md`).
Developers and other agents: start with `AGENTS.md`. Setting up another PC: `docs/NEW_PC.md`. Questions: `docs/FAQ.md`.
How the data moves from an export to a reply, with every file's format: `docs/DATA_FLOW.md`.

## Quick start (Windows)

1. Install Python 3.10 or newer (python.org) and get this code (`git clone https://github.com/sc2liao/chat-reply-simulator`).
2. Open a terminal in this folder and run `chatsim.bat setup` (in PowerShell: `.\chatsim.bat setup`). It checks this PC (RAM, GPU, disk),
   picks the chat model that fits, and offers to install what is missing: a private Python environment (`.venv`), Ollama and the models.
   It asks before every change; `chatsim.bat setup --check` only reports. Run it again at any time: it only does what is still missing.
   `chatsim.bat` is the only script to start: every command goes through it (decision D44).
3. Export the chat, from the phone or the PC. **Phone** (LINE in Traditional Chinese; usually the whole history): open the chat,
   its menu (top right), **設定**, **傳送聊天記錄**, save the file and copy it to the PC with a cable or USB drive. **PC** (LINE in English): open the
   chat, the chat menu (top right), **Save chat**; scroll up first, because only loaded messages are saved. Keep the `.txt` file **outside this
   folder** (it is private; the same for every export below). Details: `docs/LINE_PHONE_FORMAT.md`, `docs/LINE_PC_FORMAT.md`.
   **Telegram** (Telegram Desktop on the PC): open the chat, its menu (three dots), **Export chat history**, untick the media, format
   **Machine-readable JSON**; import the `result.json` it writes. **WhatsApp** (phone): open the chat, menu > More > **Export chat** (iPhone:
   tap the name > Export Chat), **Without media**; keep the file on the phone (for example Save to Files), copy it with a cable, and unzip it if
   it is a zip. Details: `docs/TELEGRAM_FORMAT.md`, `docs/WHATSAPP_FORMAT.md`.
4. Double-click `chatsim.bat`. The chatsim window opens. Click **Import chat…**, choose the export file, choose which name is you, and click
   **Import**. (Or drop the export file onto `chatsim.bat`, or onto a shortcut to it: the window opens with the file in the import.) The window then builds the example index (it offers to download the example search model first if it is missing). Choose the person
   on the left and type. For a desktop icon, make a shortcut to `chatsim.bat` (in the shortcut's properties, "Run: Minimized" hides the short
   black flash at start).

The same in a terminal in this folder:

```
chatsim.bat sniff "C:\path\to\export.txt"
chatsim.bat import "C:\path\to\export.txt" --me "YOUR NAME AS SHOWN IN THE EXPORT"
chatsim.bat index PERSON
chatsim.bat gui
```

`sniff` shows which names the file contains, so you know what to pass to `--me` (for a LINE phone, Telegram or iPhone WhatsApp export it also
says which name is probably you). `import` saves the other person under an id made from their name
(`chatsim.bat persons` lists them). `index` makes the example search understand meaning, not only shared words; run it again after each import.
`gui` opens the window (`ui` opens a chat page in your browser instead).

On Linux use `python3 run_chatsim.py ...` instead of `chatsim.bat ...` (`python3 run_chatsim.py setup` first) (the window needs `sudo apt install python3-tk` on Debian/Ubuntu).

Importing a newer or overlapping export of the same chat later adds only the new messages. A person comes from one kind of export: a phone export
cannot be added to a person saved from a PC export (or the other way round), and the same holds for Telegram and WhatsApp; `import` explains
what to do (decision D36).
If a name contains a space, `sniff` warns and `import` stops: add `--names "Name One,Name Two"` with both full names.
A WhatsApp file does not say whether `5/1/26` is 5 January or May 1. chatsim works it out from the file; when a short file fits both, it asks:
add `--date-order dmy` (your phone writes 31/1/26) or `--date-order mdy` (1/31/26); the window shows two buttons.

**Group chats.** A file in which more than two people wrote is a group chat. In the window, "A group chat" is ticked by itself; give the group an id
(for example `family`) unless the phone export's header already names it. In a terminal: `chatsim.bat import FILE --me "YOUR NAME" --group --person family`.
You then simulate one member at a time: choose the member in the box next to the title (the window), in the list under the group (web page), or with
`--as NAME` or `--as NUMBER` (`chatsim.bat chat family --as 2`; `chatsim.bat members family` lists the numbers). The examples show the model who said
what in the group. Statistics and files number the members (member1, member2, ...) instead of naming them.
`import` says whether it creates a new person or adds to a saved one. If the file looks like a different chat with someone of the same name
(it shares the saved period but almost none of the saved messages), it stops: use `--person NEW_ID` for another person, or `--merge` if it is the same chat.

## Simulate a person

**Window:** double-click `chatsim.bat` (or `chatsim.bat gui`). Choose a person on the left and type as yourself: the window answers the way that
person would, bubble by bubble, using their real past replies to similar messages as examples. "Suggest my reply" flips it: you type or paste what they
wrote and get a reply in your own style. "Another reply" tries again, "New conversation" starts over, "Copy reply" (or a right-click on a bubble) copies
it; you send it yourself. Enter sends, Shift+Enter starts a new bubble. The menus also import chats, build the example index, change settings, and
export or import packs. Help > How to use explains each step.

**Web page:** `chatsim.bat ui` opens a page on this PC only (address `http://127.0.0.1:...`). Choose a person and type as yourself: the page answers
the way that person would, bubble by bubble, using their real past replies to similar messages as examples. "Suggest my reply" flips it: you type what
they wrote and get a reply in your own style. "Another reply" tries again, "New conversation" starts over. Enter sends, Shift+Enter starts a new bubble.
"Import a chat…" and "Settings…" are at the bottom left; ⋯ next to a person asks about the chat, shows its statistics, keeps your note about the
person, builds the example index or removes the person. Model downloads and packs are in the window and the terminal.
Keep the terminal window open while you use the page; Ctrl+C there stops it.

**Terminal:** `chatsim.bat chat PERSON`. `/mode` switches to "suggest my reply", `/regen` gives another reply, `/clear` starts over,
`/timing` shows the speed, `/quit` leaves.

Nothing is sent to anyone and conversations are not saved. Without an NVIDIA GPU the model runs on the CPU: it takes about 15 s to load, so chatsim
starts loading it as soon as a conversation opens, while you type (setting `preload`). Later replies take a few seconds. "Another reply" (`/regen`)
answers with a little more variety than the first try. `chatsim.bat doctor` shows the hardware, the chosen models and whether Ollama answers.

**A note about the person** helps the replies fit: who they are to you, their age, how they usually talk. Window: Person > Note about this person…;
terminal: `chatsim.bat note PERSON "大學同學，講話很直接"` (show it with `chatsim.bat note PERSON`, remove it with `--clear`). The prompt also
tells the model the date and time, so a reply fits the time of day (setting `time_in_prompt`).

## Ask about a chat

Ask a question about a saved chat, for example "我們什麼時候去台南？" (when did we go to Tainan?). In the window: choose the person,
then Person > **Ask about this chat…**. In a terminal: `chatsim.bat ask PERSON "我們什麼時候去台南？"` (add `--show` to print the parts of
the chat, or leave the question out to ask several in a row). chatsim finds the parts of the chat that match the question (by meaning
when the example index is built, otherwise by shared words), the chat model answers only from them and names their date, and you see
the parts under the answer, so you can check it. When the chat does not say, the answer says so. Nothing is saved.
Person > **Statistics…** shows the numbers about a chat: messages per month, the busiest hours of the day, reply delays.

## Faster or better replies: change the model

Bigger models write better replies but are slower; smaller ones are faster. You can change the model while chatsim runs:

* **Window:** choose a model in the **Model** box at the top right. It is used from the next reply on, until the window closes; the conversation stays,
  so "Another reply" shows how the other model answers the same message. **Models…** lists the installed models and the suggested ones, with their
  size, whether this PC runs them well, the speed measured on this PC and a note. There you can **Use now**, **Make default** (keep it on this PC),
  **Download…** (it asks first and shows the size), **Remove from PC…** and **Free memory**.
* **Terminal chat:** `/model` shows the model, `/models` lists the installed ones, `/model qwen3:4b` switches, `/examples 3` changes the number of examples.

The first reply after a switch loads the new model (on a PC without an NVIDIA GPU about half a minute); later replies take a few seconds.
When the window closes, it frees the memory of the models it used.

## What you can adjust

`chatsim.bat settings` shows everything; `chatsim.bat settings KEY VALUE` changes one value for this PC, `chatsim.bat settings KEY --unset` goes back to the default.

| Setting | Default | What it does |
|---|---|---|
| `chat_model` | from the hardware tier | the model that writes replies, e.g. `qwen3:4b` (smaller, faster) or `qwen3:14b` (needs a strong GPU); fixed models also keep future trained add-ons valid |
| `tier` | from the hardware | pretend this PC is another tier (`xs`, `s`, `m`, `l`, `xl` in `config/tiers.json`) |
| `examples` | from the tier (6 on tier m) | how many real past replies are shown to the model; more = closer style, slower on a CPU |
| `examples_refresh` | `auto` | `turn`: new examples for every message (best match, slow without a GPU); `start`: keep them for the conversation (fast) |
| `temperature` | 0.8 | randomness: lower = safer and more repetitive, higher = more varied (0.0-1.5) |
| `max_reply_tokens` | 120 | the longest reply allowed |
| `live_turns` | 8 | how much of the current conversation the model sees |
| `cpu_threads` | 0 (Ollama decides) | fewer threads keep the PC responsive while a reply is written; replies get slower |
| `keep_alive` | `10m` | how long the model stays in memory after use; `0` frees the memory at once, `1h` avoids reloading |
| `preload` | `true` | load the chat model in the background as soon as a conversation opens, so the first reply comes sooner; `false` waits for the first message |
| `resume_index` | `ask` | an example index whose build was paused or stopped (window closed, PC turned off): `ask` offers to go on when the window or page opens, `auto` goes on by itself, `off` only by hand |
| `time_in_prompt` | `true` | tell the model the date and time, so replies fit the time of day; the fine-tuning datasets get the same line |
| `embedding_model` | `qwen3-embedding:0.6b` | the model behind the example search; keep it the same on every PC (`bge-m3` is the alternative; run `index PERSON --rebuild` after a change) |
| `ollama_url`, `timeout_s` | this PC, 300 s | where Ollama runs and how long to wait. Another machine is refused unless you set `allow_remote_ollama true` (the chats would leave this PC) |

Settings are stored in the vault (`settings.json`), never in git and never in packs. `chatsim.bat setup --model TAG` fixes the chat model in one step.

## Move a person to another PC

```
chatsim.bat pack PERSON --out E:\person.cpack      # on the old PC: asks for a passphrase twice (at least 10 characters)
chatsim.bat unpack E:\person.cpack                 # on the new PC, after chatsim.bat setup: asks for the passphrase
```

The pack is encrypted (AES-256-GCM, key from your passphrase); without the passphrase it cannot be read, and a lost passphrase cannot be recovered.
Use a USB drive or a personal storage you trust: `pack` refuses git folders and company cloud folders (OneDrive for work or school, SharePoint).
Unpacking a person who is already saved adds only the messages that PC did not have. The example index travels too when both PCs use the same embedding model.

## How good is the simulation?

```
chatsim.bat eval-generate PERSON                  # generated replies for up to 50 conversations from the newest 10% of the chat
chatsim.bat eval-style PERSON --candidates FILE   # FILE is printed by eval-generate: style compared with the real replies
chatsim.bat blind-test PERSON                     # you guess which reply is real; about 50% right means you cannot tell them apart
```

The examples for these runs come only from older messages, so the program never sees the real answer it is tested on.

## Where is my data?

In the vault: `%LOCALAPPDATA%\chatsim` on Windows (`chatsim.bat where` prints it). Links, e-mail addresses, ID numbers and long digit strings are masked before saving (best effort).
The vault is never part of the git repository. Delete a person with `chatsim.bat remove PERSON --yes`.

## Remove chatsim from a PC

Run `chatsim.bat uninstall` in a terminal. It removes what `chatsim.bat setup` installed and asks before each step:

```
chatsim.bat uninstall --check     # only list what would be removed
chatsim.bat uninstall             # the models chatsim uses, then the private Python environment .venv
chatsim.bat uninstall --ollama    # also uninstall Ollama itself (other programs may use it)
chatsim.bat uninstall --data      # also delete the saved people and this PC's settings (you type DELETE to confirm)
```

Models that chatsim does not use are kept. Your saved people stay unless you add `--data`; export packs first if you want to keep a copy.
The code folder stays too: delete it yourself at the end. On Linux: `python3 run_chatsim.py uninstall`.

## Tests

```
.venv\Scripts\python -m unittest discover -s tests -v
```

All test data is invented. The tests use a fake Ollama server, so they need neither Ollama nor a network. With the system Python (`py -3 -m unittest ...`)
the pack tests are skipped, because `cryptography` is only in `.venv`. The window tests open a hidden window; they are skipped where that is not possible.
