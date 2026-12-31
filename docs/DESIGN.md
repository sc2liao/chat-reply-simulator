# DESIGN

Status: Phase 1 is implemented and tested. Everything marked (P2)...(P8) is design only.
Keep this file true. When a decision changes, edit it here and add a line to the decision log in `AGENTS.md`.

## 1. What the program does

1. **Import** a chat export (LINE PC first) and save it as a *person* in a private folder, the vault.
2. **Simulate**: pick a saved person, type a message, get the reply that person would plausibly send (core mode).
   A switch can flip the direction ("suggest my own reply", secondary). Later: ask questions about a chat, chat statistics.
3. Run on several Windows PCs with different hardware (different chat model per PC), keep private data out of git,
   and carry saved people between PCs (encrypted pack).

## 2. Pipeline

```
export file --importer--> messages --drop empty--> redact --> seq numbers --> vault/persons/<id>
                                                                         |
          +--------------------------------------------------------------+
          |  (P2) time split, datasets, style metrics   (P4) embedding index per person
          |  (P5) LoRA adapter per person + base model  (P6) encrypted pack for other PCs
          v
   (P3) Ollama runtime  ->  (P3/P7) chat REPL / UI  -> reply shown to the owner (never auto-sent)
```

Vault layout (target; P1 creates the first two files):

```
<vault>/                      Windows: %LOCALAPPDATA%\chatsim   Linux: ~/.local/share/chatsim   override: CHATSIM_HOME or --vault
  settings.json               per-PC settings (P3): model overrides, Ollama URL
  persons/<id>/
    person.json               names, counts, import log, redaction profile
    messages.jsonl            one message per line (redacted text)
    datasets/                 (P2) train/test files, rebuildable
    index.sqlite              (P4) embeddings, rebuildable
    adapters/<base-slug>/vNNNN/   (P5) LoRA adapters and manifests
```

## 3. Data model (`models.py`)

* `Message(ts, sender, text, kind, seq)`: one chat bubble. `ts` is local time `YYYY-MM-DDTHH:MM` (no time zone, minute resolution).
  `kind` is text / photo / sticker / video / call / file / empty. For non-text kinds `text` keeps the original placeholder word
  (for a call that took place its duration, for a file its name). Identity key: `(ts, sender, text, seq)`.
  Notices that nobody typed (unsent, gift, announcement, payment) are not messages: the importer skips and counts them (decision D18).
* `Turn`: consecutive messages of one sender, each within **2 minutes** of the previous one (`clean.merge_bursts`).
  A turn is what a person "said" before the other side answered. `Turn.bubbles` lists the bubbles; non-text bubbles show as `[photo]`, `[sticker]`, `[video]`, `[call]`, `[file]`.
