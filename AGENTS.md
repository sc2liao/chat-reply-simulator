# AGENTS.md - start here

You are joining a personal project, **chatsim**: a program that reads a chat export with one person, saves that person,
and later simulates how they would reply, using a local AI model. Read this file first (5 minutes), pick a task from the
status board, and finish by updating this file. Details: `docs/DESIGN.md` (architecture), `docs/ROADMAP.md` (tasks),
`docs/DATA_FLOW.md` (every step from an export to a reply and to fine-tuning, with each file's format), `docs/FAQ.md` (questions of the
owner and of developers), `docs/LINE_PC_FORMAT.md`, `docs/LINE_PHONE_FORMAT.md`, `docs/TELEGRAM_FORMAT.md` and `docs/WHATSAPP_FORMAT.md` (input formats).

## 1. Goal

Import a chat history (LINE first) -> save it as a *person* -> choose a saved person -> type a message -> the program answers
the way that person would, using a local model (Ollama). It runs on several of the owner's Windows PCs with different hardware,
keeps private data out of git, and can later move saved people to another PC.

## 2. Owner requirements

| ID | Requirement (owner's intent) |
|---|---|
| R1 | **Simulate the person**: the owner types, the program answers as that person. This is the core mode. A switch "suggest my reply (as me)" is secondary. Later ideas: ask questions about a chat, chat insights. |
| R2 | **Many people**: import one chat record, the program processes and saves it as a person; import the next; choose whom to simulate. |
| R3 | **Different hardware per PC**: the chat model differs per PC (tier table in `config/tiers.json`). Windows now, Linux possible later. |
| R4 | **Private data never in git**, but it must be possible to take it to another PC when the program is installed there (encrypted person packs, P6). |
| R5 | **LINE first**, importers are plug-ins so other apps can be added. PC export now, phone export later. Groups later. |
| R6 | **Fine-tuning** is wanted as the step after the retrieval baseline. New chats must be addable later (see DESIGN section 8). |
| R7 | **Other agents will work on this**: keep this file, the roadmap and the logs current. |

About the owner: a software developer (Qt and drivers at work), not a native English speaker (write plainly and explain the reasoning behind choices),
chats are in Traditional Chinese.

## 3. Status board

| Phase | What | Status | Needs |
|---|---|---|---|
| P1 | Foundation: LINE PC importer, redaction, vault, stats, CLI, tests | **DONE** (2026-12-30; review fixes and real-export check 2026-12-31; follow-ups P1-F1 to P1-F3 DONE 2026-12-31: parser `line_pc-v3`, redaction `standard-v2`) | - |
| P2 | Datasets and evaluation (time split, fine-tune export, style metrics) | **DONE** (2026-12-31) | P1 |
| P3 | Runtime: Ollama client, hardware tiers, `doctor`, chat REPL baseline | **DONE** (2026-12-31; manual run with qwen3:8b on the CPU recorded in the handoff log) | P1 |
| P4 | Retrieval: per-person embedding index, few-shot prompts, blind test | **DONE** (2026-12-31). Both embedding models are installed and tested on invented data (D31); the final choice on the real chat is the owner's run of `eval-generate`/`eval-style`/`blind-test` | P2, P3 |
| P5 | Fine-tune (LoRA/QLoRA), adapters, retrain policy, eval gate | TODO, blocked by Q3 (which PC has an NVIDIA GPU; this PC has none). Resource principle decided (D30). P5-1 drafted 2027-01-01: `docs/TRAINING.md` (D35), to be confirmed on the training PC | P2, P3, P4 |
| P6 | Portability: encrypted person packs, per-PC settings | **DONE** (2026-12-31): P6-1 packs, P6-2 settings, P6-3 `docs/NEW_PC.md`, plus `chatsim setup` (D28); `chatsim uninstall` (D33, 2027-01-01) | P1 |
| P7 | UI | **DONE**: local web page `chatsim ui` (D27, 2026-12-31; import, index, ask, statistics, note, settings and remove added 2027-01-01, D43); desktop window `chatsim gui` / double-click `chatsim.bat` with import, index, settings, packs and model management (D32, D34, 2027-01-01) | P3 |
| P8 | More importers (LINE mobile, Telegram, WhatsApp), groups, ask-the-chat, Linux | P8-1 LINE phone importer **DONE** (2027-01-01, parser `line_phone-v1`, `docs/LINE_PHONE_FORMAT.md`); P8-3 Telegram and WhatsApp importers **DONE** (2027-01-01, D41, parsers `telegram_json-v1` and `whatsapp_txt-v1`; to be checked on a real export); P8-4 group chats **DONE** (2027-01-01, D37, DESIGN section 18); P8-5 ask the chat and statistics in the window **DONE** (2027-01-01, D42, DESIGN section 20); P8-7 more front ends (e.g. Qt): future plan; the rest TODO | P1 |

To claim a task: change its status to `IN PROGRESS (<agent>, <date>)` here before you start; set `DONE (<date>)` when finished.
P2 and P3 do not depend on each other and can run in parallel.

## 4. Repo map

```
AGENTS.md               this file (CLAUDE.md just points here)
README.md               quick start for the owner
pyproject.toml          package metadata; the core has no dependencies (extra "packs" = cryptography)
requirements.txt        optional packages, pinned; chatsim setup installs them into .venv (git-ignored)
run_chatsim.py          the launcher: python run_chatsim.py <command>; runs in .venv when it works (never for uninstall)
chatsim.bat             the only script on Windows (D44): double-click = window, drop a file = window + import, chatsim.bat setup / uninstall / COMMAND
.gitattributes          LF line endings on every PC
.gitignore              keeps exports, vault files, packs and Python caches out of git
.githooks/pre-commit    runs tests/test_hygiene.py before each commit (enable once per clone, section 5)
config/tiers.json       hardware -> model table (shared default, in git)
docs/DESIGN.md          architecture and design decisions
docs/DATA_FLOW.md       the data from an export to a reply and to fine-tuning: commands, code, files and their formats, with examples
docs/FAQ.md             questions and answers for the owner (using chatsim) and for developers and agents (changing it)
docs/ROADMAP.md         phases and tasks with acceptance criteria
docs/LINE_PC_FORMAT.md  observed LINE PC export format
docs/LINE_PHONE_FORMAT.md observed LINE phone export format (P8-1, importers/line_phone.py)
docs/TELEGRAM_FORMAT.md expected Telegram Desktop JSON format (P8-3, importers/telegram_json.py)
docs/WHATSAPP_FORMAT.md expected WhatsApp text format, Android and iPhone (P8-3, importers/whatsapp_txt.py)
docs/TRAINING.md        (P5) fine-tuning: toolchain, pinned versions, recipe, serving with Ollama, checklist for the training PC
src/chatsim/
  models.py             Message, Turn, Exchange
  importers/            one module per chat app (line_pc.py, line_phone.py, telegram_json.py, whatsapp_txt.py) + registry (base.py = contract)
  clean.py              redaction, seq numbering, bursts, sessions, exchanges
  store.py              the vault: persons/<id>/{person.json, messages.jsonl, datasets/, ...}
  stats.py              numbers about a chat
  importing.py          sniff and import an export (shared by the CLI and the window)
  dataset.py            (P2) exchanges per role, time split, chat-format records for fine-tuning
  metrics.py            (P2) style metrics, style distance, Traditional/Simplified character pairs
  prompts.py            (P2) system prompts per role and language (shared by datasets and the runtime)
  settings.py           (P6-2) per-PC <vault>/settings.json: Ollama address, model overrides, examples
  hw.py                 (P3) RAM and NVIDIA VRAM detection, tier choice from config/tiers.json
  llm.py                (P3) Ollama client (native /api/chat and /api/embed, urllib, no proxy)
  retrieve.py           (P3/P4) example search: word overlap (TF-IDF) and the shared picker
  ask.py                (P8-5) ask the chat: find the parts of a chat about a question, answer from them (D42)
  index.py              (P4) per-person embedding index (SQLite, vectors only, incremental)
  simulate.py           (P3/P4) prompt building, reply bubbles, the chat loop
  runtime.py            (P3/P4) settings + hardware -> models; which search each role uses; make_simulator
  catalog.py            (D34) installed and suggested models: size, fits this PC, a note on speed and quality
  setup_pc.py           (P6) chatsim setup: device check, .venv packages, Ollama, models, git hook, tests
  uninstall_pc.py       (D33) chatsim uninstall: chatsim's models, .venv; Ollama and saved data only when asked
  pack.py               (P6-1) encrypted person packs (AES-256-GCM, scrypt; needs cryptography)
  webui.py, ui/         (P7) local web page: http.server on 127.0.0.1 + one HTML file; does what the window does, through app.Core (D43)
  app.py                (D32) what the desktop window does, without window code (tested with the stub Ollama)
  gui.py                (D32) the desktop window (Tkinter, part of Python)
  cli.py                argparse commands
tests/                  unittest, invented data only (samples.py); stub_ollama.py is a fake Ollama server for tests
docs/NEW_PC.md          setting up another PC
```

## 5. Commands

Python 3.10 or newer; the core needs only the standard library. On Windows use `py -3`, `python` or `chatsim.bat`.
On a new PC run `chatsim.bat setup` first (`.\chatsim.bat` in PowerShell; `python3 run_chatsim.py setup` on Linux); `--check` only reports.

```
python -m unittest discover -s tests -v                       # run the tests (from the repo root)
python run_chatsim.py sniff FILE [--date-order dmy|mdy]       # what format is this export? (nothing saved)
python run_chatsim.py import FILE --me "YOUR NAME" [--person ID] [--names "A,B"] [--redact standard|off] [--dry-run] [--merge] [--group] [--date-order dmy|mdy]
python run_chatsim.py persons                                 # list saved people
python run_chatsim.py members PERSON                          # member numbers and names (group chats: for --as); shows names, for the owner
python run_chatsim.py stats PERSON [--json]                   # numbers about one chat
python run_chatsim.py ask PERSON ["QUESTION"] [--show] [--parts 3] [--search auto|embedding|lexical] [--model TAG] [--timing]   # answer from the chat (shows chat text)
python run_chatsim.py remove PERSON --yes                     # delete a saved person
python run_chatsim.py note PERSON ["TEXT" | --clear]          # show or set the owner's note about a chat (goes into the prompts, D40)
python run_chatsim.py where                                   # print the vault folder
python run_chatsim.py export-finetune PERSON [--role them|me] [--split train|test|all] [--context-turns 4] [--test-fraction 0.1] [--out FILE]
python run_chatsim.py eval-style PERSON --candidates FILE [--role them|me] [--json]   # style of candidate vs real held-out replies
python run_chatsim.py settings [KEY [VALUE] | KEY --unset]    # this PC's settings (chat_model, embedding_model, examples, ollama_url, ...)
python run_chatsim.py doctor                                  # hardware, tier, Ollama, missing models (prints `ollama pull`, never pulls)
python run_chatsim.py chat PERSON [--as MEMBER] [--mode them|me] [--model TAG] [--examples N] [--retrieval auto|embedding|lexical|none] [--timing]
python run_chatsim.py index PERSON [--role them|me|both] [--as MEMBER] [--rebuild]  # embedding index (needs the embedding model)
python run_chatsim.py eval-generate PERSON [--role them|me] [--limit 50] [model options]   # generated replies for held-out conversations
python run_chatsim.py blind-test PERSON [--role them|me] [--rounds 10] [model options]     # owner guesses real vs generated; saves the score
python run_chatsim.py gui [FILE] [model options]              # the desktop window (also: double-click chatsim.bat; FILE: an export to import)
python run_chatsim.py ui [--port N] [--no-browser] [model options]   # local web page for chatting (127.0.0.1 only)
python run_chatsim.py pack PERSON --out FILE [--no-index] [--force]   # encrypted file to carry a person to another PC
python run_chatsim.py unpack FILE [--person ID]               # add the person in a pack (new, or merged by message key)
python run_chatsim.py setup [--check] [--yes] [--model TAG] [--no-models] [--skip-tests]   # check and set up this PC
python run_chatsim.py uninstall [--check] [--yes] [--ollama] [--data]   # remove what setup installed (runs without .venv; asks first)
git config core.hooksPath .githooks                           # once per clone: privacy check before each commit (setup does it)
```

`chat`, `gui`, `ui`, `ask`, `blind-test`, `note` and the files of `eval-generate` contain chat text (or the owner's note about a real person) on purpose: they are for the owner. Agents run them on invented data only (rule 1).
Group chats (D37): `--as NAME` or `--as NUMBER` chooses the member to simulate in `chat`, `export-finetune`, `eval-style`, `eval-generate` and `blind-test`
(needed for role `them`); `index` indexes every member unless `--as` names one. `sniff` and `members` print participant names (like `--me` needs), never message text.
In `chat`, `/model [TAG]`, `/models` and `/examples [N]` change the model or the number of examples from the next reply on (D34).
Pack tests need `cryptography`: run the tests with `.venv\Scripts\python -m unittest discover -s tests` after setup (with the system Python they are skipped).

`--vault DIR` (or the environment variable `CHATSIM_HOME`) selects another vault, e.g. a temporary one for experiments.
Default vault: `%LOCALAPPDATA%\chatsim` on Windows, `~/.local/share/chatsim` on Linux.

## 6. Rules

1. **Privacy.** Chat content is private data about the owner and the other person. Never commit, paste, print or send: exports, vault files, packs, adapters, datasets (`*.jsonl`), indexes, keys,
   or real names, quotes and numbers from any chat. Statistics about a real chat (message counts, who writes how much, reply delays, emoji habits) stay out of git and docs too: they describe real people.
   Tests, docs and fixtures use invented data only (`tests/samples.py`). Commands that manage data print counts and ids, never message text; keep it that way.
   `chat`, `gui`, `ui`, `ask`, `blind-test`, `note` and the output files of `eval-generate` hold chat text (or the owner's note about the person) by design, for the owner: agents run them on invented data only.
2. **Nothing leaves the PC without the owner's explicit OK.** The only network use is the local Ollama server and model downloads the owner asked for. No cloud APIs, no telemetry, no GPU rental, no company-managed cloud folders (OneDrive/SharePoint at work) for the vault or packs.
3. **Never send messages for the owner.** The program shows suggestions and simulated replies; the owner sends.
4. **Dependencies.** The core stays standard library only; optional features may use packages from `requirements.txt` (pinned, installed into `.venv` by `chatsim setup`). Before adding a package, record it in the register below and prefer MIT, BSD or Apache-2.0.
   Ask the owner before adding anything copyleft (GPL, AGPL, LGPL) or source-available. WeClone (AGPL-3.0) is reading material only: copy no code.
   This is a personal project, not work product code; if it is ever used at work, the employer's license rules apply and the register must be re-checked.
5. **Installs and endpoint protection.** The owner allowed installing what the project needs (2026-12-31), through `chatsim setup`, which asks before every install or download (or runs with `--yes` when the owner chooses).
   Anything else (system settings, GPU drivers, other software) still needs the owner's OK first. Never elevate (no administrator rights).
   Do not build custom-packed EXE files (PyInstaller one-file, PowerShell-to-EXE wrappers) or encoded scripts: managed Windows PCs may block them. Distribute plain Python source with a plain `.bat` launcher.
   If something is blocked or disappears, stop, diagnose read-only, and report it to the owner instead of building variants.
6. **Tests.** Every change comes with tests on invented data. Keep `python -m unittest discover -s tests -v` green, including `tests/test_hygiene.py`.
7. **Cross-platform.** Windows first, Linux later: `pathlib`, `encoding="utf-8"` everywhere, write `\n` line endings, no shell-specific code.
8. **Redaction and parser changes** bump `REDACTION_VERSION` in `clean.py` or the importer's `version` (e.g. `LinePcImporter.version`): stored timestamps and text are part of the de-duplication key, so the store refuses to mix redaction profiles or parser versions.
9. **Raw exports are the owner's originals.** Never modify them; work on copies, outside the repo.
10. **Docs stay true.** Update the status board, decision log and handoff log in the same change; update `docs/DESIGN.md` when a decision changes.

## 7. Contracts other phases rely on

* **Message record** (`messages.jsonl`, one JSON object per line, UTF-8, `\n` endings): `{"ts":"2026-01-05T09:00","sender":"<name>","text":"<redacted text>","kind":"text|photo|sticker|video|call|file","seq":0}`.
  `ts` is local time at minute resolution. Identity key: `(ts, sender, text, seq)`. Read the file with `newline="\n"` (`store.Vault.load_messages` does), not `splitlines()`.
* **Import pipeline** (`importing.prepare_import` + `importing.save_import`, used by `cli.cmd_import` and the window): decode (a zip is refused with advice) -> `importers.detect().parse(text, names, date_order)` -> stop if `uncertain_names` or `uncertain_date_order` -> drop `empty` -> `clean.redact_messages` -> `clean.assign_seq` (after redaction!) -> `Vault.add_import` (merge by key, atomic writes; refuses a different redaction profile or parser version; a parser of another importer gets the D36 message).
  `ParseResult.partner` (the name in a LINE phone header) gives `Sniff.suggested_me`, which `sniff` prints and the window preselects.
* **Python API**: `importers.detect/IMPORTERS/parser_id`, `importing.sniff_file(names, date_order)/prepare_import(group=..., date_order=...)/save_import` (a path or the file's bytes), `clean.redact_messages/assign_seq/merge_bursts/sessionize/iter_exchanges/redaction_profile`,
  `store.Vault(root).list_persons/load_meta/load_messages/add_import(kind=...)/set_note/remove_person`, `stats.compute_stats(messages, me, other_or_members)`.
  `prompts.system_prompt(role, language, speaker)` + `prompts.context_lines(language, now, note)` (D40) make every system prompt: `simulate.build_messages` and `dataset.iter_chats(..., person, time_in_prompt)` must stay the same shape.
* **Person** (`dataset.load_person(vault, pid, member=None)` -> `Person`): `me`, `other` (the other person, or the chosen group member; raises
  `MemberError` in a group without one), `is_group`, `members` (everyone but the owner; member N = `members[N-1]`), `choose(name_or_number)`,
  `exchanges(role)`, `sessions()` (worked out once, shared by copies), `key_of(sender)` -> speaker key `me`/`them`/`m<N>`, `role_key(role)`,
  `speaker_labels(base)` (adds the members' names), `language()`, `note` (the owner's note, D40).
* **Person metadata** (`person.json`): see DESIGN section 3; a group chat has `"kind": "group"` (DESIGN section 18).
* **Parameters**: burst gap 2 min, session gap 6 h, 4 context turns, a reply must contain real text and answer the other side.
* **Config**: `config/tiers.json` (shared, in git; each tier: `chat_model`, limits, `examples`, `download_gb`; plus `embedding_model` and `embedding_download_gb`). Per-PC settings live in `<vault>/settings.json` (`settings.SPEC` lists the keys), never in git or packs.
* **Runtime API**: `runtime.resolve(vault)` -> `Runtime` (chat model, embedding model, examples, client, `ollama_options()`, `keep_alive`); `runtime.picker_factory(vault, person, rt, retrieval, before=cutoff)`;
  `runtime.make_simulator(vault, person, rt, retrieval)` -> `simulate.Simulator`; `Simulator.reply(transcript, role)` -> bubbles; `simulate.Conversation(sim, mode)` keeps one conversation (used by `chat` and `ui`);
  `Simulator.start_warm_up(role, done)` loads the models in the background when `preload` is on, `warm_up(role)` does it at once; a reply waits for a running warm-up (D38);
  `runtime.uses_index(note)` tells whether a `picker_factory` note means the embedding index;
  `llm.OllamaClient(url).chat/embed/list_models/model_details/loaded_models/pull/delete/unload`. Tests use `tests/stub_ollama.StubOllama`, never a real server.
* **Ask** (D42): `ask.ask(vault, person, question, rt, k=3, search="auto", on_text=None)` -> `Answer` (text, `parts`, `texts` as given to the model, `search`, `note`);
  `ask.find_parts` does the search alone. It reads the example index's vectors by spot (no index of its own, nothing written).
* **Window API** (D32, D34): `app.Core(vault)` holds what the window does, without Tk: `persons` (each with `label`: the name, plus the id in brackets
  when the id is not made from the name, `app.person_label`), `open_conversation`, `rebuild_conversation`, `set_model` (this run only), `make_default`, `ask`, `stats_text`,
  `note`/`set_note`, `download`, `delete_model`, `free_memory`, `sniff`/`prepare_import`/`save_import`, `build_index`, `settings_rows`/`save_settings` (one write, `settings.set_values`),
  `remove_person`, `export_pack`/`import_pack`; `build_index(pid, on_progress, rebuild, stop)`, `index_unfinished(pid)` (also in `persons()` as `unfinished`)
  and `resume_plan()` (the `resume_index` setting and the people whose index build did not finish, D45). `app.SETTING_LABELS`, `SETTING_GROUPS` and `SETTING_CHOICES` describe the settings form of both front ends.
  `catalog.catalog(client, rt)` lists installed and suggested models as `ModelEntry`. `gui.py` only shows the results; Tk objects are touched and freed by the main thread only.
* **Web page** (D27, D43): `webui.WebUI(core, port)` checks each request (Host, Origin, token, size) and calls `app.Core`, nothing else; the endpoints are
  listed in DESIGN section 15. New features go into `Core` first, then into both front ends.
* **Index** (`index.sqlite`): tables `meta` (format, model, dim, query_turns, labels; `speakers` in a group) and `items` (id, role, reply_ts, vector); no text, no names.
  `role` is the speaker key of the one who replies: `me`/`them`, or `me`/`m<N>` in a group (D37). Rebuildable at any time.
  `build` saves each batch as soon as it is embedded, the newest replies of the simulated side first, so a stopped build goes on next time (D39).
  While work is left, `meta` holds `pending` (items still to embed); `unfinished()` -> `{"done", "total"}` or None; `build(stop=callable)` pauses after a batch (D45).
* **Dataset and evaluation files**: `datasets/<role>-<split>.jsonl` (+ `.meta.json`, whose `"prompt"` says whether the date-and-time and note lines are in the records, D40), `evals/candidates-<role>-<time>.jsonl`; for group member N the role part is `them-memberN`.
* **Pack** (`pack.py`, format 1, D29): `CHATSIM-PACK\n` + 4-byte big-endian header length + JSON header + AES-256-GCM(zip) with the prefix as associated data.
  The zip holds `manifest.json` (person, counts, parser, redaction profile, index model, SHA-256 per file), `person.json`, `messages.jsonl`, optional `index.sqlite`. A format change bumps `FORMAT`; old packs must stay readable or be refused with a clear message.

## 8. Dependency register

The core uses no Python packages (standard library only). Optional features use the packages pinned in `requirements.txt`, which `chatsim setup`
installs into `.venv` (today only `cryptography`, for packs, and what it needs). The program talks over HTTP to Ollama, a separate program; chatsim does not
ship it or any model. `chatsim setup` can install Ollama (winget, Windows) and download the models, but only after asking (D28); `doctor` only prints the commands.
Check the exact version's license when adding anything:

| Candidate | Purpose | Phase | License |
|---|---|---|---|
| Ollama (separate program) | local model server | P3, in use | MIT (its repository; not shipped with chatsim; `setup` installs the official winget package `Ollama.Ollama` after asking) |
| Qwen3 models via Ollama | chat models | P3, in use | Apache-2.0: checked for `qwen3:8b` with `ollama show qwen3:8b --license` (2026-12-31); check each new tag the same way |
| `qwen3-embedding:0.6b` via Ollama | embedding model, the default (D31) | P4, in use | Apache-2.0 according to its publisher (Qwen); the Ollama package has no license text (`ollama show --license` prints nothing), so check the model card if the tag changes |
| `bge-m3` via Ollama | embedding model, compared in D31 (optional) | P4, tested | MIT: checked with `ollama show bge-m3 --license` (2026-12-31) |
| `cryptography` 51.0.1 | pack encryption (`requirements.txt`, `.venv`) | P6, in use | Apache-2.0 OR BSD-3-Clause (wheel metadata, checked 2026-12-31). The wheel contains OpenSSL 4.1.1, Apache-2.0 |
| `cffi` 2.1.1 (needed by `cryptography`) | C bindings | P6, in use | MIT-0, a permissive OSI-approved license (wheel metadata, checked 2026-12-31) |
| `pycparser` 3.12 (needed by `cffi`) | C parser | P6, in use | BSD-3-Clause (wheel metadata, checked 2026-12-31) |
| `numpy` | faster vector search, only if needed (not needed so far) | P4 | BSD-3-Clause |
| TRL + PEFT + transformers + accelerate + bitsandbytes, on PyTorch | fine-tuning (D35), only in `.venv-train` on the training PC; not installed | P5, chosen | Apache-2.0 (TRL, PEFT, transformers, accelerate), MIT (bitsandbytes), PyTorch a permissive mix; versions and wheel metadata (read 2027-01-01) in `docs/TRAINING.md` section 3. Pin `trl`, `bitsandbytes` and `datasets` at the first install. `tqdm` (needed by them) is MPL-2.0 AND MIT, allowed by the owner (Q11) |
| Unsloth, LLaMA-Factory | fine-tuning alternatives | P5, not chosen (D35) | Unsloth needs `unsloth_zoo`, published under AGPL-3.0 (ask first, rule 4); LLaMA-Factory is Apache-2.0 but adds a UI and many packages |
| Tkinter (part of Python) | desktop window (D32) | P7, in use | ships with Python (PSF-2.0; Tcl/Tk under its BSD-style license); nothing to install on Windows; Debian/Ubuntu: `sudo apt install python3-tk` |
| PySide6 | Qt UI; not chosen: the web page (D27) and the Tkinter window (D32) need no package | P7 | LGPL-3.0 / GPL-3.0 / commercial: copyleft, ask first |
| OpenCC | Simplified to Traditional fallback, if needed (not needed so far: `metrics.simplified_to_traditional` covers it) | P3/P4 | Apache-2.0 (verify) |

## 9. Decision log

| ID | Decision | Why |
|---|---|---|
| D1 | Core mode is "simulate the person"; "suggest my reply" is a switch; "ask the chat" later. | Owner confirmed. |
| D2 | Start with retrieval (no training); add fine-tuning after the evaluation harness exists. | Retrieval works at once and updates instantly; fine-tuning needs a way to prove it is better (owner asked for fine-tuning as the next step). |
| D3 | One embedding model pinned on every PC; chat model per PC by tier; LoRA adapters per (person, base model tag). | Indexes can travel; adapters only work with their exact base. |
| D4 | Ollama as the local runtime, using its native API (`/api/chat`, `/api/embed`). | `think` control for Qwen3; no pass-through guarantee on the OpenAI-compatible endpoint. |
| D5 | The vault lives outside the repo; people travel as encrypted packs (P6). | Private data never in git. |
| D6 | Only redacted text is stored; the raw export is never copied into the vault; the redaction profile is versioned. | Privacy; stored text is part of the dedupe key. |
| D7 | Minute timestamps; `seq` numbers identical same-minute messages; key `(ts, sender, text, seq)`. | Exports have no message IDs; merging overlapping exports must be safe. |
| D8 | Burst 2 min, session 6 h, context 4 turns, reply must be text and answer the other side. | Matches how chat bursts look in the reference export; tune with P2 metrics. |
| D9 | Standard library only, argparse, unittest until a phase needs more. | Works on managed PCs with nothing to install; easy to review. |
| D10 | A reply is a list of bubbles; datasets join bubbles with a newline (newlines inside a bubble become a space); the runtime splits on newlines. | Real chat replies are often several short messages. |
| D11 | Stats and logs use the roles `me` / `them`, never names. | Keeps names out of outputs. |
| D12 | P1 accepts exactly two participants; groups in P8. | Owner: "maybe group could be later". |
| D13 | Person id = lowercase slug of the other person's name (any language letters, digits, `-`, `_`; max 64). | Safe folder names on Windows and Linux. |
| D14 | A LINE PC day line counts only with the English weekday of its date (`2026.01.05 Monday` or `Mon`); any other date-like line is message text. | Chinese has no spaces, so a "date + phrase" line inside a message looked like a day line: its text was lost and the following messages got the wrong date. |
| D15 | Each importer has a `version`; `person.json` records `parser` (e.g. `line_pc-v2`) and the store refuses a different or missing one, like the redaction profile. | Timestamps and text come from the parser and are part of the de-duplication key; after a parser fix, re-importing would add duplicates. |
| D16 | `import` stops when an auto-detected name may be cut at a space, until `--names` is given. | Otherwise the rest of the name is stored at the start of every message, which spoils the text the simulator learns from. A rare false alarm costs only one `--names`. |
| D17 | The code is kept in the owner's GitHub repository `sc2liao/chat-reply-simulator` (remote `origin`, branch `master`). The repository is public, so commits carry the author `sc2liao` with GitHub's private "noreply" address, never a real e-mail (set once per clone: `git config user.email 30033342+sc2liao@users.noreply.github.com`). Only code and docs go there: no private data and no statistics about a real chat (rule 1). | Owner's choice (Q8, 2026-12-31). The other PCs can clone the code (R3); private data travels separately as encrypted packs (R4, P6). Anyone can read a public repository, including the e-mail inside each commit. |
| D18 | LINE notices under a name (unsent, gift, announcement, LINE Pay transfer) are skipped and counted by type like `Message unsent.`; a body that is only a duration is a call (kind `call`); a bare file name is kind `file` (shown as `[file]`). Parser `line_pc-v3`. | Found on the real export (P1-F3): nobody typed these lines, so they must not teach the simulator how the person writes. A typed time alone ("10:30") is read as a call too; rare. |
| D19 | Redaction `standard-v2`: a bare domain counts only in lower case with a common ending (`.com`, `.tw`, ...) or with a path (`youtu.be/abc`); spaces inside a digit run count only for phone-like (starts with 0 or follows `+`) or card-like (groups of four) runs. | P1-F2: `ok.me too`, `Apple.TV` and `100 200 300` were masked. Phone, card and account numbers and real links are still masked (tests). |
| D20 | `import` reports "new person" or "adds to the saved person"; it stops when at least 3 of the file's messages fall in the saved period but fewer than half of those are saved (`--person NEW_ID` or `--merge` to go on). Dry runs run every check. | P1-F1: a different contact with the same display name was merged silently. An export of the same chat repeats the saved messages in the shared period; another chat does not. |
| D21 | A reply must contain typed text after removing redaction tokens (`models.has_own_text`): a message that was only a link does not count as a reply; emoji and "?" do. | Link-only messages become `<URL>`; as example replies they would teach the model to answer with `<URL>`. |
| D22 | One system prompt per role and language lives in `prompts.py` and is used by datasets and the runtime; the language is detected from the person's messages (Traditional Chinese -> a Chinese prompt asking for 繁體中文/台灣用語, otherwise an English prompt "answer in the language of the conversation"). Chat records alternate user/assistant and start with the user. | A fine-tuned model must see the prompt it was trained with. Q5 (other languages) stays open, but nothing is hard-wired to Chinese. Alternation is what most fine-tuning tools and chat templates require. |
| D23 | Dataset and candidate files are written into the person's vault folder by default; `--out` is refused inside any git working tree. Time split: replies in the cutoff minute go to the test set. | Rule 1 (private data never in git), and "every test reply is later than every training reply" holds even with same-minute replies. |
| D24 | Runtime (P3): Ollama's native `/api/chat` with `think: false` (checked on Ollama 0.40.26), streamed, never through a proxy. Examples come from the person's own past replies; word-overlap search (TF-IDF) is the baseline and the fallback, embedding search is used when the person's index is ready. `examples_refresh` = `auto`: new examples for every message on a PC with an NVIDIA GPU, examples kept for the whole conversation (until `/clear`) without one. Output lines are cleaned (speaker labels, wrapping quotes, Simplified -> Traditional for Traditional chats), at most 5 bubbles. | Thinking wastes time and can leak into the reply. A proxy would send the chat to another machine. Word overlap needs no model download, so a person can be simulated right after import. On the CPU, changing examples made Ollama re-read the whole prompt: 9-15 s per message instead of about 1.5 s (measured, DESIGN section 6). Models sometimes write "對方：" or quotes, or slip into Simplified characters. |
| D25 | Index (P4): one SQLite file per person with ids, roles, reply times and unit vectors, **no text**; `index` embeds only new exchanges and removes vanished ones; a different embedding model, vector size, labels or query length starts over. Evaluation searches only replies before the test cutoff, filtered at search time. | Text is already in `messages.jsonl`; vectors of different models cannot be compared (D3); re-indexing after a new import should take seconds. One index serves chat and evaluation, and the filter keeps test replies out of the examples. Vectors are still derived from the chat, so the index is private like everything in the vault. |
| D26 | `ollama_url` must be this PC (`127.0.0.1`, `localhost`, `::1`); another address is refused unless the owner sets `allow_remote_ollama true`. `doctor` never downloads: it prints the `ollama pull` command; only `chatsim setup` downloads, and it asks first (D28). | Rule 2: a typo or a copied settings file must not send chats to another machine; the owner can still choose to use a machine of their own. Downloads are large and need the owner's OK (rule 5). |
| D27 | UI (P7, Q1 answered): a local web page, `chatsim ui`. Python's `http.server` listens on 127.0.0.1 only and serves one HTML file that loads nothing from the internet. Every API call must carry a random token that exists only in the address opened at start (after `#`, a part the browser never sends); requests with another Host or a foreign Origin are refused; strict Content-Security-Policy; chat text is put on the page with `textContent` only; conversations live in memory and are gone when the program stops. The terminal `chat` stays. | The owner asked for the best option. A web page needs no package (PySide6 would be LGPL, D9), works the same on Windows and Linux, and every browser handles Chinese input (IME) and fonts well. The token and the Host/Origin checks stop other web pages open in the same browser (and DNS-rebinding tricks) from reading or driving the chats. |
| D28 | `chatsim setup` (`setup.bat` on Windows, `setup.sh` on Linux; since D44 `chatsim.bat setup`) prepares a PC after `git clone`: Python version; device, tier and free disk for the models; `.venv` with the pinned `requirements.txt`; Ollama (winget on Windows, installed for this user only; started if installed but not running); the tier's chat model and the embedding model (`ollama pull`); the git privacy hook and the noreply e-mail check; the tests. It asks before every change (`--yes` answers yes, `--check` changes nothing); `--model TAG` fixes this PC's chat model. It never uses administrator rights: on Linux it prints Ollama's install command instead of running it. `run_chatsim.py` and `chatsim.bat` use `.venv` by themselves when it exists. | Owner: one script that sets up every PC after downloading from GitHub, after checking the device (R3). `.venv` leaves the system Python unchanged and needs no administrator rights. Asking first follows rule 5 and the endpoint-protection rules on managed PCs; a blocked step stops with a note to ask IT instead of trying variants. |
| D29 | Packs (P6-1): one file = magic text, a header (format, scrypt n=2^17 r=8 p=1 with a random salt, AES-256-GCM nonce; not even the person id), then the AES-256-GCM encryption of a zip (manifest with a SHA-256 per file, `person.json`, `messages.jsonl`, `index.sqlite` if present). The header is authenticated too. The passphrase has at least 10 characters and is typed only at a hidden prompt (twice when packing). `pack` refuses git folders and company cloud folders (OneDrive for work or school, SharePoint) and replaces a file only with `--force`. `unpack` copies a new person or merges into a saved one through `Vault.add_import` (same redaction-profile and parser checks); the index is copied only if it was built with this PC's embedding model and no local index exists. Settings are not packed. | R4. `cryptography` is the standard, maintained Python package for this (Apache-2.0 OR BSD-3-Clause); the standard library has no safe cipher. scrypt makes each passphrase guess slow (about 0.8 s and 128 MB on this PC). Merging through `add_import` keeps the de-duplication rules (D7, D15). Settings describe one PC (R3). |
| D30 | Resource principle: normal use of the PC comes first. Chat: `cpu_threads` (0 = Ollama decides) limits the CPU threads Ollama uses for chatsim, `keep_alive` (default `10m`) says how long a model stays in memory after use (`0` frees it at once). Training (P5, designed in DESIGN section 7, not built): a separate background process at low priority with limits (GPU memory, CPU threads, batch size), checkpoints so it can be paused, stopped and resumed, an optional time window (e.g. at night), and a fixed base model per adapter. | Owner: training must not disturb normal computer use; run it in the background or with a fixed model, with adjustable resource use. A model on the CPU uses every core while it writes; fewer threads keep the PC responsive at the cost of slower replies. Checkpoints make stopping cheap. |
| D31 | Embedding model: the default stays `qwen3-embedding:0.6b` (in `config/tiers.json`, the same on every PC, D3); `bge-m3` is the alternative (`chatsim settings embedding_model bge-m3`, then `index PERSON --rebuild`). Test on invented paraphrases (2026-12-31), right example ranked first: one-line queries word overlap 20%, qwen3-embedding 83%, bge-m3 93%; two-turn queries (what `index` uses) 55%, 100%, 95%. Indexing about 300 invented exchanges on this CPU: 37 s and 29 s. | Both are far better than word overlap. Between them it is close: qwen3-embedding is half the size (0.6 GB instead of 1.2 GB) and best on the two-turn queries the program actually sends. The real choice is made on the real chat (`index`, `eval-generate`, `eval-style`, `blind-test`) by the owner (rule 1). |
| D32 | Desktop window (P7): `chatsim gui`, opened by double-clicking `chatsim-gui.bat` (since D44 `chatsim.bat`; it starts `pythonw`, so no console window stays open). Tkinter, part of Python. Everything in one window: people, import (choose file, which name is me, person id, a check against the saved people), the example index, the chat, models (D34), settings on two tabs, packs. The logic is in `app.Core`, without window code, and is tested with the stub Ollama; `gui.py` only shows results. Slow work runs in background threads that hand results to the main thread through a queue; Tk objects are touched and freed by the main thread only (the window objects stay referenced until the program ends). An error at start shows in a message box, because a double-clicked program has no console. The web page and the terminal chat stay. | The owner found the web page not easy to use (a terminal must stay open, an address with a token) and asked for something to start directly. Tkinter needs no package and meets the need, so the LGPL PySide6 is not needed (rule 4, and the employer's rule to prefer a permissive option). It works the same on Windows and Linux and shows Chinese with the system fonts. Python stops with "Tcl_AsyncDelete" if a background thread frees the last reference to a Tk window (seen in the tests). |
| D33 | `chatsim uninstall` (`uninstall.bat`, `uninstall.sh`; since D44 `chatsim.bat uninstall`) removes what `setup` installed and asks before each removal (`--check` lists only, `--yes` answers yes): the models chatsim uses (tier models, the embedding models, this PC's chosen ones), removed through Ollama; other models are kept and listed. Then `.venv`. Ollama itself only with `--ollama` (winget on Windows; on Linux it prints the official removal steps, which need administrator rights). The saved people and this PC's settings only with `--data`, after typing DELETE (or `--yes --data`); the vault folder and anything else in it stay. The code folder stays. The .bat runs with the system Python (`CHATSIM_NO_VENV=1`), because a program running from `.venv` cannot delete it. | The owner asked for a way to remove the packages again. Removing only chatsim's own things keeps other programs that use Ollama or its models working. Private data gets a stronger confirmation than a y/N because it cannot be restored without a pack. |
| D34 | Models can be changed while the program runs. Window: the Model box (this run only) and the Models dialog (installed and suggested models with size, "fits this PC", measured tokens per second and a note; Use now, Make default, Download, Remove, Free memory). Terminal `chat`: `/model [TAG]`, `/models`, `/examples [N]`. A switch applies from the next reply on, keeps the conversation and frees the old model's memory; "Make default" saves `chat_model` (or `embedding_model`) in `settings.json`. A download starts only after a question that shows its size. Closing the window frees the memory of chatsim's models at once (unless `keep_alive` is `-1`), never models of other programs, all at the same time (a big model takes over a second). | The owner wants to trade speed for quality without restarting. The measured speed shows what a model really does on this PC; keeping the conversation lets the owner compare models with "Another reply". The memory of the old model is not needed any more (D30: normal use of the PC comes first). |
| D35 | Fine-tuning toolchain (P5-1, decided on paper): TRL + PEFT + transformers + bitsandbytes on PyTorch, in a separate environment `.venv-train` that only the training PC gets (`chatsim setup --train`, after asking). QLoRA by default, plain LoRA when the GPU has room. The starting recipe, the pins and the three ways to serve the result with Ollama (adapter line, GGUF adapter, merged model) are in `docs/TRAINING.md`. Training runs offline (`HF_HUB_OFFLINE`, no telemetry, `report_to="none"`) and keeps every copy of chat text inside the vault. | Every part is permissive (read from the wheel metadata of the exact versions), except `tqdm` (MPL-2.0 AND MIT, allowed by the owner, Q11), and runs on Windows directly; TRL reads the records that `export-finetune` already writes, so the wrapper stays thin. Unsloth needs an AGPL-3.0 helper (rule 4) and LLaMA-Factory adds a UI and many packages that chatsim does not need. A separate environment keeps the app's `.venv` small and free of training code, and PCs that do not train never install it. Ollama advises adapters that are not QLoRA for its `ADAPTER` line, so the smoke test on the training PC decides how a version is served. |
| D36 | One person, one kind of export (P8-1): a person saved from a LINE PC export takes no LINE phone export, and the other way round; `import` explains this and suggests importing the phone export as a new person (`--person NEW_ID`), comparing with `stats`, and removing the PC one when the phone one is complete (`docs/LINE_PHONE_FORMAT.md`). | The store already refuses another parser (D15). The two apps write placeholders, calls and notices differently (`Stickers` against `[貼圖]`), so the same message would get two keys and be stored twice. A shared form for both importers is not worth it: the phone export is usually the longer one, so it can replace the PC one. |
| D37 | Group chats (P8-4): a saved chat with `"kind": "group"`; `import --group` (id from `--person` or the header). One member is simulated at a time (`--as`, the member box, the web page's list; default the member who wrote most). Members are numbered in the saved order; numbers, never names, go into files, stats, logs and the index (`m<N>` in its role column); names appear only in prompts, the chat and `members`. In prompts, datasets and the live conversation every line of the others starts with the writer's name; a group has its own system prompts. New members of a later export are added at the end. Chats between two people are unchanged, and so are their indexes. | The owner asked for group chats (2027-01-01) without choosing between one member and the whole group; one member was the roadmap's default and fits the existing roles. The model needs to know who said what in a group, and the names in the text ("小華你呢") only make sense with names as labels. Numbers keep names out of what agents may read (D11) and out of the index file. Leaving the two-person format alone avoids rebuilding the owner's indexes. |
| D38 | Warm-up (setting `preload`, default true): when a conversation opens (window, web page, terminal `chat`) and after a model switch, chatsim loads the models in the background while the owner types: the embedding model when the examples are found by meaning, then the chat model with a request that holds only the system prompt and writes one token, with the reply's options. A reply asked for meanwhile waits for the warm-up. A model already in memory is left alone; nothing is loaded when `keep_alive` is `0` or `preload` is false. | Without a GPU, loading the model is most of the first reply: 23.3 s without and 6.5 s with the warm-up when the owner typed for 20 s (invented data, qwen3:8b on this PC's CPU, DESIGN section 6). The reply's options avoid a second load (another `num_thread` reloads the model), and the system prompt starts every prompt of the role, so Ollama keeps what it read. Waiting keeps two requests from sharing the CPU. The setting lets the owner keep the memory free until the first message (D30). |
| D39 | `index` saves each batch as soon as it is embedded: the newest replies of the simulated side first, the owner's (`me`) last. A stopped build (the window asks before closing; Ctrl+C; Ollama gone) keeps its work, and the next `index` goes on from there. | Embedding runs at about 5-9 texts per second on this PC's CPU (batch size and thread count made no difference), so a long chat takes about an hour; before, everything was written at the end and a stop lost it all. The newest replies are the most useful examples, and "simulate them" is the core mode (D1). |
| D40 | Context lines after the system prompt, the same at chat time and in the datasets: the date and time (setting `time_in_prompt`, default true; fixed with the examples when they are kept per conversation; evaluation uses the held-out reply's time, datasets each reply's time) and the owner's note about the chat (`chatsim note`, Person > Note about this person…; `person.json` `"note"`, at most 500 characters; travels in packs; a pack merge takes it only when this PC has none). "Another reply" uses the temperature + 0.2 (at most 1.5). | The three small ideas of DESIGN section 6, built when the owner asked for everything that remains. Replies should fit the time of day and the relationship; the owner knows things the chat does not show. The time is fixed with the examples so that Ollama's prompt cache keeps working without a GPU (D24), and it goes after the system prompt so that the warm-up's prefix stays valid (D38). Datasets carry the same lines because a fine-tuned model must see the prompt it was trained with (D22). A slightly higher temperature makes a second answer differ more from the first. |
| D41 | Telegram and WhatsApp importers (P8-3): Telegram Desktop's JSON export of one chat (`result.json`; a whole-account export is refused with advice) and WhatsApp's text export (Android and iPhone, English phone settings). Both follow the LINE rules: notices, service lines and forwarded or deleted messages are skipped and counted by type; non-text content keeps a kind (photo, sticker, video, call, file); a caption becomes a text message after its media. WhatsApp's date order (day or month first) is decided from the file (a number above 12, else the order in which the dates go forward); when both orders fit, `import` stops until `--date-order dmy|mdy` (the window asks), and the order is recorded with the import. The iPhone's invisible mark (U+200E) tells lines WhatsApp wrote from typed ones. A zip file is refused with advice to unzip it. | The roadmap's plan for P8-3. Built from the layouts the apps are known to write, without an export from the owner, so the first real export of each is checked with `sniff` and `import --dry-run`. Asking for the date order follows D16: a wrong guess would put every message on a wrong date, which spoils the time split and the de-duplication key. A caption is typed text, and LINE exports show text and photos as separate messages, so the person's words are kept the same way. |
| D42 | Ask the chat (P8-5): `chatsim ask PERSON "QUESTION"` and Person > Ask about this chat… The question is compared with every two turns in a row of the chat; the best three matches are widened to the conversation around them (4 turns before and after, one session, never overlapping) and the chat model answers from those parts only, names their date, and says when they do not hold the answer; the parts are shown with the answer. By meaning, it reads the vectors of the example index (each stands for the two turns before a reply), plus 0.3 x shared words for exact names and places; without a usable index, shared words alone, leaving question words out and dropping matches below 35% of the best. Temperature 0.3, at most 400 tokens; nothing is saved. Person > Statistics… shows `chatsim stats` in the window, which now also counts messages per hour (busiest hours). | The roadmap's plan for P8-5 and R1's "ask questions about a chat". Reusing the index costs no second build, which takes long without a GPU (D39), and two-turn passages match a question better than long windows, while the model still reads the whole conversation around them. Showing the parts lets the owner check the answer. Checked with qwen3:8b on this CPU on an invented chat: the answers named the right date, and a question the chat cannot answer got "找不到" (not found). |
| D43 | The web page does what the window does except models and packs (2027-01-01): Import a chat…, Settings…, and ⋯ next to a person (ask, statistics, note, example index, remove), all through `app.Core`, the window's code. The page sends the export file's bytes (at most 200 MB); the server keeps at most two such files in memory until they are saved and never writes them to disk. One import, index build or removal at a time; a second one is refused as busy. The index build streams its progress, and closing the page stops it (the page asks first; the work is kept, D39). After a change the open conversation is rebuilt with what was said kept. A removal asks in the page, and the request must repeat the id. Settings are saved in one write after every value was checked (`settings.set_values`), so the Ollama address and `allow_remote_ollama` can change together, and a tier that is not in `config/tiers.json` is refused. A saved chat whose id is not made from its name shows the id in brackets, in the window too. | The last open P7 item: the page had no import, settings or remove. One code path keeps both front ends the same and tested. A browser cannot give a file's path, so it sends the bytes; keeping them only in memory follows D6 (the raw export is never copied into the vault). One job at a time keeps two imports from writing the same person at once and a removal from deleting files that an index build is writing. Found while building this: the window wrote the settings one by one, so the address was checked before its OK was saved and the save failed halfway; a wrong tier in `settings.json` stops every command; and two saved chats with the same name (D36 advises this for a phone export) looked the same in the list and in the remove question. |
| D44 | One launcher (2027-01-01): `chatsim.bat` is the only script on Windows, `run_chatsim.py` the only one everywhere. Double-click `chatsim.bat` = the window (`pythonw`, no console stays open); an export dropped onto it (a first argument with a `\` that names an existing file) = the window with that file in the import; `chatsim.bat setup`, `chatsim.bat uninstall` and every other command in a terminal. `chatsim.bat` always starts this PC's Python; `run_chatsim.py` switches to `.venv` when its Python is there, never for `uninstall`. `setup.bat`, `setup.sh`, `uninstall.bat`, `uninstall.sh` and `chatsim-gui.bat` are gone; Linux uses `python3 run_chatsim.py`. | The owner asked for one entry point instead of six scripts. The choice of Python now lives in one tested place (`run_chatsim.venv_python`) instead of in each batch file, so a missing or half-deleted `.venv` falls back to this PC's Python the same way for every command. Setup and uninstall ask questions and print a summary, so they belong in a terminal; the window is what a double-click should open. Lost: the double-click on `setup.bat` and its pause at the end. |
| D45 | Pause and resume of the example index (2027-01-01): a Pause button next to the progress bar (window and web page) stops the build after its current batch (`build(stop=...)`). While a build has work left, the index's `meta` table holds `pending`, written with every batch and removed at the end, so a build that was paused, closed or cut off by turning off the PC is known after a restart ("62% built" in the person list). When the window or the page opens, the setting `resume_index` decides: `ask` (default), `auto` (go on by itself, one person after another) or `off`. Several unfinished people go on one after another; Pause stops the queue too. | The owner wants to turn off the PC during a long build and go on after reopening. D39 already kept the work, but nothing told the owner that a build was unfinished, and stopping needed closing the window. A mark inside the index file needs no extra file, travels with the index, and is exact even after a hard power-off, because it is committed together with each batch. Asking by default follows D30 (normal use of the PC comes first): the owner may have opened chatsim for something else. |

## 10. Open questions for the owner

* **Q1 UI**: answered 2026-12-31 ("whichever is best"): a local web page, D27. The owner found it not easy to use (2027-01-01): a desktop window was added, D32.
* **Q2 Phone export**: moved to a later phase by the owner (2026-12-31). A sample came on 2027-01-01 (Traditional Chinese interface; format in `docs/LINE_PHONE_FORMAT.md`).
  Still wanted, with names and text changed: the cases listed at the end of that file (several-line message, photo, file, voice, calls, unsent, 12-hour time, English interface),
  and the first lines and a few notices of a group chat, from the phone and from the PC (D37: group notices are not confirmed yet).
* **Q3 Fine-tune hardware**: which PC will train, and how much VRAM does its NVIDIA GPU have? (`chatsim.bat setup --check` on each PC prints it.) Training stays local (rule 2: no GPU rental, the chats would leave the PC).
  P5 waits for this answer. The development PC has no NVIDIA GPU, so it cannot train in a useful time. The resource principle for training is decided (D30).
* **Q4 Reply style**: answered 2026-12-31 (defaults kept): 1-3 short bubbles, at most 5 shown. The settings in DESIGN section 6 change the behaviour further.
* **Q5 Language**: answered 2026-12-31 (default kept): a Traditional Chinese prompt for Traditional Chinese chats, otherwise an English one that answers in the conversation's language.
* **Q6 Stickers and photos**: answered 2026-12-31 (default kept): a reply may contain `[sticker]` or `[photo]` placeholders when the person uses them.
* **Q7 Agents and real data**: may AI agents (like Claude, whose model runs in the cloud) run `chatsim` on your real exports or vault? Everything an agent reads (names, counts, any text it prints) goes to the agent's cloud model.
  The program itself, and later the training, use the data only on your PC; this question is only about what an agent may see. Suggested: agents use invented data; you run real-data commands yourself and share only what you choose.
  Update 2026-12-31: the owner attached the real export once so the agent could run the format check; the owner asked what this question means (explained in the session); still open.
  `chat`, `ui`, `blind-test` and `eval-generate` show or write chat text, so they are for the owner in any case.
* **Q8 Git remote**: answered 2026-12-31, see D17.
* **Q9 Embedding model download (P4-4)**: answered 2026-12-31 (the owner allowed what the project needs): both models were downloaded and compared on invented data (D31).
  The final choice on the real chat is the owner's run of `index`, `eval-generate`, `eval-style` and `blind-test`.
* **Q10 Pack encryption (P6-1)**: answered 2026-12-31: `cryptography` in `.venv` (D29).
* **Q11 tqdm for training (P5)**: answered 2027-01-01: yes ("if it is free to use"). `transformers` and `huggingface_hub` need `tqdm` (progress bars),
  which is MPL-2.0 AND MIT: free to use. MPL-2.0's duties apply only to changed copies of its files that are passed on to others; chatsim uses it
  unchanged, only in `.venv-train` on the training PC, and passes nothing on (`docs/TRAINING.md` section 3).

## 11. Handoff protocol

1. Read this file, then `docs/DESIGN.md` and the task in `docs/ROADMAP.md`.
2. Claim the task in the status board. Work in small steps; run the tests often.
3. Before you stop: tests green; status board, decision log, handoff log updated; open questions added; no private data in the repo.
4. If you must stop in the middle, write down exactly where you are in the handoff log (files touched, what works, what does not).

## 12. Handoff log (newest first)

* **2027-01-01, Claude (sixth session, part 9): `.venv` again; pause and resume of the index (D45); front ends as a future plan.**
  * With the owner's OK: the broken `.venv` was deleted and `chatsim.bat setup --yes --skip-tests` made it again (`cryptography` 51.0.1,
    `cffi` 2.1.1, `pycparser` 3.12 from `requirements.txt`); the 10 pack tests pass in `.venv`. The owner's open window kept running meanwhile
    (it ran on the system Python).
  * D45: Pause button (window and web page, `/api/index/pause`), the `pending` mark in `index.sqlite`, "N% built" in the person lists and
    `chatsim persons`, the resume offer at start (setting `resume_index`). Tests: `tests/test_resume.py` (6) and two window tests.
  * The owner asked whether training and fine-tuning differ: they are the same step (P5); the example index is not training (FAQ).
  * P8-7 (ROADMAP): more front ends, e.g. Qt, as a future plan; not for speed.
  * Discussed, not built yet: a Setup checklist in the window (install and remove Ollama, the models and the packs package from the window);
    open points are in the owner's answer of this session (removing `.venv` while the window runs from it, Ollama used by other programs).

* **2027-01-01, Claude (sixth session, part 8): one launcher (D44).**
  * The owner asked for one entry point. `chatsim.bat` does everything on Windows (double-click: window; drop a file: window + import;
    `setup`, `uninstall`, any command); `setup.bat`, `setup.sh`, `uninstall.bat`, `uninstall.sh` and `chatsim-gui.bat` are removed.
    `run_chatsim.venv_python` decides whether a command runs in `.venv` (never `uninstall`); `tests/test_launcher.py` (5) covers it and checks
    that `chatsim.bat` is the only batch file and keeps CRLF. Docs, messages in the code and the help text now name `chatsim.bat`.
  * The owner asked whether `.venv` is part of the code: no. It is a local, git-ignored folder that `chatsim setup` fills with the optional packages
    (today `cryptography`, for packs). Without it, or without its `python.exe`, everything runs with this PC's Python except packs.
  * By hand: `chatsim.bat --help`, `setup --check`, `uninstall --check`; a file path as the argument opened the window (stopped again);
    a path that does not exist is treated as a command and refused by argparse.

* **2027-01-01, Claude (sixth session, part 7): speed check on a long chat.**
  * Timed every local step on an invented chat of 14,606 messages (stub Ollama; numbers in DESIGN section 6, "Where the time goes"): all under
    half a second except `ask` by meaning (1.2 s), which is small next to the model's answer (6-17 s). No caching added: not worth the code.
  * The search by meaning turns the query's vector into Python floats once (`index.query_vector`, used by the example search and by `ask`):
    0.27 s instead of 0.31 s for 12,000 vectors of 1024 numbers (best of three runs), the same scores (test in `tests/test_retrieve_index.py`).
  * Not done: `numpy` (it needs the owner's OK and a check of the licenses of the libraries its wheel bundles, rule 4); the gain would matter only on
    a GPU PC with tens of thousands of replies, where examples are picked for every message.
  * Small idea from the fourth session, done: drop an export onto `chatsim-gui.bat` (or its shortcut) and the window opens with it in the import
    (`chatsim gui FILE`; tests in `tests/test_gui.py`). Dropping onto the open window needs tkdnd (not part of Python): not offered.

* **2027-01-01, Claude (sixth session, part 6): the web page catches up with the window (D43).**
  * `webui.py` runs on `app.Core` now. New on the page: Import a chat… (the file's bytes are sent; the window's steps, with the full names, the
    date order and the D20 question), Settings… (two groups, like the window's tabs), and ⋯ next to a person: ask (D42), statistics, note (D40),
    example index (progress in the left column; the page asks before it closes during a build) and remove. Model downloads and packs stay in the
    window and the terminal. Endpoints: DESIGN section 15.
  * Shared with the window: `importing.read_export`, `sniff_file` and `prepare_import` take a path or bytes; `FORMAT_NAMES` moved to `importing.py`,
    the settings groups and choices to `app.py`; `settings.set_values` saves a form in one write.
  * Fixed on the way: the window could not save the Ollama address and `allow_remote_ollama` in one go (the keys before the address were written
    anyway); a tier name not in `config/tiers.json` could be saved and then stopped every command; two saved chats with the same name looked the same
    in the list and in the remove question (`app.person_label` adds the id).
  * Tests: 8 new in `tests/test_webui.py`, 1 in `test_app.py`, 1 in `test_hw_settings.py`; 397 tests green with the system Python (10 pack tests skipped).
  * By hand: headless Edge, driven through its debugging protocol by a scratch script (not in the repository), against a scratch vault with invented
    chats and the stub Ollama: chat; import of a WhatsApp file whose dates fit both orders (the page asked; the D36 refusal showed for the saved
    LINE person's id; saved under another id); the index build that follows; ask, statistics, note; a wrong and a right setting (the next reply used
    it); removing the right one of two people with the same name. No script errors and no Content-Security-Policy reports; the only console lines
    were the two refused requests.

* **2027-01-01, Claude (sixth session, part 5): ask the chat, statistics in the window (P8-5, D42).**
  * `ask.py`, `chatsim ask PERSON ["QUESTION"]` (a loop without a question; `--show` prints the parts), Person > Ask about this
    chat… and Person > Statistics… in the window (`AskDialog`, `StatsDialog`, `Core.ask`, `Core.stats_text`); stats count
    messages per hour (`per_hour`, "busiest hours"). DESIGN section 20 explains the search.
  * Found by hand and fixed before the commit: word search picked parts that only shared question words (什麼); question
    words are now left out of the word search, and matches far weaker than the best are dropped.
  * Tests: `tests/test_ask.py` (9) and a window test; 387 tests green with the system Python (10 pack tests skipped).
  * By hand, invented trip chat in a scratch vault, real Ollama, qwen3:8b on the CPU: by words and by meaning (index of 82
    passages in 14 s), each answer named 2026-03-20; "她喜歡什麼顏色？" got "找不到". With the model loaded an answer took
    6-17 s; the first one 30 s (12 s loading).

* **2027-01-01, Claude (sixth session, part 4): Telegram and WhatsApp importers (P8-3, D41).**
  * `importers/telegram_json.py` (Telegram Desktop, one chat's `result.json`) and `importers/whatsapp_txt.py` (Android and iPhone layouts,
    English settings); the formats, with invented examples, are in `docs/TELEGRAM_FORMAT.md` and `docs/WHATSAPP_FORMAT.md`.
  * Contract: `parse(text, names, date_order)` (the LINE importers ignore `date_order`); `ParseResult.date_order` and
    `uncertain_date_order`; `sniff`/`import --date-order dmy|mdy`; in the window two buttons appear when a file fits both orders;
    `read_export` refuses a zip file with advice; the order is recorded in `person.json` (`imports[].date_order`).
  * Tests: `tests/test_telegram.py` and `tests/test_whatsapp.py` (46) and a window test; 377 tests green with the system Python
    (10 pack tests skipped). By hand: `sniff`, `import` and `import --group --dry-run` on the invented samples (counts and names only).
  * Not known yet: real exports. The owner checks one of each with `sniff` and `import --dry-run`. A WhatsApp phone set to Chinese writes
    another layout: a short sample with names and text changed is needed (like P8-2).

* **2027-01-01, Claude (sixth session, part 3): date and time, the owner's note, Another reply (D40).**
  The three small ideas of DESIGN section 6, built as part of "everything that remains":
  * The date and time follow the system prompt (setting `time_in_prompt`, default true). Without a GPU they are fixed with the examples for the
    whole conversation, so Ollama's prompt cache keeps working; evaluation (`eval-generate`, `blind-test`) uses the held-out reply's time.
  * The owner's note about a chat: `chatsim note PERSON "TEXT"`, in the window Person > Note about this person…; at most 500 characters,
    stored in `person.json`; packs carry it, and a merge keeps this PC's note.
  * "Another reply" and `/regen` use the temperature + 0.2 (at most 1.5).
  * Datasets get the same lines in every record (`prompts.context_lines`); `.meta.json` says which (`"prompt"`). Before training (P5),
    export again after changing `time_in_prompt` or the note.
  * Tests: `tests/test_prompt_extras.py` (12) and window, web page and pack tests; 330 tests green with the system Python (10 pack tests skipped:
    no `cryptography` there; the new pack test runs in `.venv`).
  * By hand, invented chat in a scratch vault, real Ollama, qwen3:8b on the CPU, with a note and the time line: the first reply's prompt
    (314 tokens) took 7.2 s after the background load; the next messages 1.1 s and 1.4 s, so the prompt cache still works; "Another reply"
    gave a different answer.

* **2027-01-01, Claude (sixth session, part 2): speed (D38, D39).**
  The owner asked to do what remains, performance included, and to record it. Measured first (invented data in a scratch vault, the real
  Ollama, qwen3:8b on this PC's 4-core CPU; the numbers are in DESIGN section 6):
  * Loading the model was 13 of the 23 s of the first reply. Now the models load in the background when a conversation opens (D38,
    setting `preload`): 6.5 s for the first reply after 20 s of typing. Window, web page and terminal `chat` use `Simulator.start_warm_up`;
    a model switch loads the new model the same way.
  * Indexing runs at 5-9 texts per second here (batch size and threads made no difference), and a stopped build used to lose everything.
    Now each batch is saved, newest replies first (D39); the window asks before closing during a build; `index` reports the saved part on Ctrl+C.
  * Smaller: a search reads only its role's vectors; `Person` works out the sessions once (180 ms to 20 ms per extra role or member).
  * Found and fixed: the window took the note "word overlap; no embedding index yet" for the index (it tested for the word "embedding"),
    so it said "found by meaning" without an index; `runtime.uses_index` decides it now. A weak test had hidden it.
  * Not done: `numpy` for the search (about 0.5 s per search for 12,000 replies in pure Python): needs the owner's OK and a license check (ROADMAP P4).
  * Tests: `tests/test_speed.py` (12) and new window, web page and CLI tests; 316 tests green (9 pack tests skipped with the system Python).
    The stub's `chat_bodies()` leaves warm-ups out; `warmup_bodies()` lists them.

* **2027-01-01, Claude (sixth session): group chats (P8-4).**
  The owner answered: `tqdm` is allowed (Q11), group chats are wanted, and the documents must let another agent take over.
  * Group chats (D37, DESIGN section 18): `import --group`, `members`, `--as` on the commands that simulate someone, a member box in the window and
    a member list on the web page. Code: `dataset.Person` (members, `choose`, speaker keys, labels, `exchanges`), group prompts in `prompts.py`,
    labelled lines in `simulate.build_messages` and `dataset.to_chat`, member keys in the index, `stats` by member number, `store`/`importing` `kind`.
    Chats between two people and their indexes are unchanged (checked: same ids, same labels in the index meta).
  * Tests: `tests/test_groups.py` (20) and a window test; 299 tests green with the system Python (9 pack tests skipped: no `cryptography` there).
  * By hand, invented group in a scratch vault, real Ollama: `sniff`, `import --group`, `stats` (member numbers only), `index` (73 exchanges in 12 s with
    qwen3-embedding:0.6b), `chat --as` with qwen3:8b on the CPU: first reply 27 s (14 s loading), the next 2.8 s, in the member's own invented words.
  * Not known yet: how group notices look in real exports (Q2).

* **2027-01-01, Claude (fifth session): P5-1 drafted; P8 detailed; P8-1 built.**
  The owner asked what is left, then to finish everything.
  * P8-1 LINE phone importer (`importers/line_phone.py`, parser `line_phone-v1`), built from the owner's sample: `ParseResult.partner` and
    `Sniff.suggested_me` (sniff prints the likely `--me`, the window preselects it), the D36 message in `Vault._check_compatible`.
    New `tests/test_line_phone.py` and two invented samples in `tests/samples.py`; 278 tests green (9 pack tests skipped with the system Python).
    `sniff` and `import --dry-run` checked by hand on the invented sample in a scratch vault.

  Documents:
  * `docs/TRAINING.md` (P5-1, D35): toolchain TRL + PEFT, pins with licenses read from the wheel metadata of the exact versions, the recipe, privacy
    during training, resource control, three ways to serve with Ollama, a smoke test, a checklist for the training PC. New question Q11 (`tqdm`, MPL-2.0).
  * `docs/LINE_PHONE_FORMAT.md` (P8-1): the LINE phone format, from a short sample the owner gave (the doc's examples are invented; no name or
    text from the sample is in the repository), and D36 (one person, one kind of export).
  * `docs/ROADMAP.md`: details for P8-1 (LINE phone), P8-3 (Telegram, WhatsApp), P8-4 (groups) and P8-5 (ask the chat).
  * DESIGN sections 7 and 13 point to TRAINING.md; `.gitignore` ignores `.venv-*/`; the README points to the plan.

  Next, in order: P8-4 groups (the owner asked for them, 2027-01-01), P8-3 and P8-5, the small ideas (DESIGN section 6), and import and settings
  on the web page. P5-2 to P5-5 after Q3, on the training PC (Q11 answered: `tqdm` allowed); P8-2 needs a sample; P8-6 needs Linux or WSL.

* **2027-01-01, Claude (fourth session): desktop window, uninstall, changing models while running.**
  The owner asked for (1) an easier UI that starts directly, (2) a way to remove the installed packages, (3) changing the model while the program runs.
  Done:
  * Desktop window `chatsim gui` / `chatsim-gui.bat` (D32): import, index, chat, models, settings, packs, help. Logic in `app.py` (`Core`), window in `gui.py`.
  * `chatsim uninstall` / `uninstall.bat` / `uninstall.sh` (D33). `setup.bat` and `uninstall.bat` now keep their window open at the end after a double-click.
  * Model management (D34): `catalog.py`, the client's `model_details`/`loaded_models`/`pull`/`delete`/`unload`, `/model`, `/models`, `/examples` in `chat`.
  * `importing.py`: the import steps moved out of `cli.py`, so the CLI and the window share them (the CLI prints the same lines as before).

  258 tests, green with the system Python (9 pack tests skipped) and in `.venv`. New: `test_models.py`, `test_app.py`, `test_uninstall.py`, `test_gui.py`.
  The window tests drive the real window, hidden, with the stub Ollama; they are skipped where Tk cannot open a window.
  Found by reading the code before the first run and by the tests, all fixed:
  * a background error was lost (Python deletes the `except` variable before the queued callback runs);
  * the crash "Tcl_AsyncDelete" when a background thread freed the last reference to a window (D32);
  * the model box split a single model name into letters;
  * closing the window would also have unloaded other programs' models, and the second model was not unloaded in time;
  * an index finished while the conversation was opening (right after an import) was not used;
  * on a PC with an NVIDIA GPU, the GPU check (`nvidia-smi`) would have flashed a console window when the window starts;
  * flaky tests, found by running the whole suite 10 times: closed dialogs were left to Python's cycle collector, which later ran in a test
    server's thread, where each Tk variable waits one second for a main loop and then fails. A server missed its 10 s timeout, and the error text
    landed in another test's output. Now the tests free them in the main thread, and so does the window when it closes (DESIGN section 16);
  * the web page answered "request too large" without reading the request, so Windows sometimes reset the connection and the browser saw a broken
    connection instead of the answer (37 of 400 tries, now 0). This was older code; only the test happened to show it.

  Measured on invented data with the real Ollama (the sample chat in a scratch vault; a script drove the real window):
  * window ready in 0.7 s; index built in the window;
  * first reply 38 s (loading qwen3:8b on the CPU); after switching to qwen2.5:7b, "Another reply" took 29 s (loading); the next reply 2.0 s;
  * closing freed the memory of the models chatsim used;
  * `chatsim-gui.bat` opened the window with `pythonw` (no console), and it closed normally.

  `uninstall.bat --check` on this PC: it would remove `qwen3:8b`, `qwen3-embedding:0.6b`, `bge-m3` and `.venv` (25 MB) and keep `qwen2.5:7b`. Nothing was removed.
  Agents: this agent shell sets `NoDefaultCurrentDirectoryInExePath=1`, so cmd needs `.\setup.bat` there; a double-click or a normal console is not affected.

  Not done / next: P5 waits for Q3. The web page still has no import or settings (the window has them).
  The owner's first use: double-click `chatsim-gui.bat`, then Import chat…, Build index (offered after the import), and chat.
  Ideas not done: a desktop shortcut with an icon; dropping the export file onto the window.

* **2026-12-31, Claude (third session, part 2): setup script, packs, web page, resource settings, embedding test.**
  The owner answered the open questions. They allowed installing what the project needs (rule 5 amended: only through `chatsim setup`, which asks first) and wanted "the best" UI (web page, D27).
  They moved the phone export to a later phase (Q2) and kept the defaults for Q4-Q6. Q3 (which PC trains) and Q7 (may agents see real data) stay open.
  Done:
  * `chatsim setup` with `setup.bat`/`setup.sh` and `chatsim.bat`; `run_chatsim.py` uses `.venv` (D28).
  * Packs: `pack`/`unpack` (D29). Web page: `ui` (D27).
  * Resource settings `cpu_threads`/`keep_alive`, and the training resource principle (D30, DESIGN section 7).
  * Download sizes per tier in `config/tiers.json`, for setup's disk check.
  * `simulate.Conversation`, shared by `chat` and `ui`, and `runtime.make_simulator`.

  212 tests, green with the system Python (the pack tests are skipped there) and in `.venv` (they run there).
  This PC: `setup --yes` created `.venv` and installed `cryptography` 51.0.1 with `cffi` 2.1.1 and `pycparser` 3.12; every other check was already fine (8 ok, 1 done).
  With the owner's OK, `ollama pull` downloaded `qwen3-embedding:0.6b` (0.6 GB) and `bge-m3` (1.2 GB); licenses are in the register.
  Measured on invented data (a scratch vault, the real Ollama, qwen3:8b on the CPU):
  * The web page's first reply took about 31 s (model load 18 s plus prompt 12 s); the next one 2.3 s.
  * Checked in headless Edge: the status line, the person list, and the token gone from the address bar.
  * Embedding comparison and indexing speed: D31, DESIGN section 6. A pack key (scrypt) takes about 0.8 s.

  Not done / next: P5 waits for Q3; `setup.bat --check` on each PC prints its GPU.
  The owner's first real use: `setup.bat`, then `chatsim.bat import FILE --me "NAME"`, `chatsim.bat index PERSON`, `chatsim.bat ui`. After that, `eval-generate`, `eval-style` and `blind-test` judge the simulation and the embedding model (D31).
  Ideas not done (DESIGN section 6):
  * a per-person note ("about this person") added to the prompt;
  * the current date and time in the prompt, so replies fit the time of day;
  * a slightly higher temperature for "Another reply" / `/regen`.

* **2026-12-31, Claude (third session): first push; P1 follow-ups, P2, P3, P4, P6-2, P6-3.**
  Git: the owner kept the repository public and chose to hide the e-mail, so the two earlier commits were remade with the noreply address (D17) and pushed;
  the later commits were pushed after a privacy check of every diff (no names, quotes, numbers or statistics from the real chat).
  Done: P1-F1 to P1-F3 (D18-D20, parser `line_pc-v3`, redaction `standard-v2`); P2 (D21-D23); P3: `settings.py`, `hw.py`, `llm.py`, `simulate.py`,
  `runtime.py`, `doctor`, `chat`; P4: `retrieve.py` (word overlap), `index.py` (embeddings), `eval-generate`, `blind-test` (D24-D26); P6-2 settings; P6-3 `docs/NEW_PC.md`.
  184 tests, all green; the tests use `tests/stub_ollama.py` (a fake Ollama server), so they need no Ollama and no network.
  Manual run (P3 acceptance), invented data only (the `synthetic_line_pc` chat from `tests/samples.py` in a scratch vault): Ollama 0.40.26, tier `m`,
  qwen3:8b on the CPU (16 GB RAM, no NVIDIA GPU), 6 examples by word overlap. First reply: about 14 s model load plus about 10 s to read the prompt (about 280 tokens);
  later messages 1.3-1.5 s with the examples kept per conversation (9-15 s when the examples changed every message, hence D24); `/regen` 0.1 s; replies of a few tokens in 0.3-2 s.
  Replies came back in Traditional Chinese; `think: false` returned no thinking text. `doctor` reported `qwen3-embedding:0.6b` as missing (exit 1), as expected.
  Late fixes from a self-review: hand-edited `settings.json` values are type-checked (a quoted `"false"` counted as true for `allow_remote_ollama`);
  a timeout or broken answer while reading a streamed reply is now a clear `OllamaError` and the chat goes on; a RAM limit counts within 0.5 GB (a 12 GB PC reports about 11.8 GB).
  No vault exists on this PC, so nothing had to be re-imported after the parser and redaction changes; the owner's first real import here uses v3/v2 directly.
  **Owner checks:** `sniff` the real export (the new "system lines skipped" counts should list only LINE notices), import it, run `doctor`, then `chat PERSON`.
  `eval-generate` + `eval-style` and `blind-test` show how close the simulation is; run them yourself (they show or write chat text, rule 1).
  Not done / next: P4-4 needs the embedding model download (Q9); P6-1 needs `cryptography` or `age` (Q10); P5 needs Q3; P7 needs Q1; P8-1 needs Q2.
  Small idea not done: `/regen` can return the same short reply (sampling at temperature 0.8); a slightly higher temperature for `/regen` would vary it.

* **2026-12-31, Claude (second session): real-export check, privacy clean-up, git remote.** The owner attached the real export, so the agent ran `sniff`,
  a `--dry-run` import and a count-only script on it (nothing saved; no message text printed or written anywhere). Result: detected as `line_pc`, two participants,
  no warnings, the same message count as in the first session. Every day line carries its full English weekday and the dates only go forward; the v1 and v2
  day-line rules read the file identically and no line inside a message starts with a date, so D14 changes nothing for this export and only guards later ones.
  The file has LF line endings and no header lines (LINE_PC_FORMAT said CRLF; corrected).
  Found: LINE event lines stored as if the person typed them (call durations, `<name> unsent a message.`, transfer, gift and announcement notices, file names): new follow-up P1-F3.
  Privacy check before the first commit: no names, quotes, phone or account numbers from the chat in any file or in the staged snapshot. But DESIGN section 12
  and LINE_PC_FORMAT held rounded statistics of the real chat (volume, share per side, reply delay, emoji habits), and rule 4 named the owner's employer.
  Both were removed from the working tree *and* from the staged snapshot before the first commit, so they never entered the git history; rule 1 now names statistics.
  Git: remote `origin` = GitHub `sc2liao/chat-reply-simulator` (D17, Q8 answered). The repository was public when checked, so the agent asked the owner before the first push;
  the owner kept it public and chose to hide the e-mail: both commits were remade with the GitHub noreply address before anything was pushed.
  Not done / next: P1-F1 to P1-F3 (small; best before the first real import), then the thin P3 suggested in the entry below.
* **2026-12-31, Claude (review session): P1 review, importer fixes, git.** Reviewed all code and docs: P1 matched its docs and its 80 tests were green.
  Probes with invented data found four problems, now fixed (89 tests, all green):
  (1) a line inside a message that starts with a date (e.g. `2026.12.30` + a Chinese phrase) was read as a day line: its text was lost and the following messages got the wrong date (D14);
  (2) an auto-detected name cut at a space ("Mary" of "Mary Ann") was saved with "Ann" at the start of every message; `import` now stops until `--names` is given (D16);
  (3) parser changes had no version guard; importers now have a `version`, `person.json` records `parser` (`line_pc-v2`) and the store refuses a mismatch (D15);
  (4) `validate_person_id` accepted a trailing newline.
  Put the code in a local git repository (branch `master`, no remote yet, Q8): the first commit is P1 as delivered (minus the real-chat statistics and the employer's name, see the entry above), the second is this change.
  Added `.gitattributes` (LF everywhere; this PC has `core.autocrlf=true`) and `.githooks/pre-commit` (runs the hygiene test; enable once per clone with `git config core.hooksPath .githooks`).
  This PC: Ollama 0.40.26 is running with `qwen3:8b` and `qwen2.5:7b` (`qwen3-embedding:0.6b` not pulled); 16 GB RAM, Intel integrated GPU, no NVIDIA, so tier `m` (`qwen3:8b`, on the CPU). No vault folder exists here.
  **Owner check needed:** run `sniff` once on the real LINE export: it should still detect `line_pc` with the same message count as in the first session,
  and the warning about lines that "start with a date" should be absent or report only a few lines. Many such lines would mean the real day lines differ from the observed format.
  (Done in the second session, see the entry above.)
  Not done / next: review follow-ups P1-F1 (same display name merges into an existing person) and P1-F2 (redaction false positives) in `docs/ROADMAP.md`, best before real chats are imported.
  Suggested next task: a thin P3 (Ollama client + chat REPL) with a few of the person's real replies from `clean.iter_exchanges` as prompt examples; without examples the model knows nothing about the person.
  Risks noted in DESIGN sections 6 and 13: prompt speed on CPU-only PCs, and whether Ollama's `ADAPTER` works with Qwen (check before building P5). New questions Q7 and Q8.
* **2026-12-30, Claude (first session): P1 done.** Built the importer, cleaner, vault, stats, CLI and 80 tests; wrote these docs.
  Verified on the owner's real export in a throw-away vault (since deleted): counts matched an independent first analysis (messages, kinds, turns, sessions, same-minute repeats);
  after redaction no links, 8+ digit runs, e-mail addresses or ID-like numbers were left; overlapping partial exports merged to exactly the full chat in either order.
  Gotchas found: the "empty bodies" in the first analysis were messages whose text starts on the next line (handled as normal messages);
  redaction collisions (two different links in one minute both become `<URL>`) raise the same-minute repeat count slightly, which is why `seq` is assigned after redaction;
  changing redaction rules later would create duplicates on re-import, hence the profile guard.
  Not done / next: P2 and P3 are free and independent. Nothing was tested against a real Ollama yet (none in the build environment).
  Questions Q1-Q6 above are open.
