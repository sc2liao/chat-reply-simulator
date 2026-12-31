# chatsim - chat-reply simulator

Reads a chat export, saves the other person, and simulates how they would reply, with a local AI model (Ollama) on your own PC.
**Status:** setup script, importing, saving people, chat statistics, simulated chat (terminal and web page), example search, evaluation,
per-PC settings and encrypted packs to move people to another PC work. Fine-tuning comes next (see `docs/ROADMAP.md`).
Developers and other agents: start with `AGENTS.md`. Setting up another PC: `docs/NEW_PC.md`.

## Quick start (Windows)

1. Install Python 3.10 or newer (python.org) and get this code (`git clone https://github.com/sc2liao/chat-reply-simulator`).
2. Double-click `setup.bat` (or run it in a terminal). It checks this PC (RAM, GPU, disk), picks the chat model that fits, and
   offers to install what is missing: a private Python environment (`.venv`), Ollama and the models. It asks before every change;
   `setup.bat --check` only reports. Run it again at any time: it only does what is still missing.
3. In LINE for PC, open the chat, use the chat menu (top right) and choose **Save chat**. If the history is long, scroll up first so the old
   messages are loaded, because only loaded messages are saved. Keep the `.txt` file **outside this folder** (it is private).
4. In a terminal in this folder:

```
chatsim.bat sniff "C:\path\to\export.txt"
chatsim.bat import "C:\path\to\export.txt" --me "YOUR NAME AS SHOWN IN THE EXPORT"
chatsim.bat index PERSON
chatsim.bat ui
```

`sniff` shows which names the file contains, so you know what to pass to `--me`. `import` saves the other person under an id made from their name
(`chatsim.bat persons` lists them). `index` makes the example search understand meaning, not only shared words; run it again after each import.
`ui` opens the chat page in your browser.

On Linux use `./setup.sh` and `python3 run_chatsim.py ...` instead of `chatsim.bat ...`.

Importing a newer or overlapping export of the same chat later adds only the new messages.
If a name contains a space, `sniff` warns and `import` stops: add `--names "Name One,Name Two"` with both full names.
`import` says whether it creates a new person or adds to a saved one. If the file looks like a different chat with someone of the same name
(it shares the saved period but almost none of the saved messages), it stops: use `--person NEW_ID` for another person, or `--merge` if it is the same chat.

## Simulate a person

**Web page:** `chatsim.bat ui` opens a page on this PC only (address `http://127.0.0.1:...`). Choose a person and type as yourself: the page answers
the way that person would, bubble by bubble, using their real past replies to similar messages as examples. "Suggest my reply" flips it: you type what
they wrote and get a reply in your own style. "Another reply" tries again, "New conversation" starts over. Enter sends, Shift+Enter starts a new bubble.
Keep the terminal window open while you use the page; Ctrl+C there stops it.

**Terminal:** `chatsim.bat chat PERSON`. `/mode` switches to "suggest my reply", `/regen` gives another reply, `/clear` starts over,
`/timing` shows the speed, `/quit` leaves.

Nothing is sent to anyone and conversations are not saved. Without an NVIDIA GPU the model runs on the CPU: the first reply waits for the model
to load (about half a minute), later replies take a few seconds. `chatsim.bat doctor` shows the hardware, the chosen models and whether Ollama answers.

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
| `embedding_model` | `qwen3-embedding:0.6b` | the model behind the example search; keep it the same on every PC (`bge-m3` is the alternative; run `index PERSON --rebuild` after a change) |
| `ollama_url`, `timeout_s` | this PC, 300 s | where Ollama runs and how long to wait. Another machine is refused unless you set `allow_remote_ollama true` (the chats would leave this PC) |

Settings are stored in the vault (`settings.json`), never in git and never in packs. `setup.bat --model TAG` fixes the chat model in one step.

## Move a person to another PC

```
chatsim.bat pack PERSON --out E:\person.cpack      # on the old PC: asks for a passphrase twice (at least 10 characters)
chatsim.bat unpack E:\person.cpack                 # on the new PC, after setup.bat: asks for the passphrase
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

## Tests

```
.venv\Scripts\python -m unittest discover -s tests -v
```

All test data is invented. The tests use a fake Ollama server, so they need neither Ollama nor a network. With the system Python (`py -3 -m unittest ...`)
the pack tests are skipped, because `cryptography` is only in `.venv`.