* Session: turns separated by less than **6 hours** of silence (`clean.sessionize`).
* `Exchange(context, reply)`: a reply turn plus up to **4** previous turns of the same session (`clean.iter_exchanges`).
  The reply must contain real text, and by default must answer the other side (it skips the person's own follow-ups and conversation openers).
  "Real text" means something typed is left after removing the redaction tokens: a message that was only a link (`<URL>`) does not count, an emoji or "?" does (decision D21).
* Stats and logs use the roles `me` (vault owner) and `them` (saved person), never names.

`person.json` fields: `schema_version`, `id`, `display_name` (the other person), `me_name`, `participants`, `source_format`,
`parser` (importer name and version, e.g. `line_pc-v3`), `redaction_profile`, `created`, `updated`, `first_ts`, `last_ts`,
`counts` (`total` + per kind), `imports[]` (sha256, bytes, format, parser, parsed, added, duplicates, dropped_empty, system_events,
events (skipped notices by type), redact_mode, redactions, at).

Importing into a saved person: `import` says whether it creates a new person or adds to a saved one (with the saved count and period).
It stops when at least 3 of the file's messages fall inside the saved period but fewer than half of those are saved already:
an export of the same chat repeats the saved messages there, while a different contact with the same display name repeats none.
`--person NEW_ID` saves it as another person; `--merge` adds it anyway (decision D20). A dry run runs every check of a real import.

## 4. Cleaning and privacy (`clean.py`)

Stored text is redacted; the raw export is never copied into the vault.
Profile `standard-v2` (decision D19): links to `<URL>`, e-mail addresses to `<EMAIL>`, Taiwan ID numbers to `<ID>`, and to `<NUMBER>`:
runs of 8+ digits with hyphens or dots between them, phone-like runs with spaces (starting with 0 or after `+`), card-like groups of four
(`1234 5678 9012`), except dates such as 2026.12.30; when a message mentions accounts, cards, passwords or codes (Chinese or English words),
every run of 4+ digits. A link without `http://` or `www.` counts when it ends in a common domain in lower case (`shopee.tw`, `google.com`)
or has a path after a listed ending (`youtu.be/abc`, `lin.ee/x`), so a missing space after a full stop (`ok.me too`, `Apple.TV`) is kept,
and a list such as `100 200 300` is not one number. `standard-v1` (2026-12-30) also masked those.
This is best effort and cannot promise that no personal data remains.
`REDACTION_VERSION` must be bumped whenever the rules change, because stored text is part of the de-duplication key.
The store refuses to merge an import made with a different profile (the owner removes the person and imports the original exports again).
Parsing is versioned the same way, because timestamps and text come from the parser: each importer has a `version`, `person.json`
records `parser` (e.g. `line_pc-v3`), and the store refuses an import made with a different parser version, or into a person saved
before parser versions were recorded (decision D15).

## 5. Models: three roles

| Role | What | Where it differs |
|---|---|---|
| Embedding model | turns text into vectors for finding similar past exchanges (P4) | **Same on every PC and for indexing and querying** (default `qwen3-embedding:0.6b`, compare `bge-m3`). Then an index can travel. |
| Chat model | writes the reply | **Per PC**, by hardware tier (`config/tiers.json`, override in `<vault>/settings.json`). |
| LoRA adapter (optional, P5) | small add-on trained on one person's chat | Valid **only with the exact base model it was trained on**. Stored per base tag. A PC whose tier uses another base falls back to retrieval-only for that person. |

Tier table (from the owner's other project): NVIDIA GPU 22 GB+ or 30 GB+ RAM -> qwen3:30b; GPU 11 GB+ -> qwen3:14b; GPU 6 GB+ or 12 GB+ RAM -> qwen3:8b; 7 GB+ RAM -> qwen3:4b; otherwise qwen3:1.7b.
Keep the table in config, not in code: model families change quickly (qwen3.5 tags already exist) and the owner's choice should be re-tested on the evaluation set.

## 6. Route A: retrieval + prompt (no training) (P3, P4)

Importing is only parse, clean, save. Then (P4) each exchange is embedded once and kept in the person's index.
At chat time:

1. Take the last few turns of the live conversation as the query and embed them.
2. Find the most similar *contexts* in this person's history; each hit gives the person's real reply to a similar situation.
   Use about 6-10 examples, de-duplicated, with a bit of recency and variety.
3. Prompt = system text (who they are, "reply the way they write in the examples", language, 1-3 short bubbles) + examples + the live conversation.
   Try first: examples as a transcript block inside the system prompt, live conversation as normal user/assistant messages. Compare variants with the P2 metrics.
4. Call Ollama's **native** API (`/api/chat`) with `think: false` for Qwen3 (its default is to think, which wastes time and can leak `<think>` text; strip it anyway),
   moderate temperature (about 0.7-0.9), small max length. Do not rely only on the OpenAI-compatible endpoint: whether `think` passes through it is unclear.
5. Split the output on newlines into bubbles and show them one after another.

Risks to test early: Qwen drifting to Simplified Chinese (explicit instruction, examples, a script check and re-generate; optionally an OpenCC s2tw fallback after checking its license),
very short messages (median about 6 characters) so the previous turns matter more than any "personality" description, stickers and photos that text cannot express.
On PCs without an NVIDIA GPU the chat model runs on the CPU, so prompt length is waiting time, and retrieved examples change every turn, so Ollama cannot reuse a cached prompt:
P3 records the prompt speed (`prompt_eval_count`, `prompt_eval_duration` in Ollama's response) and P4 sets the number of examples per tier.

## 7. Route B: fine-tuning (P5)

Planned right after retrieval works and the evaluation harness exists (the owner asked for it).

* **Data**: P2 exports exchanges as chat-format JSONL (`system` + context turns as `user`/`assistant` + the person's reply as the final `assistant`).
  The person is `assistant`, the owner is `user`. Bubbles of one turn are joined with a newline; the runtime splits on newlines (decision D10).
* **Method**: LoRA or QLoRA on the same base model tag that the target PC runs. Rough memory need for QLoRA on a 7-8B model is about 6-8 GB of VRAM at minimum, 16 GB comfortable;
  bigger bases need more. Training needs more memory than answering, so train on the strongest PC or on a rented GPU. **Renting sends the (redacted) chats to another company; only with the owner's explicit OK.**
* **Output**: `adapters/<base-slug>/vNNNN/` with the adapter files and `manifest.json` (base tag and digest, dataset hash, parameters, date, evaluation scores). Never overwrite an older version.
* **Serving**: an Ollama Modelfile with `FROM <base tag>` and `ADAPTER <path>`, then `ollama create chatsim-<person>-vNNNN`. A mismatch between the base the adapter was trained on and the `FROM` model gives erratic output, so the program checks the tags before activating.
* **Gate**: an adapter is used only if it beats the retrieval baseline on the held-out data (P2 metrics + a blind test). Otherwise keep route A.
* Retrieval and fine-tuning can be combined (adapter model + retrieved examples).

## 8. New chats after training (the owner's question)

| Route | When a newer export arrives | Cost |
|---|---|---|
| A, retrieval | `chatsim import` merges it (duplicates skipped); `chatsim index` embeds only the new exchanges. Works at once. | seconds to minutes, no GPU |
| B, fine-tune, default | Retrain from scratch on all cleaned data (old + new) and save a new adapter version. | minutes to hours on a GPU. Simplest and safest while datasets are small. |
| B, fine-tune, continue | Keep training the latest adapter on the new data plus a sample of old data (replay) with a lower learning rate. | cheaper, but can drift or forget; keep the old version for rollback and compare. |

Suggested policy: retrain when the new exchanges are at least 20% of the training set or at least 1,000, or monthly, whichever comes first.
Every version is evaluated on a time-based hold-out (the most recent part of the chat) before it is activated.

## 9. Moving people between PCs (P6)

* Code travels by git. The vault never does.
* A person travels as an **encrypted pack** (`chatsim pack` / `chatsim unpack`): a manifest + `person.json` + `messages.jsonl`,
  optionally the index (only valid if the embedding model and vector size are identical, otherwise rebuild) and adapters (only usable on PCs whose tier uses the same base tag).
  Encryption with a passphrase asked interactively (never on the command line), authenticated encryption, a key derived with scrypt.
  Use a standard library (`cryptography`: AES-GCM + scrypt) or the `age` tool; do not invent cryptography. Get the owner's OK for the dependency.
* Packs must not be stored in company-managed cloud folders (OneDrive/SharePoint at work). Use a USB drive or a personal storage the owner trusts.
* Model files, API keys and settings are per PC and are not in packs.
* Importing a pack into a vault that already has the person merges by message key, like importing another export.

## 10. Privacy and safety rules the design relies on

* Chats are private data about the owner **and the other person**. Nothing leaves the PC except local calls to Ollama (127.0.0.1) and model downloads the owner asked for.
* The program only shows suggestions and simulated replies to the owner; it never sends messages anywhere.
* Test data is invented. The CLI prints counts and ids, never message text (there is a test for it).
* The vault folder is created with owner-only permissions where the OS supports it.

## 11. Evaluation and datasets (P2, `dataset.py`, `metrics.py`, `prompts.py`)

* **Time split** (`dataset.time_split`): the replies are ordered by the time their turn starts; the newest ~10% (`--test-fraction`) are the test set.
  Replies that start in the cutoff minute all go to the test set, so every test reply is later than every training reply. Deterministic.
  Never train on the test set, and evaluation runs never use it as retrieval examples (P4 searches only exchanges before the cutoff).
* **Chat records** (`dataset.to_chat`, `chatsim export-finetune`): `{"messages": [system, user, assistant, ..., assistant]}` per line.
  The one who replies is `assistant` (role `them`: the saved person; role `me`: the owner), the other side `user`. Turns of the same side in a row
  are joined with a newline and context that starts with the replying side is dropped, so messages alternate and start with `user`
  (fine-tuning tools and chat templates expect that). Bubbles are joined with a newline, line breaks inside a bubble become spaces (D10).
  Files go to `<vault>/persons/<id>/datasets/<role>-<split>.jsonl` with a `.meta.json` next to it (parameters, counts, parser,
  redaction profile, sha256 of the data). `--out` may point elsewhere, but never into a git working tree (decision D23).
* **System prompt** (`prompts.py`): one text per role and language, used both for datasets and at chat time, so a fine-tuned model sees the
  prompt it was trained with. The language comes from the person's messages: mostly Chinese in Traditional characters gives the Traditional
  Chinese prompt (it asks for 繁體中文, 台灣用語), anything else an English prompt that asks to answer in the language of the conversation (decision D22).
* **Style metrics** (`metrics.style_metrics`, `chatsim eval-style`): characters per reply (median, mean, 90th percentile; redaction tokens and
  `[sticker]`-style placeholders are not typed text), bubbles per reply, share of replies with 2+ bubbles, emoji, a sticker, a comma, laughing
  (哈哈, XD), how the last bubble ends (?, !, full stop, ~, ..., nothing), and the Traditional share of script-specific characters
  (a built-in list of character pairs, only pairs whose Simplified form is not used in Taiwanese text).
  **Style distance** = mean over those metrics of the difference to the real replies (relative for sizes, absolute for shares); 0 = same style.
* **Baselines**: random real replies of the same person from before the test period (`eval-style` shows them next to the candidates: the
  distance a *real* reply of this person reaches in the wrong context); retrieval-only nearest-neighbour reply (after P4).
* **Blind test**: the owner (or an LLM judge, labelled as such) tries to tell real from generated replies for the same context. This is the final word.

## 12. Reference chat (what it taught the design)

P1 was developed and checked on one real two-person export. Its statistics stay on the owner's PC: like names and quotes,
numbers about a real chat (how much each side writes, reply delays, emoji habits) describe real people, so they are not written into git (AGENTS.md, rule 1).
What it showed: replies are short and often several bubbles; most replies come within a few minutes (hence the 2-minute burst gap, D8);
the two sides write very differently, so a *per-person* style is learnable, but the context decides most of the content.

## 13. Open technical questions

* Is `qwen3-embedding:0.6b` good enough on short Chinese chat, or is `bge-m3` better? (P4: measure retrieval hit quality on the held-out set.)
* Does `think: false` behave the same through every Ollama route the program uses? (P3: test on the installed version.)
* How many examples fit in the prompt for the small tiers (qwen3:1.7b/4b)? (P3/P4.)
* Best way to handle photos and stickers in replies: skip, or let the model emit `[sticker]`? (P4, ask the owner.)
* Does Ollama's `ADAPTER` line load a LoRA trained on the chosen Qwen base? Ollama's adapter import was documented for only some model families, so test it
  on the installed version at the start of P5-1. If it does not work, the fallback is a merged model per person (several GB each) instead of a small adapter.
