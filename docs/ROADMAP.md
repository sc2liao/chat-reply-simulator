# ROADMAP

Phases, tasks and acceptance criteria. Status lives in the board in `AGENTS.md`; this file says *what* each task is.
Design background: `docs/DESIGN.md`. Rules every task must follow: `AGENTS.md` section 6.

Dependency picture: P2 and P3 are independent and can be done in parallel by two agents. P4 needs both. P5 needs P2, P3 and P4.
P6 (messages only) and P8 can start any time after P1. P7 needs P3.

---

## P1 Foundation - DONE (2026-12-30)

Delivered: LINE PC importer with format detection (`importers/`), cleaning (`clean.py`: redaction, `seq`, bursts, sessions, exchanges),
the vault (`store.py`: merge and de-duplicate, atomic writes, versioned redaction profile), numbers about a chat (`stats.py`), the CLI
(`sniff`, `import`, `persons`, `stats`, `remove`, `where`), 80 unit tests on invented data, repo hygiene test, this documentation.
Checked on a real export in a throw-away vault: counts equal an independent first analysis; nothing identifiable was left after redaction;
two overlapping partial exports merge to exactly the full chat in either order; importing a file twice adds nothing.

Review fixes (2026-12-31): day lines need the matching weekday (D14), parser versions are recorded and checked (D15),
names cut at a space stop the import (D16), stricter person ids; 89 tests. Follow-ups found by the review and by the check on the
owner's real export (2026-12-31), **all three DONE 2026-12-31** (D18-D21: parser `line_pc-v3`, redaction `standard-v2`):

| Task | What |
|---|---|
| P1-F1 | A different contact with the same display name is merged into the existing person without notice. `import` should say whether it creates a new person or adds to an existing one, and warn when an import into an existing person has no duplicates but overlapping dates (a sign it is another chat). |
| P1-F2 | Redaction false positives: `thanks.be careful`, `ok.me too`, `Apple.TV` become `<URL>`; `價格 100 200 300` becomes `<NUMBER>`. Tighten `BARE_URL_RE` and the digit-run rule, with tests, and bump `REDACTION_VERSION` to 2. |
| P1-F3 | LINE event lines are stored as if the person typed them (found on the real export): the duration of a call that took place (`MM:SS` as the whole message, should be kind `call`), `<name> unsent a message.` (should be a system event like `Message unsent.`), `Gifted you some stickers!`, `<name> made an <u>announcement</u>.`, LINE Pay transfer notices (Chinese system text with an amount) and file attachments shown as a bare file name (`notes.pdf`). Recognise them with invented tests, let `sniff` count them, and bump `LinePcImporter.version` to 3. For P2: a message that is only a link becomes `<URL>` after redaction and should not be used as an example reply. |

---

## P2 Datasets and evaluation (no model needed) - DONE (2026-12-31)

Goal: a trustworthy way to measure replies, and the training file format for fine-tuning.

| Task | What |
|---|---|
| P2-1 | `src/chatsim/dataset.py`: `build_exchanges(messages, me, other, responder, context_turns=4, replies_only=True)` on top of `clean.py`; `time_split(exchanges, test_fraction=0.1)` splits by the reply's timestamp (newest part = test). Deterministic. |
| P2-2 | CLI `chatsim export-finetune PERSON --role them\|me [--split train\|test\|all] [--context-turns 4] [--out FILE]`. JSONL, one chat per line: `{"messages":[{"role":"system",...},{"role":"user",...},{"role":"assistant",...},...]}`. `--role them` = simulate the person (the person is `assistant`); `--role me` = suggest the owner's reply. Default output folder: `<vault>/persons/<id>/datasets/`. Bubbles of one turn are joined with a newline, newlines inside a bubble become a space (decision D10). |
| P2-3 | `src/chatsim/metrics.py` and CLI `chatsim eval-style PERSON --candidates FILE`: length distribution, bubbles per reply, emoji rate, punctuation habits, Traditional vs Simplified character share, for candidate replies against the real held-out replies. Also a `random real reply` baseline. |

Acceptance: unit tests on invented chats; every test-split reply is later than every train-split reply; CLI prints counts only;
dataset files are written only inside the vault (never the repo); docs updated (DESIGN section 11, decision log).

