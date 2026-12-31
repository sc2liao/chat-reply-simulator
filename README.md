# chatsim - chat-reply simulator

Reads a chat export, saves the other person, and simulates how they would reply, with a local AI model (Ollama) on your own PC.
**Status:** importing, saving people, chat statistics, simulated chat, example search, evaluation and per-PC settings work.
Fine-tuning, moving people to another PC (encrypted packs) and a UI come next (see `docs/ROADMAP.md`).
Developers and other agents: start with `AGENTS.md`. Setting up another PC: `docs/NEW_PC.md`.

## Quick start (Windows)

You need Python 3.10 or newer. chatsim itself installs and downloads nothing.

1. In LINE for PC, open the chat, use the chat menu (top right) and choose **Save chat**. If the history is long, scroll up first so the old messages are loaded, because only loaded messages are saved.
2. Keep the exported `.txt` file **outside this folder** (it is private).
3. In a terminal in this folder:

```
py -3 run_chatsim.py sniff "C:\path\to\export.txt"
py -3 run_chatsim.py import "C:\path\to\export.txt" --me "YOUR NAME AS SHOWN IN THE EXPORT"
py -3 run_chatsim.py persons
py -3 run_chatsim.py stats PERSON
```

`sniff` shows which names the file contains, so you know what to pass to `--me`. `import` saves the other person under an id made from their name.
Importing a newer or overlapping export of the same chat later adds only the new messages.
If a name contains a space, `sniff` warns and `import` stops: add `--names "Name One,Name Two"` with both full names.
`import` says whether it creates a new person or adds to a saved one. If the file looks like a different chat with someone of the same name
(it shares the saved period but almost none of the saved messages), it stops: use `--person NEW_ID` for another person, or `--merge` if it is the same chat.

## Simulate a person

You need Ollama (https://ollama.com) running on this PC. Then:

```
py -3 run_chatsim.py doctor
py -3 run_chatsim.py chat PERSON
```

`doctor` shows the hardware, the chat model chosen for it (`config/tiers.json`), whether Ollama answers, and which models are missing.
For a missing model it prints the `ollama pull ...` command: run it yourself if you agree to the download (chatsim never downloads anything).

In `chat` you type as yourself and the program answers the way PERSON would, using their real past replies to similar messages as examples.
`/mode` switches to "suggest my reply" (you type what they wrote), `/regen` gives another reply, `/clear` starts over, `/timing` shows the speed, `/quit` leaves.
Nothing is sent to anyone and the conversation is not saved. Without an NVIDIA GPU the model runs on the CPU: the first reply waits for the model to load,
later replies take a few seconds.

Better example search (optional): after downloading the embedding model that `doctor` names, run `py -3 run_chatsim.py index PERSON` once,
and again after importing new messages. `chat` then uses it automatically.

## Settings for this PC

```
py -3 run_chatsim.py settings                       # show all settings
py -3 run_chatsim.py settings chat_model qwen3:4b   # use another chat model on this PC
py -3 run_chatsim.py settings chat_model --unset    # back to the hardware default
```

Settings are stored in the vault (`settings.json`), never in git. The Ollama address must be this PC unless you set `allow_remote_ollama true`.

## How good is the simulation?

```
py -3 run_chatsim.py eval-generate PERSON                  # generated replies for up to 50 conversations from the newest 10% of the chat
py -3 run_chatsim.py eval-style PERSON --candidates FILE   # FILE is printed by eval-generate: style compared with the real replies
py -3 run_chatsim.py blind-test PERSON                     # you guess which reply is real; about 50% right means you cannot tell them apart
```

The examples for these runs come only from older messages, so the program never sees the real answer it is tested on.

## Where is my data?

In the vault: `%LOCALAPPDATA%\chatsim` on Windows (`py -3 run_chatsim.py where` prints it). Links, e-mail addresses, ID numbers and long digit strings are masked before saving (best effort).
The vault is never part of the git repository. Delete a person with `py -3 run_chatsim.py remove PERSON --yes`.

## Tests

```
py -3 -m unittest discover -s tests -v
```

All test data is invented. The tests use a fake Ollama server, so they need neither Ollama nor a network.
