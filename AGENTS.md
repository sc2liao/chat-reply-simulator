# AGENTS.md - start here

You are joining a personal project, **chatsim**: a program that reads a chat export with one person, saves that person,
and later simulates how they would reply, using a local AI model. Read this file first (5 minutes), pick a task from the
status board, and finish by updating this file. Details: `docs/DESIGN.md` (architecture), `docs/ROADMAP.md` (tasks),
`docs/LINE_PC_FORMAT.md` (input format).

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
| P1 | Foundation: LINE PC importer, redaction, vault, stats, CLI, tests | **DONE** (2026-12-30) | - |
| P2 | Datasets and evaluation (time split, fine-tune export, style metrics) | TODO, unassigned | P1 |
| P3 | Runtime: Ollama client, hardware tiers, `doctor`, chat REPL baseline | TODO, unassigned | P1 |
| P4 | Retrieval: per-person embedding index, few-shot prompts, blind test | TODO | P2, P3 |
| P5 | Fine-tune (LoRA/QLoRA), adapters, retrain policy, eval gate | TODO | P2, P3, P4 |
| P6 | Portability: encrypted person packs, per-PC settings | TODO (messages-only part can start now) | P1 |
| P7 | UI (decision Q1 first) | TODO | P3 |
| P8 | More importers (LINE mobile, Telegram, WhatsApp), groups, ask-the-chat, Linux | TODO (LINE mobile needs a sample) | P1 |

To claim a task: change its status to `IN PROGRESS (<agent>, <date>)` here before you start; set `DONE (<date>)` when finished.
P2 and P3 do not depend on each other and can run in parallel.

## 4. Repo map

```
AGENTS.md               this file (CLAUDE.md just points here)
README.md               quick start for the owner
pyproject.toml          package metadata, no runtime dependencies
run_chatsim.py          launcher: python run_chatsim.py <command>
config/tiers.json       hardware -> model table (shared default, in git)
docs/DESIGN.md          architecture and design decisions
docs/ROADMAP.md         phases and tasks with acceptance criteria
docs/LINE_PC_FORMAT.md  observed LINE PC export format
src/chatsim/
  models.py             Message, Turn, Exchange
  importers/            one module per chat app + registry (base.py = contract)
  clean.py              redaction, seq numbering, bursts, sessions, exchanges
  store.py              the vault: persons/<id>/{person.json, messages.jsonl}
  stats.py              numbers about a chat
  cli.py                argparse commands
tests/                  unittest, invented data only (samples.py)
```

## 5. Commands

Python 3.10 or newer, standard library only. On Windows use `py -3` or `python`.

```
python -m unittest discover -s tests -v                       # run the tests (from the repo root)
python run_chatsim.py sniff FILE                              # what format is this export? (nothing saved)
python run_chatsim.py import FILE --me "YOUR NAME" [--person ID] [--names "A,B"] [--redact standard|off] [--dry-run]
python run_chatsim.py persons                                 # list saved people
python run_chatsim.py stats PERSON [--json]                   # numbers about one chat
python run_chatsim.py remove PERSON --yes                     # delete a saved person
python run_chatsim.py where                                   # print the vault folder
```

`--vault DIR` (or the environment variable `CHATSIM_HOME`) selects another vault, e.g. a temporary one for experiments.
Default vault: `%LOCALAPPDATA%\chatsim` on Windows, `~/.local/share/chatsim` on Linux.

## 6. Rules

1. **Privacy.** Chat content is private data about the owner and the other person. Never commit, paste, print or send: exports, vault files, packs, adapters, datasets (`*.jsonl`), indexes, keys,
   or real names, quotes and numbers from any chat. Tests, docs and fixtures use invented data only (`tests/samples.py`). The CLI prints counts and ids, never message text; keep it that way.
2. **Nothing leaves the PC without the owner's explicit OK.** The only network use is the local Ollama server and model downloads the owner asked for. No cloud APIs, no telemetry, no GPU rental, no company-managed cloud folders (OneDrive/SharePoint at work) for the vault or packs.
3. **Never send messages for the owner.** The program shows suggestions and simulated replies; the owner sends.
4. **Dependencies.** Standard library only until a phase needs more. Before adding a package, record it in the register below and prefer MIT, BSD or Apache-2.0.
   Ask the owner before adding anything copyleft (GPL, AGPL, LGPL) or source-available. WeClone (AGPL-3.0) is reading material only: copy no code.
   This is a personal project, not work product code; if it is ever used at work, the employer's license rules apply and the register must be re-checked.
5. **Installs and endpoint protection.** Ask the owner before installing software or changing system settings (Ollama, Python packages, GPU drivers) and never elevate.
   Do not build custom-packed EXE files (PyInstaller one-file, PowerShell-to-EXE wrappers) or encoded scripts: managed Windows PCs may block them. Distribute plain Python source with a plain `.bat` launcher.
   If something is blocked or disappears, stop, diagnose read-only, and report it to the owner instead of building variants.