Later (2027-01-01, D40): each record's system message carries the same date-and-time and note lines as the prompt at chat time;
the `.meta.json` says which (`"prompt"`), so a fine-tune (P5) knows the prompt it was trained with.

---

## P3 Runtime with Ollama - DONE (2026-12-31)

Goal: pick the right model for each PC and get a first working simulation (no retrieval yet).

| Task | What |
|---|---|
| P3-1 | `src/chatsim/hw.py`: RAM (stdlib: `ctypes` + `GlobalMemoryStatusEx` on Windows, `os.sysconf` on Linux), NVIDIA VRAM from `nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits` if present. Tier choice from `config/tiers.json`, per-PC override in `<vault>/settings.json`. |
| P3-2 | `src/chatsim/llm.py`: stdlib `urllib` client for the local Ollama server (default `http://127.0.0.1:11434`): list models, `/api/chat` (with `think: false`, options, optional streaming), `/api/embed`. Clear errors for "server not running" and "model not pulled". Verify endpoint details against the installed Ollama version. |
| P3-3 | `chatsim doctor`: shows detected hardware, chosen tier and model, whether Ollama answers, which models are missing, and prints the exact `ollama pull <tag>` commands. **It never installs or pulls anything by itself** (the owner is asked first). |
| P3-4 | `src/chatsim/simulate.py` and `chatsim chat PERSON [--mode them\|me]`: system prompt, the last N turns of the live conversation, reply split into bubbles. Commands `/mode`, `/regen`, `/quit`. The transcript is not saved. |

Acceptance: tests run against a stub HTTP server in a thread (no real Ollama needed); the REPL loop is tested by feeding stdin;
a manual run on a real Ollama is recorded in the handoff log (model, tier, timings; **no chat content**); Traditional Chinese output is checked.

Delivered (2026-12-31): all four tasks, plus per-PC settings (P6-2) and example replies found by word overlap, so the first simulation
already imitates the person without any model download (DESIGN section 6, D24). Extra chat commands: `/clear`, `/timing`, `/help`.
Replies stream bubble by bubble. The manual run (qwen3:8b on a CPU, invented data) is in the AGENTS.md handoff log.
Later (2027-01-01, D38): the models load in the background when a conversation opens (setting `preload`); without a GPU the first reply
came after 6.5 s instead of 23.3 s when the owner typed for 20 s (DESIGN section 6).
Later (2027-01-01, D40): the date and time (setting `time_in_prompt`) and the owner's note about the chat (`chatsim note`, the window's
Person menu) follow the system prompt; "Another reply" and `/regen` use a slightly higher temperature, so the second answer differs more.

---

## P4 Retrieval (route A) - DONE (2026-12-31); the final embedding choice is the owner's run on the real chat

| Task | What |
|---|---|
| P4-1 | `src/chatsim/index.py`: one SQLite file per person (`index.sqlite`). Each exchange's context text is embedded; vectors, the embedding model id and the vector size are stored. `chatsim index PERSON [--rebuild]` embeds only new exchanges (keyed by a hash of the exchange). A changed embedding model or size forces a rebuild. |
| P4-2 | Search: brute-force cosine similarity (pure Python first; `numpy` only if the owner approves). `top_k` with optional recency and diversity. |
| P4-3 | Few-shot prompt builder and integration into `simulate.py` (see DESIGN section 6). |
| P4-4 | Evaluation with the P2 metrics plus `chatsim blind-test PERSON` (shows real vs generated reply pairs, asks the owner to guess, records the score). Choose the embedding model (`qwen3-embedding:0.6b` vs `bge-m3`) with it and freeze the choice in `config/tiers.json`. |

Acceptance: incremental re-index test; evaluation runs never index the test split; works with no network except the local Ollama; docs updated.

