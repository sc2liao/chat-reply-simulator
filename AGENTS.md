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
| P1 | Foundation: LINE PC importer, redaction, vault, stats, CLI, tests | **DONE** (2026-12-30; review fixes and real-export check 2026-12-31; follow-ups P1-F1 to P1-F3 DONE 2026-12-31: parser `line_pc-v3`, redaction `standard-v2`) | - |
| P2 | Datasets and evaluation (time split, fine-tune export, style metrics) | **DONE** (2026-12-31) | P1 |
| P3 | Runtime: Ollama client, hardware tiers, `doctor`, chat REPL baseline | **DONE** (2026-12-31; manual run with qwen3:8b on the CPU recorded in the handoff log) | P1 |
| P4 | Retrieval: per-person embedding index, few-shot prompts, blind test | **DONE in code** (2026-12-31). Open: P4-4 choose the embedding model, which needs the owner's OK to download it and a run on the real chat | P2, P3 |
| P5 | Fine-tune (LoRA/QLoRA), adapters, retrain policy, eval gate | TODO, blocked by Q3 (which PC trains; this PC has no NVIDIA GPU) | P2, P3, P4 |
| P6 | Portability: encrypted person packs, per-PC settings | P6-2 settings and P6-3 `docs/NEW_PC.md` **DONE** (2026-12-31); P6-1 packs blocked: needs the owner's OK to install `cryptography` (or `age`) | P1 |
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
.gitattributes          LF line endings on every PC
.gitignore              keeps exports, vault files, packs and Python caches out of git
.githooks/pre-commit    runs tests/test_hygiene.py before each commit (enable once per clone, section 5)
config/tiers.json       hardware -> model table (shared default, in git)
docs/DESIGN.md          architecture and design decisions
docs/ROADMAP.md         phases and tasks with acceptance criteria
docs/LINE_PC_FORMAT.md  observed LINE PC export format
src/chatsim/
  models.py             Message, Turn, Exchange
  importers/            one module per chat app + registry (base.py = contract)
  clean.py              redaction, seq numbering, bursts, sessions, exchanges
  store.py              the vault: persons/<id>/{person.json, messages.jsonl, datasets/, ...}
  stats.py              numbers about a chat
  dataset.py            (P2) exchanges per role, time split, chat-format records for fine-tuning
  metrics.py            (P2) style metrics, style distance, Traditional/Simplified character pairs
  prompts.py            (P2) system prompts per role and language (shared by datasets and the runtime)
  settings.py           (P6-2) per-PC <vault>/settings.json: Ollama address, model overrides, examples
  hw.py                 (P3) RAM and NVIDIA VRAM detection, tier choice from config/tiers.json
  llm.py                (P3) Ollama client (native /api/chat and /api/embed, urllib, no proxy)
  retrieve.py           (P3/P4) example search: word overlap (TF-IDF) and the shared picker
  index.py              (P4) per-person embedding index (SQLite, vectors only, incremental)
  simulate.py           (P3/P4) prompt building, reply bubbles, the chat loop
  runtime.py            (P3/P4) settings + hardware -> models; which search each role uses
  cli.py                argparse commands
