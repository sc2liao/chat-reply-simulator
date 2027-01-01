# Questions and answers

Part 1 is for the owner (using chatsim). Part 2 is for developers and agents (changing chatsim). How the data moves, with every file
format: `docs/DATA_FLOW.md`. Rules and decisions: `AGENTS.md`.

## Part 1: using chatsim

**How do I start on a new PC?**
Get the code (`git clone https://github.com/sc2liao/chat-reply-simulator`), run `chatsim.bat setup` in a terminal in that folder (in PowerShell: `.\chatsim.bat setup`), then double-click `chatsim.bat`.
Setup checks the PC and asks before it installs anything (a private Python environment `.venv`, Ollama, the models).
More: `README.md` and `docs/NEW_PC.md`.

**Phone export or PC export?**
The phone export usually holds the whole history; the PC export holds only what was loaded on screen (scroll up first). Use one kind per person:
a person saved from a PC export does not take a phone export (decision D36). To switch, import the phone export as a new person
(`--person NEW_ID`), compare the two with `chatsim stats`, and remove the old one.

**Which chat apps can I import?**
LINE (the PC program's "Save chat" and the phone's 傳送聊天記錄), Telegram (Telegram Desktop, "Export chat history" of one chat as
"Machine-readable JSON": import `result.json`) and WhatsApp (the phone's "Export chat", without media; unzip it if it is a zip). How to make
each file: `README.md` step 3; the details: `docs/LINE_PC_FORMAT.md`, `docs/LINE_PHONE_FORMAT.md`, `docs/TELEGRAM_FORMAT.md`,
`docs/WHATSAPP_FORMAT.md`. Telegram and WhatsApp were built from the apps' known layouts: run `chatsim sniff FILE` on your first export and
check the counts. A WhatsApp phone set to Chinese writes another layout that chatsim does not read yet: send a short sample with the names
and the text changed. Each person comes from one app (decision D36).

**WhatsApp: the import asks whether the date is day first or month first. Why?**
`5/1/26` is 5 January on some phones and May 1 on others, and the file does not say which. chatsim decides from the file (a day above 12,
or the order in which the dates go forward). Only a short chat in which every day is 12 or less fits both: then answer once. Look at how your
phone writes today's date, or at a message whose day you remember. In the window, click the matching button and Read again; in a terminal,
add `--date-order dmy` (31/1/26) or `--date-order mdy` (1/31/26).

**How do I add newer messages later?**
Export the chat again and import it into the same person. Only new messages are added; the rest is recognised as already saved.
Then run Build index (window) or `chatsim index PERSON` again.

**How do I import a group chat?**
In the window, choose the file: "A group chat" is ticked by itself when more than two people wrote. Type an id for the group (for example
`family`) unless the phone export already names it. In a terminal: `chatsim.bat import FILE --me "YOUR NAME" --group --person family`.
Then choose the member to simulate in the box next to the title, or `chatsim.bat chat family --as NAME` (or `--as 2`; `chatsim.bat members family`
lists the numbers).

**Can I ask questions about a chat?**
Yes: Person > Ask about this chat… in the window, ⋯ > Ask about the chat on the web page, or `chatsim.bat ask PERSON "我們什麼時候去台南？"`. The answer comes only from the
parts of the chat that match the question, and you see those parts with their dates, so you can check it. Build the index first for
better matches (questions worded differently from the chat); without it chatsim looks for shared words. A short, concrete question
works best (a place, a name, an event). It shows chat text, like the chat itself, and saves nothing.

**Where is my data? Is anything sent to the internet?**
In the vault: `%LOCALAPPDATA%\chatsim` (`chatsim where` prints it; the window: File > Open the data folder). Nothing is sent anywhere: chatsim talks
only to Ollama on this PC. The internet is used only to download Ollama and models, and only after you say yes. chatsim never sends a message
in LINE for you: you copy a reply and send it yourself.

**The replies do not sound like the person. What helps?**
1. Build the index (Build index / `chatsim index PERSON`): examples are then found by meaning, not only by shared words.
2. More examples per reply (Settings > Example replies per answer; slower on a CPU), or a bigger chat model (Models…).
3. Import more of the history.
4. Measure instead of guessing: `chatsim eval-generate PERSON`, then `chatsim eval-style PERSON --candidates FILE` (style numbers), and
   `chatsim blind-test PERSON` (can you tell real from generated?). Compare models and settings this way.
5. Fine-tuning (P5) is the next step, once a PC with an NVIDIA GPU is chosen (question Q3).

**The replies are slow. What helps?**
The first reply needs the model in memory, and loading it takes 10-30 s on a CPU. chatsim starts loading it in the background as soon as you open
a conversation (Settings > "Load the model when a chat opens", `preload`), so when you take a few seconds to type, the first reply comes much sooner
(on this PC 6.5 s instead of 23 s after 20 s of typing). Later replies take a few seconds. A PC with an NVIDIA GPU is much faster. On a CPU:
a smaller chat model (Models…), fewer examples, keep "When to pick examples" on automatic (examples are kept for the whole conversation, so
Ollama does not re-read them), and a longer "Keep the model in memory" (`keep_alive`). If the PC feels slow while chatsim writes, lower
"CPU threads" (Settings).

**Building the index takes very long. Can I stop it, and turn off the PC?**
Yes. Click **Pause** next to the progress bar (window and web page): it stops after the part it is working on, a few seconds. Closing the window
or the page (both ask first), Ctrl+C in the terminal, or turning off the PC also keep every finished part. The next time the window or the page
opens, chatsim sees the unfinished index ("62% built" in the list) and offers to go on (setting `resume_index`: `ask`, `auto` goes on by itself,
`off` only by hand); Build index (or `chatsim index PERSON`) always goes on where it stopped (D45). The newest replies of the person are indexed first, so even a part-built index helps.
Without an NVIDIA GPU expect about 5-9 past conversations per second: 20,000 of them take about an hour. The window waits with chatting
until the build is done or stopped; `chatsim chat PERSON` in a second terminal works meanwhile, with the part that is already indexed.

**Can I tell chatsim who the person is?**
Yes: Person > Note about this person… (or `chatsim note PERSON "TEXT"`). Write a few words: who they are to you, their age, how they
usually talk (at most 500 characters). The note goes into every prompt, from the next reply on. It is saved with the person on this PC
and travels inside packs. The prompt also says the date and time, so "good night" comes at night (Settings: "Tell the model the date and time").

**"Another reply" gives almost the same answer.**
Each "Another reply" uses a slightly higher temperature (0.2 more than the setting, at most 1.5), so it varies more than the first answer.
For more variety in every reply, raise "Variety (temperature)" in Settings (0.8 by default; the higher it is, the more surprising and sometimes odd the replies).

**What do "Simulate them" and "Suggest my reply" mean?**
"Simulate them": you type as yourself, chatsim answers as the person. "Suggest my reply": you type or paste what they wrote, chatsim suggests
an answer in your own style.

**How do I move a person to another PC?**
File > Export person to a pack… (or `chatsim pack PERSON --out E:\person.cpack`) on this PC, carry the file on a USB drive, then
File > Import a person pack… (`chatsim unpack FILE`) on the other PC. The pack is encrypted with your passphrase; without it the file cannot be opened. Do not put packs
in a company cloud folder (OneDrive, SharePoint).

**How do I delete a person, or remove chatsim?**
A person: select it and click Remove… (on the web page: ⋯ > Remove; in the terminal: `chatsim remove PERSON --yes`). Two people with the
same name show their id in brackets, so you can tell which one you remove. chatsim: `chatsim.bat uninstall` removes chatsim's models and `.venv`
and asks before each step; your saved people stay unless you add `--data`. Ollama stays unless you add `--ollama`.

**An import stops. What do the messages mean?**
* "may be cut at a space": a name has a space; give both full names: `--names "Name One,Name Two"`.
* "looks like a different chat": the file shares the saved period but almost none of the saved messages. Another chat with someone of the
  same name: `--person NEW_ID`. The same chat after all: `--merge`.
* "Found N participants": more than two people wrote. A group: `--group`. Not a group: a name was read wrongly; use `--names`.
* "saved with parser ..." or "redaction ...": the person was saved by an older chatsim that read files differently. Remove the person and
  import the export files again (keep your original exports).

## Part 2: changing chatsim (developers and agents)

**Where do I start?**
`AGENTS.md` (5 minutes: rules, status board, commands, contracts, decisions, handoff log), then `docs/DESIGN.md`, the task in
`docs/ROADMAP.md`, and `docs/DATA_FLOW.md` for the files. Claim a task in the status board first; finish by updating the status board,
the decision log and the handoff log.

**How do I run the tests? Which Python?**
`python -m unittest discover -s tests -v` from the repository root. Python 3.10 or newer, standard library only. The pack tests need
`cryptography` and are skipped with the system Python; run them with `.venv\Scripts\python -m unittest discover -s tests` after `setup`.
`tests/test_hygiene.py` (also the git pre-commit hook) checks that no private data is in the repository.

**How do I test without Ollama, and without real chats?**
`tests/stub_ollama.StubOllama` is a fake Ollama server (chat, embed, tags, pull, delete, ps); point `ollama_url` at it. Chat data comes from
`tests/samples.py` (invented). For a manual check with the real Ollama, write a sample to a temporary folder and use `--vault TEMP\vault`.
Never run `chat`, `gui`, `ui`, `blind-test` or `eval-generate` on the owner's real vault (rule 1).

**What must never be in the repository or in my output?**
Exports, vault files, packs, datasets, indexes, adapters, keys; real names, quotes, numbers and statistics from a real chat (rule 1).
The owner's work e-mail never goes into commits: commits use `sc2liao` with the GitHub noreply address (D17).

**How do I check a real export without seeing private text?**
You do not: the owner runs `chatsim sniff FILE` and `chatsim import FILE --me NAME --dry-run`, which print counts and names only, and
shares what they choose (question Q7).

**How do I add an importer (another chat app)?**
1. `src/chatsim/importers/<app>.py`: a class with `name`, `version`, `sniff(text) -> float`,
   `parse(text, names=None, date_order=None) -> ParseResult` (contract: `importers/base.py`; ignore the arguments you do not need).
   Skip and count notices nobody typed; keep `kind` values from `models.KINDS`. When something cannot be decided safely, set a flag the
   import stops on (`uncertain_names`, `uncertain_date_order`) instead of guessing. DESIGN section 19 lists the rules all importers follow.
2. Register it in `importers/__init__.py`, and add its display name to `FORMAT_NAMES` in `gui.py`.
3. Invented samples in `tests/samples.py`, tests in `tests/test_<app>.py` (sniff does not take the other formats and the others do not take
   it; parse; import; CLI output without message text). `tests/test_telegram.py` and `tests/test_whatsapp.py` are short examples.
4. A format document in `docs/` and a line in the roadmap and the status board.

**I changed how messages are read or redacted. What else?**
Bump the importer's `version` or `clean.REDACTION_VERSION` (rule 8). The stored text and timestamps are part of the message key, so the
store refuses to mix versions; the owner must remove the person and import again. Say so in the handoff log and the README.

**I changed a system prompt. What else?**
Datasets and the runtime share `prompts.py` (D22), including the context lines after the system prompt (`prompts.context_lines`: the date
and time, the owner's note; D40). Change both sides together: `simulate.build_messages` and `dataset.iter_chats` must stay the same shape. A model fine-tuned on the old prompt expects the old prompt: once P5 exists, record a
prompt version in the adapter manifest and keep old prompts available for old adapters.

**Why does a reply sometimes wait before it is sent to Ollama?**
A warm-up (`Simulator.start_warm_up`, D38) may still be loading the model: the reply waits for it, because it would wait for the load anyway.
The warm-up never raises and never blocks the caller (the window's main thread). In tests, the stub counts the warm-up request apart:
`StubOllama.chat_bodies()` lists only real replies, `warmup_bodies()` the warm-ups. A Simulator built directly has `preload=False`;
`runtime.make_simulator` takes the setting.

**How do I add a setting?**
`settings.SPEC` (default, type, help text; `settings.DEFAULTS` follows from it); for the window and the web page, `app.SETTING_LABELS`
(the label), `app.SETTING_GROUPS` (its group; otherwise it shows in the last one) and `app.SETTING_CHOICES` (when it has fixed values);
document it in DESIGN section 2 (Settings). Settings are per PC and never packed.

**How does the web page work in the code? How do I add something to it?**
`webui.py` only checks each request (Host, Origin, the token, the size) and calls `app.Core`, the same code the desktop window uses; the page is
one file, `ui/index.html`, whose script puts text on the page with `textContent` only and attaches its handlers in the script (the
Content-Security-Policy allows no inline handlers). Add a feature to `Core` first (tested in `tests/test_app.py`), then to `gui.py` and to the
page: an endpoint in `WebUI._handler` and a test in `tests/test_webui.py` against the stub Ollama. DESIGN section 15 lists the endpoints.

**How do group chats work in the code?**
`dataset.Person` has `is_group`, `members`, `choose(member)`, and speaker keys (`key_of`: `me`, `them`, `m<N>`). Prompts, the index and
examples use the keys; labels (`speaker_labels`) turn them into names for the model. Files, stats and logs use member numbers. DESIGN section 18.

**Why no packages in the core? Why Tkinter and not Qt?**
The core is standard library only (D9) so it runs on managed PCs with nothing to install and is easy to review. Optional features use pinned
packages in `.venv`; each package goes into the dependency register first (rule 4: prefer MIT, BSD, Apache-2.0; ask before copyleft).
PySide6 is LGPL, Tkinter ships with Python (D32).

**The shell prints Chinese as errors (`UnicodeEncodeError: 'charmap'`).**
The Windows console uses cp1252. Set `PYTHONIOENCODING=utf-8` (not with `python -I`, which ignores it; there call
`sys.stdout.reconfigure(encoding="utf-8")`). chatsim's own commands set UTF-8 themselves.

**`chatsim.bat` is "not recognized" in an agent's shell.**
Some agent shells (and PowerShell) do not run programs from the current folder by name; run `.\chatsim.bat`. A double-click or a normal console is not affected.

**A file or program vanished, or Windows blocked it.**
Stop. Do not rebuild it, try variants or work around it. Look only (read-only), then tell the owner what happened (command, path, error, time)
so they can ask IT. Never build packed EXE files or encoded scripts (rule 5).

**Are training and fine-tuning different things?**
No: in chatsim they are the same step (P5). Fine-tuning *trains* a small add-on (a LoRA adapter) on the person's past replies, so the model itself
learns how the person writes. It needs an NVIDIA GPU and runs for hours. The **example index** is something else: no model learns anything; the
embedding model turns each past conversation into numbers once, so chatsim can find similar conversations and put them into the prompt as examples.
The index works today on any PC; fine-tuning is the planned step after it (`docs/TRAINING.md`). Both can be paused and go on later: the index
since D45, training by its checkpoints (DESIGN section 7).

**What is blocked, and why?**
P5 fine-tuning waits for Q3 (a PC with an NVIDIA GPU; this PC has none). P8-2 (Chinese LINE PC export) needs a sample. P8-6 (Linux) needs a
Linux PC or WSL (new software: ask first). Group notices in real exports need a sample (Q2).