Delivered (2026-12-31): P4-1 to P4-3, and the tools for P4-4: `chatsim eval-generate PERSON` writes generated replies for held-out
conversations (into `<vault>/persons/<id>/evals/`, then `eval-style` scores them) and `chatsim blind-test PERSON` records the owner's score.
The index holds every exchange; evaluation runs search only replies before the test cutoff (filtered at search time, a test checks it),
which is what "never index the test split" was meant to guarantee (D25). Brute-force search in pure Python; `numpy` was not needed.
P4-4 (2026-12-31): with the owner's OK both embedding models were downloaded and compared on invented paraphrases (DESIGN section 6, D31).
Both are far better than word overlap and close to each other, so the smaller `qwen3-embedding:0.6b` stays the default.
**For the owner:** the final check on the real chat: `chatsim index PERSON`, `eval-generate` + `eval-style`, `blind-test`; to compare,
`chatsim settings embedding_model bge-m3`, `chatsim index PERSON --rebuild` and the same runs; keep the better one in `config/tiers.json`.
Later (2027-01-01, D39): `index` saves every batch, newest replies first, so a stopped build goes on where it stopped; a search reads only its
role's vectors. Measured cost (invented data, this PC): about 0.5 s per search for 12,000 replies in pure Python. **Possible next step:**
optional `numpy` for chats with tens of thousands of replies on a GPU PC (examples are picked for every message there); ask the owner and
check the licenses bundled in the exact wheel first (rule 4).

---

## P5 Fine-tuning (route B)

| Task | What |
|---|---|
| P5-1 | `docs/TRAINING.md`: choose the toolchain (LLaMA-Factory, Unsloth or TRL + PEFT) after checking license, Windows support and VRAM needs; pin versions; write a reproducible recipe (QLoRA, rank, learning rate, epochs, sequence length). WeClone is AGPL-3.0: read it for ideas, copy nothing. **Drafted (2027-01-01): `docs/TRAINING.md`** (D35: TRL + PEFT; pins with licenses, recipe, the three ways to serve with Ollama, resource control, smoke test, checklist). The first run on the training PC confirms it (its section 11). |
| P5-2 | `chatsim train PERSON --base <tag> [--from-scratch\|--continue]` as a thin wrapper that calls the external tool and writes `adapters/<base-slug>/vNNNN/` + `manifest.json` (base tag and digest, dataset hash, parameters, date, scores). Heavy dependencies stay outside the core package: the worker runs with the Python of `.venv-train`, which `chatsim setup --train` creates after asking (TRAINING.md section 3). Add `.venv-train` to `SKIP_DIRS` in `tests/test_hygiene.py`, which today skips only `.venv` and `venv`. |
| P5-3 | Ollama integration: generate a Modelfile (`FROM <base>`, `ADAPTER <path>`), `ollama create chatsim-<person>-vNNNN`, refuse an adapter whose base tag differs from the PC's model and fall back to route A. |
| P5-4 | Evaluation gate and versions: compare with the retrieval baseline, `chatsim adapters PERSON` to list, activate and roll back. Retrain policy from DESIGN section 8. |
| P5-5 | Resource control (D30, DESIGN section 7): training as a background process at low priority; limits (VRAM, CPU threads, batch size) and profiles `light` / `balanced` / `full`; checkpoints with pause, stop and resume; an optional time window; a warning (or a pause) while a chat uses the same GPU. |

Blocked by Q3: which PC has an NVIDIA GPU, and how much VRAM (`chatsim.bat setup --check` prints it). The development PC has none.

Acceptance: a smoke test with a tiny model and a tiny invented dataset; documented hardware needs; adapters are git-ignored;
training can be paused and resumed without losing more than one checkpoint interval; the PC stays usable during a `light` run;
the docs warn that renting a GPU sends the (redacted) chats to another company and needs the owner's explicit OK.

---

## P6 Portability - DONE (2026-12-31)

