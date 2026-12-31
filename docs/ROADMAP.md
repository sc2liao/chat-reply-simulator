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

---

## P4 Retrieval (route A) - DONE in code (2026-12-31); P4-4 model choice waits for the owner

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
**Open (P4-4):** choose the embedding model. It needs the owner's OK to download `qwen3-embedding:0.6b` and `bge-m3` (Q9) and a run on the
real chat: `chatsim settings embedding_model TAG`, `chatsim index PERSON --rebuild`, `eval-generate` + `eval-style`, `blind-test`; then
write the winner into `config/tiers.json`. Until then `chat` finds examples by word overlap.

---

## P5 Fine-tuning (route B)

| Task | What |
|---|---|
| P5-1 | `docs/TRAINING.md`: choose the toolchain (LLaMA-Factory, Unsloth or TRL + PEFT) after checking license, Windows support and VRAM needs; pin versions; write a reproducible recipe (QLoRA, rank, learning rate, epochs, sequence length). WeClone is AGPL-3.0: read it for ideas, copy nothing. |
| P5-2 | `chatsim train PERSON --base <tag> [--from-scratch\|--continue]` as a thin wrapper that calls the external tool and writes `adapters/<base-slug>/vNNNN/` + `manifest.json` (base tag and digest, dataset hash, parameters, date, scores). Heavy dependencies stay outside the core package. |
| P5-3 | Ollama integration: generate a Modelfile (`FROM <base>`, `ADAPTER <path>`), `ollama create chatsim-<person>-vNNNN`, refuse an adapter whose base tag differs from the PC's model and fall back to route A. |
| P5-4 | Evaluation gate and versions: compare with the retrieval baseline, `chatsim adapters PERSON` to list, activate and roll back. Retrain policy from DESIGN section 8. |

Acceptance: a smoke test with a tiny model and a tiny invented dataset; documented hardware needs; adapters are git-ignored;
the docs warn that renting a GPU sends the (redacted) chats to another company and needs the owner's explicit OK.

---

## P6 Portability

| Task | What |
|---|---|
| P6-1 | `src/chatsim/pack.py`, `chatsim pack PERSON --out FILE.cpack` and `chatsim unpack FILE`. Messages and metadata first, then optional index and adapters. Passphrase prompted with `getpass`, never a command-line argument. Standard authenticated encryption (see DESIGN section 9). |
| P6-2 | Per-PC `<vault>/settings.json` and `chatsim settings` (show and change model overrides, Ollama URL). **DONE (2026-12-31).** |
| P6-3 | `docs/NEW_PC.md`: set up a new PC in ten minutes (Python, clone, Ollama, `doctor`, `unpack`). **DONE (2026-12-31)**; the `unpack` step is added with P6-1. |

P6-1 is blocked: Python's standard library has no authenticated cipher, so it needs `cryptography` or the `age` tool, and the owner's OK to install it (Q10).

Acceptance: round trip on invented data; wrong passphrase fails cleanly; a modified pack is detected; unpacking into a vault that already has the person merges without duplicates; no secrets in logs or shell history.

---

## P7 UI

Open decision (AGENTS.md, Q1): Qt desktop app (PySide6, LGPL-3.0, the owner knows Qt) or a local web page (standard library `http.server` + plain HTML/JS, no dependency, same on Windows and Linux).
Suggested: start with the local web page for the fastest result, keep the core free of UI code so a Qt front end can be added.

Features: person list with stats; chat window with bubbles and a typing indicator; mode switch (simulate them / suggest mine); import wizard (choose file, detected format, choose "me", report); settings (model tier, Ollama status); delete person.
Acceptance: UI calls only the core API (no logic in the UI); nothing is sent anywhere but the local Ollama; works with a stub backend in tests.

---

## P8 More sources and extras

| Task | What |
|---|---|
| P8-1 | LINE phone export importer. **Needs a small sample from the owner** (a few lines, names and text changed). Reported to be tab-separated and different per language (unverified). |
| P8-2 | LINE PC export in other interface languages (Chinese): needs a sample. |
| P8-3 | Telegram JSON (`result.json`) and WhatsApp `.txt` importers. |
| P8-4 | Group chats: more than two participants; "simulate member X" with the others as context; the `import` command drops its exactly-two check. |
| P8-5 | "Ask the chat": questions answered from a person's history using the retrieval index; chat insights. |
| P8-6 | Linux check: paths, `nvidia-smi`, run the tests on Linux. |

---

## Rules for finishing any task

1. Tests with invented data, all green (`python -m unittest discover -s tests -v`).
2. Update the status board, decision log and handoff log in `AGENTS.md`; update `docs/DESIGN.md` if a design decision changed.
3. If you added a third-party package, add it to the dependency register in `AGENTS.md`.
4. Make sure no private data is in the repository (`tests/test_hygiene.py` passes; no real names, quotes or numbers in any file).