tests/                  unittest, invented data only (samples.py); stub_ollama.py is a fake Ollama server for tests
docs/NEW_PC.md          setting up another PC
```

## 5. Commands

Python 3.10 or newer, standard library only. On Windows use `py -3` or `python`.

```
python -m unittest discover -s tests -v                       # run the tests (from the repo root)
python run_chatsim.py sniff FILE                              # what format is this export? (nothing saved)
python run_chatsim.py import FILE --me "YOUR NAME" [--person ID] [--names "A,B"] [--redact standard|off] [--dry-run] [--merge]
python run_chatsim.py persons                                 # list saved people
python run_chatsim.py stats PERSON [--json]                   # numbers about one chat
python run_chatsim.py remove PERSON --yes                     # delete a saved person
python run_chatsim.py where                                   # print the vault folder
python run_chatsim.py export-finetune PERSON [--role them|me] [--split train|test|all] [--context-turns 4] [--test-fraction 0.1] [--out FILE]
python run_chatsim.py eval-style PERSON --candidates FILE [--role them|me] [--json]   # style of candidate vs real held-out replies
python run_chatsim.py settings [KEY [VALUE] | KEY --unset]    # this PC's settings (chat_model, embedding_model, examples, ollama_url, ...)
python run_chatsim.py doctor                                  # hardware, tier, Ollama, missing models (prints `ollama pull`, never pulls)
python run_chatsim.py chat PERSON [--mode them|me] [--model TAG] [--examples N] [--retrieval auto|embedding|lexical|none] [--timing]
python run_chatsim.py index PERSON [--role them|me|both] [--rebuild]               # embedding index (needs the embedding model)
python run_chatsim.py eval-generate PERSON [--role them|me] [--limit 50] [model options]   # generated replies for held-out conversations
python run_chatsim.py blind-test PERSON [--role them|me] [--rounds 10] [model options]     # owner guesses real vs generated; saves the score
git config core.hooksPath .githooks                           # once per clone: privacy check before each commit
```

`chat`, `blind-test` and the files of `eval-generate` contain chat text on purpose: they are for the owner. Agents run them on invented data only (rule 1).

`--vault DIR` (or the environment variable `CHATSIM_HOME`) selects another vault, e.g. a temporary one for experiments.
Default vault: `%LOCALAPPDATA%\chatsim` on Windows, `~/.local/share/chatsim` on Linux.

## 6. Rules

1. **Privacy.** Chat content is private data about the owner and the other person. Never commit, paste, print or send: exports, vault files, packs, adapters, datasets (`*.jsonl`), indexes, keys,
   or real names, quotes and numbers from any chat. Statistics about a real chat (message counts, who writes how much, reply delays, emoji habits) stay out of git and docs too: they describe real people.
   Tests, docs and fixtures use invented data only (`tests/samples.py`). Commands that manage data print counts and ids, never message text; keep it that way.
   `chat`, `blind-test` and the output files of `eval-generate` hold chat text by design, for the owner: agents run them on invented data only.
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
8. **Redaction and parser changes** bump `REDACTION_VERSION` in `clean.py` or the importer's `version` (e.g. `LinePcImporter.version`): stored timestamps and text are part of the de-duplication key, so the store refuses to mix redaction profiles or parser versions.
9. **Raw exports are the owner's originals.** Never modify them; work on copies, outside the repo.
10. **Docs stay true.** Update the status board, decision log and handoff log in the same change; update `docs/DESIGN.md` when a decision changes.

## 7. Contracts other phases rely on

* **Message record** (`messages.jsonl`, one JSON object per line, UTF-8, `\n` endings): `{"ts":"2026-01-05T09:00","sender":"<name>","text":"<redacted text>","kind":"text|photo|sticker|video|call|file","seq":0}`.
  `ts` is local time at minute resolution. Identity key: `(ts, sender, text, seq)`. Read the file with `newline="\n"` (`store.Vault.load_messages` does), not `splitlines()`.
* **Import pipeline** (`cli.cmd_import`): decode -> `importers.detect().parse()` -> stop if `uncertain_names` -> drop `empty` -> `clean.redact_messages` -> `clean.assign_seq` (after redaction!) -> `Vault.add_import` (merge by key, atomic writes; refuses a different redaction profile or parser version).
* **Python API**: `importers.detect/IMPORTERS/parser_id`, `clean.redact_messages/assign_seq/merge_bursts/sessionize/iter_exchanges/redaction_profile`,
  `store.Vault(root).list_persons/load_meta/load_messages/add_import/remove_person`, `stats.compute_stats`.
* **Person metadata** (`person.json`): see DESIGN section 3.
* **Parameters**: burst gap 2 min, session gap 6 h, 4 context turns, a reply must contain real text and answer the other side.
* **Config**: `config/tiers.json` (shared, in git; each tier: `chat_model`, limits, `examples`). Per-PC settings live in `<vault>/settings.json` (`settings.SPEC` lists the keys), never in git or packs.
* **Runtime API**: `runtime.resolve(vault)` -> `Runtime` (chat model, embedding model, examples, client); `runtime.picker_factory(vault, person, rt, retrieval, before=cutoff)`;
  `simulate.Simulator(...).reply(transcript, role)` -> bubbles; `llm.OllamaClient(url).chat/embed/list_models`. Tests use `tests/stub_ollama.StubOllama`, never a real server.
* **Index** (`index.sqlite`): tables `meta` (format, model, dim, query_turns, labels) and `items` (id, role, reply_ts, vector); no text. Rebuildable at any time.

## 8. Dependency register

Python packages: none (standard library only, also after P3/P4). The program talks over HTTP to Ollama, a separate program the owner installs
and updates; chatsim does not ship, install or download it, or any model. Check the exact version's license when adding anything:

| Candidate | Purpose | Phase | License |
|---|---|---|---|
| Ollama (separate program) | local model server | P3, in use | MIT (its repository; not shipped with chatsim) |
| Qwen3 models via Ollama | chat models | P3, in use | Apache-2.0: checked for `qwen3:8b` with `ollama show qwen3:8b --license` (2026-12-31); check each new tag the same way |
| `qwen3-embedding:0.6b` / `bge-m3` via Ollama | embedding model, one to be chosen in P4-4 | P4 | Apache-2.0 / MIT expected; check with `ollama show TAG --license` after the download |
| `numpy` | faster vector search, only if needed (not needed so far) | P4 | BSD-3-Clause |
| LLaMA-Factory / Unsloth / TRL + PEFT | fine-tuning, outside the core package | P5 | Apache-2.0 mostly (verify each) |
| `cryptography` (or the `age` tool) | pack encryption | P6 | Apache-2.0 OR BSD-3-Clause |
| PySide6 | Qt UI, if chosen | P7 | LGPL-3.0 / GPL-3.0 / commercial: copyleft, ask first |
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
| D26 | `ollama_url` must be this PC (`127.0.0.1`, `localhost`, `::1`); another address is refused unless the owner sets `allow_remote_ollama true`. chatsim never runs `ollama pull`: `doctor` prints the command. | Rule 2: a typo or a copied settings file must not send chats to another machine; the owner can still choose to use a machine of their own. Downloads are large and need the owner's OK (rule 5). |

## 10. Open questions for the owner

* **Q1 UI**: Qt desktop app (PySide6, LGPL) or a local web page (no dependency)? Suggested: web page first.
* **Q2 Phone export**: please provide a small sample (a few lines, names and text changed) of a LINE phone export so P8-1 can be written.
* **Q3 Fine-tune hardware**: which PC will train (VRAM)? Is renting a GPU acceptable (chats leave the PC) or local only? P5 waits for this answer.
  The development PC has no NVIDIA GPU, so it cannot train in a useful time.
* **Q4 Reply style**: should a simulated reply be several short bubbles like real chat (default) or one message? Implemented: the prompt asks for 1-3 short bubbles, at most 5 are shown.
* **Q5 Language**: Traditional Chinese only, or also English/Japanese mixed in? This affects model choice and the evaluation. Implemented: a Traditional Chinese prompt, otherwise an English one that answers in the conversation's language.
* **Q6 Stickers and photos**: should simulated replies ever contain a `[sticker]` placeholder, or text only? Today the examples show `[sticker]`, so a reply may contain it.
* **Q7 Agents and real data**: may AI agents run `chatsim` on your real exports or vault? Their output (participant names, person ids, counts) then goes to the agent's cloud model. Suggested: agents use invented data only; you run real-data commands yourself and share only what you choose.
  Update 2026-12-31: the owner attached the real export to an agent session so the agent could run the format check; whether agents may do this in general is still open.
  `chat`, `blind-test` and `eval-generate` show or write chat text, so they are for the owner in any case.
* **Q8 Git remote**: answered 2026-12-31, see D17.
* **Q9 Embedding model download (P4-4)**: may `ollama pull qwen3-embedding:0.6b` be run on this PC (and `ollama pull bge-m3` to compare)? Until then, examples are found by word overlap.
  The choice is made on the real chat (`index`, `eval-generate`, `eval-style`, `blind-test`), so the owner runs it or decides Q7.
* **Q10 Pack encryption (P6-1)**: may `cryptography` (Apache-2.0 OR BSD-3-Clause; Python package, installed with pip) be added, or would you rather install the `age` tool? Python alone has no safe cipher.

## 11. Handoff protocol

1. Read this file, then `docs/DESIGN.md` and the task in `docs/ROADMAP.md`.
2. Claim the task in the status board. Work in small steps; run the tests often.
3. Before you stop: tests green; status board, decision log, handoff log updated; open questions added; no private data in the repo.
4. If you must stop in the middle, write down exactly where you are in the handoff log (files touched, what works, what does not).

## 12. Handoff log (newest first)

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