| Task | What |
|---|---|
| P6-1 | `src/chatsim/pack.py`, `chatsim pack PERSON --out FILE.cpack` and `chatsim unpack FILE`. Messages and metadata first, then optional index and adapters. Passphrase prompted with `getpass`, never a command-line argument. Standard authenticated encryption (see DESIGN section 9). **DONE (2026-12-31)**; adapters join the pack in P5. |
| P6-2 | Per-PC `<vault>/settings.json` and `chatsim settings` (show and change model overrides, Ollama URL). **DONE (2026-12-31).** |
| P6-3 | `docs/NEW_PC.md`: set up a new PC in ten minutes (Python, clone, Ollama, `doctor`, `unpack`). **DONE (2026-12-31)**, including `unpack`. |
| P6-4 | `chatsim setup` (`chatsim.bat setup`; D44 replaced `setup.bat` and `setup.sh`): check the device, then install what is missing (`.venv` packages, Ollama, models, git hook), asking first (D28, DESIGN section 14). **DONE (2026-12-31).** |
| P6-5 | `chatsim uninstall` (`chatsim.bat uninstall`; D44 replaced `uninstall.bat` and `uninstall.sh`): remove chatsim's models and `.venv`; Ollama only with `--ollama`; saved people and settings only with `--data` after typing DELETE; asking first (D33, DESIGN section 17). **DONE (2027-01-01).** |

