# Setting up another PC

About ten minutes plus the model downloads. chatsim is plain Python source with plain `.bat`/`.sh` launchers: no installer, no EXE.
`chatsim.bat setup` checks the PC and installs what is missing, but it asks before every change, and it never uses administrator rights.

## 1. Python and the code

Python 3.10 or newer. Check in a terminal:

```
py -3 --version
```

If it is missing, install it from python.org or the Microsoft Store. On a company PC, check first that you may install it.

Clone the code into a local folder, not into a synced cloud folder (sync tools and git get in each other's way):

```
git clone https://github.com/sc2liao/chat-reply-simulator.git
cd chat-reply-simulator
```

Only if you will commit from this PC, once per clone (setup checks both):

```
git config user.name sc2liao
git config user.email 30033342+sc2liao@users.noreply.github.com
```

The noreply address keeps your real e-mail out of the public history (AGENTS.md, D17).

## 2. Check the PC first

```
chatsim.bat setup --check
```

(In PowerShell type `.\chatsim.bat`. On Linux use `python3 run_chatsim.py` in place of `chatsim.bat` everywhere in this file.)

This changes nothing. It shows the RAM, the NVIDIA GPU and its memory (if any), the tier and chat model that fit, the free disk space for the models,
and a list of what is still missing. Without an NVIDIA GPU, replies run on the CPU (a few seconds each) and training is not practical on that PC.

If you want another chat model than the tier's choice (for example the same model on every PC, so trained add-ons fit everywhere), decide it now: `chatsim.bat setup --model qwen3:8b`.

## 3. Set it up

```
chatsim.bat setup
```

It goes through these steps and asks before each change (`chatsim.bat setup --yes` answers yes to all):

1. a private Python environment `.venv` in the code folder, with the packages in `requirements.txt` (today `cryptography`, for packs). The system Python is not changed;
2. Ollama: installed with winget (the official package, for this user only) if it is missing, and started if it is not running;
3. the chat model and the embedding model (`ollama pull`, several GB: the question shows the size);
4. the privacy check that git runs before each commit;
5. the tests (they use invented data and a fake Ollama server).

At the end it prints a summary. `ready` means everything is in place; otherwise it lists what is still to do. Run it again at any time: it skips what is done.
On Linux: `python3 run_chatsim.py setup` (it prints Ollama's install command instead of running it, because that needs administrator rights).

The embedding model must be the same on every PC (it is set in `config/tiers.json`), otherwise indexes cannot be compared or moved.

## 4. Your saved people

On the old PC, write a person into an encrypted pack:

```
chatsim.bat pack PERSON --out E:\person.cpack
```

It asks for a passphrase twice (at least 10 characters; a few words are easiest to remember). On the new PC, after `chatsim.bat setup`:

```
chatsim.bat unpack E:\person.cpack
chatsim.bat index PERSON          # builds the example index if the pack had none for this PC's embedding model; quick when it was copied
```

Or in the window (double-click `chatsim.bat`): File > Export person to a pack on the old PC, File > Import a person pack on the new one,
then Build index. After that, chat in the window.

Carry the pack on a USB drive or a personal storage you trust, never in a company-managed cloud folder (OneDrive or SharePoint at work): `pack` refuses
those and git folders. Without the passphrase nobody can read the pack, and a lost passphrase cannot be recovered. Unpacking a person who is already
saved adds only the messages that PC did not have. Settings are not packed: each PC keeps its own.

Instead of a pack, you can also import the chat export again on the new PC (`chatsim.bat import ...`, same `--me` name and person id as on the other PCs).

## 5. Settings for this PC (optional)

```
chatsim.bat settings                        # show everything and where each value comes from
chatsim.bat settings chat_model qwen3:4b    # a smaller model if replies are too slow
chatsim.bat settings examples 3             # fewer examples: a shorter prompt, faster on a CPU
chatsim.bat settings cpu_threads 4          # leave CPU for other programs while a reply is written
chatsim.bat settings keep_alive 0           # free the model's memory right after each reply
chatsim.bat settings chat_model --unset     # back to the default
```

The settings file is `settings.json` in this PC's vault (`chatsim.bat where`). It is never in git and never in a pack. README.md lists every setting.
The window has the same settings (Settings…), and its Model box and Models… dialog change the chat model while it runs.

## 6. Removing chatsim from a PC

```
chatsim.bat uninstall --check     # only list what would be removed
chatsim.bat uninstall             # chatsim's models and .venv, asking before each step
```

`--ollama` also uninstalls Ollama, `--data` also deletes the saved people and settings (after you type DELETE). Models that chatsim does not use,
and the code folder, stay. On Linux: `python3 run_chatsim.py uninstall`.

## When something goes wrong

| Message | What to do |
|---|---|
| `Python 3.10 or newer is needed` (chatsim.bat) | Install Python from python.org or the Microsoft Store, then run `chatsim.bat setup` again. |
| `Packs need the 'cryptography' package` | Run `chatsim.bat setup` once: it installs it into `.venv`, which `chatsim.bat` then uses. |
| `Ollama does not answer at http://127.0.0.1:11434` | Run `chatsim.bat setup` (it offers to start Ollama), or start the Ollama app yourself. |
| `The model '...' is not on this PC` / `MISSING` in `doctor` | Run `chatsim.bat setup`, or the `ollama pull ...` command shown with the message. |
| Replies are slow | Normal on a PC without an NVIDIA GPU: the first reply loads the model. Try a smaller `chat_model` or fewer `examples`. |
| `Ollama did not answer within 300 s` | The model is too big for this PC, or still loading: try a smaller `chat_model`, or raise `timeout_s`. |
| `ollama_url '...' is not this PC` | `ollama_url` must be this PC. Another machine only with `settings allow_remote_ollama true`: the chats then leave this PC. |
| `Wrong passphrase, or the pack file was changed or damaged` | Type the passphrase again (it is case-sensitive). If it still fails, make a new pack on the old PC. |
| The window does not open (double-click on `chatsim.bat`) | Run `chatsim.bat gui` in a terminal to see the message. On Linux, install Tkinter (`sudo apt install python3-tk`). |
| The web page says `Open the address that chatsim ui printed` | Use the full address from the terminal (with `#token=...`), or start `chatsim.bat ui` again. |
| A program is blocked or disappears | Endpoint protection may have stopped it. Do not try variants: note the command, the path, the message and the time, and ask IT. |