6. **Tests.** Every change comes with tests on invented data. Keep `python -m unittest discover -s tests -v` green, including `tests/test_hygiene.py`.
7. **Cross-platform.** Windows first, Linux later: `pathlib`, `encoding="utf-8"` everywhere, write `\n` line endings, no shell-specific code.
8. **Redaction changes** bump `REDACTION_VERSION` in `clean.py`: stored text is part of the de-duplication key and the store refuses mixed profiles.
9. **Raw exports are the owner's originals.** Never modify them; work on copies, outside the repo.
10. **Docs stay true.** Update the status board, decision log and handoff log in the same change; update `docs/DESIGN.md` when a decision changes.

## 7. Contracts other phases rely on

* **Message record** (`messages.jsonl`, one JSON object per line, UTF-8, `\n` endings): `{"ts":"2026-01-05T09:00","sender":"<name>","text":"<redacted text>","kind":"text|photo|sticker|video|call","seq":0}`.
  `ts` is local time at minute resolution. Identity key: `(ts, sender, text, seq)`. Read the file with `newline="\n"` (`store.Vault.load_messages` does), not `splitlines()`.
* **Import pipeline** (`cli.cmd_import`): decode -> `importers.detect().parse()` -> drop `empty` -> `clean.redact_messages` -> `clean.assign_seq` (after redaction!) -> `Vault.add_import` (merge by key, atomic writes).
* **Python API**: `importers.detect/IMPORTERS`, `clean.redact_messages/assign_seq/merge_bursts/sessionize/iter_exchanges/redaction_profile`,
  `store.Vault(root).list_persons/load_meta/load_messages/add_import/remove_person`, `stats.compute_stats`.
* **Person metadata** (`person.json`): see DESIGN section 3.
* **Parameters**: burst gap 2 min, session gap 6 h, 4 context turns, a reply must contain real text and answer the other side.
* **Config**: `config/tiers.json` (shared, in git). Per-PC settings will live in `<vault>/settings.json` (P3/P6), never in git.

## 8. Dependency register

Runtime: none (Python standard library). Planned, none added yet; check the exact version's license when adding:

| Candidate | Purpose | Phase | Expected license (verify) |
|---|---|---|---|
| Ollama (separate program) | local model server | P3 | MIT |
| Qwen3 models via Ollama | chat and embedding models | P3, P4 | Apache-2.0 |
| `numpy` | faster vector search, only if needed | P4 | BSD-3-Clause |
| LLaMA-Factory / Unsloth / TRL + PEFT | fine-tuning, outside the core package | P5 | Apache-2.0 mostly (verify each) |
| `cryptography` (or the `age` tool) | pack encryption | P6 | Apache-2.0 OR BSD-3-Clause |
| PySide6 | Qt UI, if chosen | P7 | LGPL-3.0 / GPL-3.0 / commercial: copyleft, ask first |
| OpenCC | Simplified to Traditional fallback, if needed | P3/P4 | Apache-2.0 (verify) |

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

## 10. Open questions for the owner

* **Q1 UI**: Qt desktop app (PySide6, LGPL) or a local web page (no dependency)? Suggested: web page first.
* **Q2 Phone export**: please provide a small sample (a few lines, names and text changed) of a LINE phone export so P8-1 can be written.
* **Q3 Fine-tune hardware**: which PC will train (VRAM)? Is renting a GPU acceptable (chats leave the PC) or local only?
* **Q4 Reply style**: should a simulated reply be several short bubbles like real chat (default) or one message?
* **Q5 Language**: Traditional Chinese only, or also English/Japanese mixed in? This affects model choice and the evaluation.
* **Q6 Stickers and photos**: should simulated replies ever contain a `[sticker]` placeholder, or text only?

## 11. Handoff protocol

1. Read this file, then `docs/DESIGN.md` and the task in `docs/ROADMAP.md`.
2. Claim the task in the status board. Work in small steps; run the tests often.
3. Before you stop: tests green; status board, decision log, handoff log updated; open questions added; no private data in the repo.
4. If you must stop in the middle, write down exactly where you are in the handoff log (files touched, what works, what does not).

## 12. Handoff log (newest first)

* **2026-12-30, Claude (first session): P1 done.** Built the importer, cleaner, vault, stats, CLI and 80 tests; wrote these docs.
  Verified on the owner's real export in a throw-away vault (since deleted): counts matched an independent first analysis (messages, kinds, turns, sessions, same-minute repeats);
  after redaction no links, 8+ digit runs, e-mail addresses or ID-like numbers were left; overlapping partial exports merged to exactly the full chat in either order.
  Gotchas found: the "empty bodies" in the first analysis were messages whose text starts on the next line (handled as normal messages);
  redaction collisions (two different links in one minute both become `<URL>`) raise the same-minute repeat count slightly, which is why `seq` is assigned after redaction;
  changing redaction rules later would create duplicates on re-import, hence the profile guard.
  Not done / next: P2 and P3 are free and independent. Nothing was tested against a real Ollama yet (none in the build environment).
  Questions Q1-Q6 above are open.