Delivered (2026-12-31): packs with AES-256-GCM and scrypt from `cryptography` (owner's OK, Q10), installed into `.venv` by `chatsim setup` (D29).
Tests on invented data: round trip, wrong passphrase, a changed byte, merge without duplicates, index copied only for the same embedding model,
refusal inside a git folder and in company cloud folders. The passphrase is read with `getpass` only.

Acceptance: round trip on invented data; wrong passphrase fails cleanly; a modified pack is detected; unpacking into a vault that already has the person merges without duplicates; no secrets in logs or shell history.

---

## P7 UI - DONE: local web page `chatsim ui` (2026-12-31), desktop window `chatsim gui` (2027-01-01)

Decided (Q1, D27): a local web page (standard library `http.server` + one HTML file, no dependency, the same on Windows and Linux). The core holds no UI code,
so a Qt front end could still be added later.

Features: person list with stats; chat window with bubbles and a typing indicator; mode switch (simulate them / suggest mine); import wizard (choose file, detected format, choose "me", report); settings (model tier, Ollama status); delete person.
Acceptance: UI calls only the core API (no logic in the UI); nothing is sent anywhere but the local Ollama; works with a stub backend in tests.

Delivered (2026-12-31, DESIGN section 15): person list (messages, period, index yes/no), chat window with streamed bubbles and a typing indicator,
mode switch, "Another reply", "New conversation", status (model, tier, CPU/GPU, Ollama), optional speed line. Tests use the stub Ollama.
Added 2027-01-01 (D43): the import wizard, settings, deleting a person, and the person tools (ask, statistics, note, example index), through `app.Core` like the window.
Model downloads and packs stay in the desktop window and the terminal.

| Task | What |
|---|---|
| P7-2 | Desktop window (D32, DESIGN section 16): `chatsim gui`, double-click `chatsim.bat` (was `chatsim-gui.bat` until D44). People, import wizard, example index, chat with streamed bubbles, settings, packs, help. Logic in `app.Core` (no window code). **DONE (2027-01-01).** |
| P7-4 | The web page does what the window does except models and packs (D43, DESIGN section 15): import, settings, remove, ask, statistics, note, example index. **DONE (2027-01-01).** |
| P7-3 | Change the model while the program runs (D34): Model box, Models dialog (size, fits this PC, measured speed, note; use, make default, download, remove, free memory), `/model`, `/models`, `/examples` in `chat`. **DONE (2027-01-01).** |

Acceptance (P7-2, P7-3): every feature works with the stub Ollama in tests (`tests/test_app.py`, `tests/test_gui.py`); a switch changes the model of the next request and keeps the conversation;
downloads and removals only after a question; closing frees only chatsim's models; a start error is shown in a message box. Checked by hand with the real Ollama on invented data.

---

## P8 More sources and extras

| Task | What |
|---|---|
| P8-1 | LINE phone export importer (`importers/line_phone.py`, parser `line_phone-v1`). Moved to a later phase by the owner (2026-12-31); a sample came on 2027-01-01 (Traditional Chinese interface) and the format is in `docs/LINE_PHONE_FORMAT.md`. **DONE (2027-01-01)**; the rules marked *expected* there are built as written and are checked with the next sample. |
| P8-2 | LINE PC export in other interface languages (Chinese): needs a sample. |
| P8-3 | Telegram JSON (`result.json`) and WhatsApp `.txt` importers. **DONE (2027-01-01)**, D41; formats in `docs/TELEGRAM_FORMAT.md` and `docs/WHATSAPP_FORMAT.md`. The owner checks one real export of each with `sniff` and `import --dry-run`. |
| P8-4 | Group chats: more than two participants; "simulate member X" with the others as context. **DONE (2027-01-01)**, D37, DESIGN section 18. Whole-group simulation (who writes next) is not built. |
| P8-5 | "Ask the chat": questions answered from a person's history using the retrieval index; chat insights. **DONE (2027-01-01)**, D42, DESIGN section 20. |
| P8-6 | Linux check: paths, `nvidia-smi`, run the tests on Linux. Needs a Linux PC, or WSL on Windows (new software: the owner's OK first). |
| P8-7 | Future plan (the owner's idea, 2027-01-01): more front ends, a richer one next to the Tkinter window and the web page. Not for speed (the model takes seconds, the window milliseconds) but for looks and comfort: for example a Qt window (PySide6, LGPL-3.0: the owner's OK first, rule 4; about 200 MB more to install on each PC) or a richer web page. Every front end calls `app.Core` only (D43), so a new one is mostly layout. Not started. |

Details (written 2027-01-01, before any code; adjust them while building):

**P8-1 LINE phone** (`importers/line_phone.py`)
* Implements `docs/LINE_PHONE_FORMAT.md`. `sniff`: the `[LINE] ` header with day lines that carry a Chinese weekday, or at least 5 lines of
  time, tab, name, tab next to such day lines. The PC importer already returns 0 for tab-separated files, so the two never compete.
* `ParseResult` gets an optional `partner` (the name in the header): `sniff` prints the suggested `--me` (a participant name, as today, never
  message text), and the window preselects it.
* Importing a phone export into a person saved from a PC export, or the other way round, stops with a message that explains D36 instead of the
  general parser message.
* Acceptance: invented samples in `tests/samples.py` for the header, day lines (a date with the wrong weekday inside a message stays text), tabs
  inside the text, every placeholder, calls, notices, messages with several lines with and without quotes, 12-hour times, CRLF and a BOM;
  a LINE PC file is not taken by this importer, and the other way round; the owner checks one real export with `sniff` and `import --dry-run`
  (counts only).

**P8-3 Telegram** (`importers/telegram_json.py`; DONE 2027-01-01, as planned below, plus: a caption becomes a text message after its media; a
missing writer is `Deleted Account`; two accounts with one name give a warning; the chat's `name` is used like the LINE phone header)
* Source: Telegram Desktop, "Export chat history" of one chat, format "Machine-readable JSON": the file `result.json` (media folders are ignored).
  A whole-account export (a `chats.list`) is refused with a message that says to export one chat.
* Fields: `type` (`message` or `service`), `date` (local time, cut to the minute; `seq` keeps repeats in the same minute), `from`, `text` (a string,
  or a list of strings and objects with a `text` field, joined), `photo`, `media_type`, `forwarded_from`. An edited message holds its final text.
* Kinds: `photo` -> photo; `media_type` `sticker` -> sticker (its `sticker_emoji` is not stored as text: nobody typed it); `video_file`, `video_message`,
  `animation` -> video; `voice_message`, `audio_file` and other files -> file; the service action `phone_call` -> call. Other service lines are system
  events counted by `action`; forwarded messages are skipped and counted (`forwarded`), because nobody in the chat typed them (like D18).
* `sniff`: a JSON object with a `messages` list whose items have `type` and `date`. Names come whole from `from`, so D16 never applies.

**P8-3 WhatsApp** (`importers/whatsapp_txt.py`; DONE 2027-01-01, as planned below, plus: when no number is above 12, the order in which the
dates go forward decides before the owner is asked; the window asks with two buttons; exports with media are read too (file names give the
kind); iPhone lines with the invisible mark are notices unless they are media or calls; the iPhone's encryption notice gives the chat's name;
a zip file is refused with advice)
* Source: "Export chat", "Without media": a `.txt` file (some phones put it in a zip: unzip first).
* Line layouts: Android `5/1/26, 21:05 - Name: text`, iOS `[5/1/26, 21:05:30] Name: text`; a line without this header continues the previous message.
  Remove the invisible marks U+200E and U+202F before matching, and the suffix `<This message was edited>`.
* Day or month first, and 12- or 24-hour time, follow the phone's settings. The importer decides the date order from the whole file (a first number
  above 12 means day first, a second number above 12 means month first); when the file cannot tell, `import` stops and asks for
  `--date-order dmy|mdy`, like `--names` (D16).
* Lines without `Name:` (the encryption notice, group changes) and "This message was deleted" / "You deleted this message" are system events.
  `<Media omitted>` (Android) -> file; iOS `image omitted`, `sticker omitted`, `video omitted`, `audio omitted`, `document omitted` -> photo, sticker, video, file, file.
* Phones set to another language (for example Chinese) write these lines, dates and times differently: English first; other languages need a small
  sample with names and text changed, like P8-2.

Acceptance (both): invented samples for every layout in `tests/samples.py`; the same checks as LINE (redaction after parsing, `seq` after redaction,
no message text in any output, an importer `version`); the owner checks one real export with `sniff` and `import --dry-run`, which print counts only.

**P8-4 Groups** (DONE 2027-01-01; as built, D37 and DESIGN section 18)
* `import FILE --me NAME --group [--person ID]` accepts more than two participants; `person.json` gets `kind: "group"`; `participants` grows
  when a later export brings new members (added at the end, so member numbers stay). Two-person imports stay as they were.
* Simulate a member: `chat ID --as NAME|NUMBER` (the window: a member box; the web page: a member list; default the member who wrote most).
  For member X the replies are X's turns, the context is the turns before them from anyone, and each line of the others starts with the
  writer's name, so the model sees who said what. The same in datasets (`to_chat`) and at chat time.
* Datasets, index and stats per member: the index's role column is `m<N>`; files and stats number the members (`member1`, `them-member3-train.jsonl`)
  instead of naming them (D11). `chatsim members ID` lists numbers and names for the owner.
* The owner said yes to group chats without choosing between one member and the whole group; one member was built (the plan's default).
  "Suggest my reply" works in groups too. Open: whole-group simulation; group notices in a real export (sample wanted, Q2).
* Tests: `tests/test_groups.py` (import, members, prompts, datasets, index without names, stats, CLI, window logic, web page) and a window
  test in `tests/test_gui.py`; checked by hand with the real Ollama on the invented group (index 12 s, replies in the member's own words).

**P8-5 Ask the chat** (DONE 2027-01-01. As built: the vectors of the example index serve the search, each standing for the two turns
before a reply, so there is no second index; a match is widened to 4 turns before and after; shared words add 0.3 to the
meaning score, and without an index they decide alone, leaving question words out. Insights: Person > Statistics… in the window,
and `stats` now counts messages per hour. Checked by hand with qwen3:8b on the invented trip chat in `tests/test_ask.py`.)
* `chatsim ask PERSON "QUESTION"` and an Ask tab in the window. The question is embedded and compared with windows of the chat (about 10 turns each,
  stored as vectors without text, like the index, D25); the best windows are read from `messages.jsonl` with their dates and given to the chat model,
  which answers and names the dates it used. Without an index, word-overlap search finds the windows (as in route A).
* Insights: a page of numbers from `stats` (messages per month, reply delays, active hours), shown to the owner in the window only.
* It shows chat text to the owner by design, like `chat`: agents run it on invented data only, and logs print counts only (rule 1).
* Acceptance: an invented chat with known facts (an invented trip on an invented date). With the stub Ollama the right windows are found; with the
  real model, checked by hand, the answer names the date.

---

## Rules for finishing any task

1. Tests with invented data, all green (`python -m unittest discover -s tests -v`).
2. Update the status board, decision log and handoff log in `AGENTS.md`; update `docs/DESIGN.md` if a design decision changed.
3. If you added a third-party package, add it to the dependency register in `AGENTS.md`.
4. Make sure no private data is in the repository (`tests/test_hygiene.py` passes; no real names, quotes or numbers in any file).
