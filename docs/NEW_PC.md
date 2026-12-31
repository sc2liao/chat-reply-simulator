# Setting up another PC

About ten minutes plus the model downloads. chatsim is plain Python source: no installer, no EXE, nothing from pip.
Every step that installs or downloads something is done by you, never by chatsim.

## 1. Python

Python 3.10 or newer. Check in a terminal:

```
py -3 --version
```

If it is missing, install it from python.org or the Microsoft Store. On a company PC, check first that you may install it.

## 2. The code

Clone into a local folder, not into a synced cloud folder (sync tools and git get in each other's way):

```
git clone https://github.com/sc2liao/chat-reply-simulator.git
cd chat-reply-simulator
py -3 -m unittest discover -s tests
```

The tests must end with `OK`. They use invented data and a fake Ollama server, so they need no network.

Only if you will commit from this PC, once per clone:

```
git config core.hooksPath .githooks
git config user.name sc2liao
git config user.email 30033342+sc2liao@users.noreply.github.com
```

The first line turns on the privacy check before each commit. The noreply address keeps your real e-mail out of the public history (AGENTS.md, D17).

## 3. Ollama and the models

Install Ollama from https://ollama.com (on a company PC, check first that you may). Then:

```
py -3 run_chatsim.py doctor
```

`doctor` shows the RAM, the NVIDIA GPU (if any), the chosen tier and chat model, whether Ollama answers, and the `ollama pull ...` command
for each missing model. Run those commands yourself; they are large downloads. Run `doctor` again: it ends without problems when everything is in place.

The embedding model must be the same on every PC (it is set in `config/tiers.json`), otherwise indexes cannot be compared or moved.

## 4. Settings for this PC (optional)

```
py -3 run_chatsim.py settings                        # show everything and where each value comes from
py -3 run_chatsim.py settings chat_model qwen3:4b    # a smaller model if replies are too slow
py -3 run_chatsim.py settings examples 3             # fewer examples: a shorter prompt, faster on a CPU
py -3 run_chatsim.py settings tier s                 # force a tier from config/tiers.json
py -3 run_chatsim.py settings chat_model --unset     # back to the default
```

The settings file is `settings.json` in this PC's vault (`py -3 run_chatsim.py where`). It is never in git and never in a pack.

## 5. Your saved people

Encrypted packs (`chatsim pack` / `unpack`, P6-1) are not available yet. Until then, import the chat export again on this PC:

```
py -3 run_chatsim.py import "D:\path\to\export.txt" --me "YOUR NAME AS SHOWN IN THE EXPORT"
py -3 run_chatsim.py index PERSON                    # only if the embedding model is installed
py -3 run_chatsim.py chat PERSON
```

Carry the export file on a USB drive or a personal storage you trust, never in a company-managed cloud folder (OneDrive or SharePoint at work),
and keep it outside the code folder. Use the same `--me` name and person id on every PC, so a later pack merges into the same person.

## When something goes wrong

| Message | What to do |
|---|---|
| `Ollama does not answer at http://127.0.0.1:11434` | Start Ollama (the tray app, or `ollama serve` in a terminal). |
| `The model '...' is not on this PC` / `MISSING` in `doctor` | Run the `ollama pull ...` command shown with the message. |
| Replies are slow | Normal on a PC without an NVIDIA GPU: the first reply loads the model. Try a smaller `chat_model` or fewer `examples`. |
| `Ollama did not answer within 300 s` | The model is too big for this PC, or still loading: try a smaller `chat_model`, or raise `timeout_s`. |
| `ollama_url '...' is not this PC` | `ollama_url` must be this PC. Another machine only with `settings allow_remote_ollama true`: the chats then leave this PC. |
| A program is blocked or disappears | Endpoint protection may have stopped it. Do not try variants: note the command, the path, the message and the time, and ask IT. |
