# chatsim - chat-reply simulator

Reads a chat export, saves the other person, and (in later phases) simulates how they would reply with a local AI model.
**Status: Phase 1.** Importing, cleaning, saving people and chat statistics work today. The simulation itself comes in the next phases
(see `docs/ROADMAP.md`). Developers and other agents: start with `AGENTS.md`.

## Quick start (Windows)

You need Python 3.10 or newer. Nothing else is installed or downloaded.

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

## Where is my data?

In the vault: `%LOCALAPPDATA%\chatsim` on Windows (`py -3 run_chatsim.py where` prints it). Links, e-mail addresses, ID numbers and long digit strings are masked before saving (best effort).
The vault is never part of the git repository. Delete a person with `py -3 run_chatsim.py remove PERSON --yes`.

## Tests

```
py -3 -m unittest discover -s tests -v
```

All test data is invented.
