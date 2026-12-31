# DESIGN

Status (2026-12-31): P1-P4 are implemented and tested, and P6-2 (per-PC settings). P5 (fine-tuning), P6-1 (packs), P7 (UI)
and P8 (more importers) are design only. Keep this file true. When a decision changes, edit it here and add a line to the
decision log in `AGENTS.md`.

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

Vault layout (everything except `adapters/` exists today):

```
<vault>/                      Windows: %LOCALAPPDATA%\chatsim   Linux: ~/.local/share/chatsim   override: CHATSIM_HOME or --vault
  settings.json               per-PC settings (chatsim settings): Ollama address, model overrides, examples; never in packs
  persons/<id>/
    person.json               names, counts, import log, redaction profile, parser
    messages.jsonl            one message per line (redacted text)
    datasets/                 (P2) <role>-<split>.jsonl + .meta.json, rebuildable
    index.sqlite              (P4) embedding vectors (no text), rebuildable
    evals/                    (P4) candidates-<role>-<time>.jsonl + .meta.json, blind-tests.jsonl (scores only)
    adapters/<base-slug>/vNNNN/   (P5) LoRA adapters and manifests
```

Settings (`settings.py`, `chatsim settings KEY VALUE`): `ollama_url` (default `http://127.0.0.1:11434`; an address that is not this PC
is refused unless `allow_remote_ollama` is true, because chats would leave the PC, decision D26), `tier`, `chat_model`, `embedding_model`,
`examples`, `examples_refresh`, `temperature` (0.8), `max_reply_tokens` (120), `live_turns` (8), `timeout_s` (300).
Command-line options beat settings, settings beat the hardware tier.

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
Each tier also sets `examples`, the number of real example replies put into the prompt (10, 8, 6, 4, 3): on a CPU every prompt token is waiting time.
Keep the table in config, not in code: model families change quickly (qwen3.5 tags already exist) and the owner's choice should be re-tested on the evaluation set.

Hardware detection (`hw.py`, shown by `chatsim doctor`): RAM from the operating system (Windows `GlobalMemoryStatusEx`, Linux `sysconf`), NVIDIA VRAM from
`nvidia-smi` when it exists. Other GPUs (Intel, AMD) are not counted, so such a PC is placed by its RAM and the chat model runs on the CPU.
A RAM limit counts as met within 0.5 GB, because the system reports a little less than is installed (a 12 GB PC shows about 11.8 GB).
Which model is used: a command-line option (`--model`, `--examples`) beats `settings.json` (`chat_model`, `tier`, `examples`), which beats the tier.

## 6. Route A: retrieval + prompt (no training) (P3, P4)

Importing is only parse, clean, save. The person's own past replies are the examples: the model sees how this person answered
in situations like the current one. `chatsim chat PERSON` works right after an import; `chatsim index PERSON` (P4) adds better search.
At chat time (`simulate.Simulator`, `retrieve.ExamplePicker`, `runtime.picker_factory`):

1. **Query**: the last 2 turns of the live conversation, one line per bubble with a speaker label (`我：...`, `對方：...`).
   Every past exchange is written the same way from the 2 turns before its reply (`retrieve.render_dialog`), so like is compared with like.
2. **Search** (`--retrieval auto|embedding|lexical|none`, default `auto`):
   * *embedding* (P4): cosine similarity between the query's vector and the stored vectors in `index.sqlite`.
   * *lexical*: TF-IDF over Chinese character pairs and words. It needs no model and no index, so it works on every PC from the first import;
     it is the P3 baseline and the fallback.
   * `auto` takes the index when it exists, was built with the configured embedding model, holds the role and the model is installed; otherwise lexical.
     `chat` prints which search it uses and why, one line per role (no chat content). `none` gives no examples (to measure what they add).
3. **Select** (`retrieve.select`): the `examples` best (tier, settings or `--examples`) by score plus a small bonus for newer exchanges
   (at most 0.05 for the newest), never the same reply or the same context twice. The most similar example comes last, nearest to the live conversation.
4. **Prompt** (`simulate.build_messages`): the system message is the role's prompt (`prompts.py`) followed by the examples
   (each: its last 2 context turns and the real reply, one bubble per line with labels). Then the last 8 live turns (`live_turns`)
   as user/assistant messages: the simulated side is the assistant, turns of the same side in a row are joined, and it starts with a user message.
5. **Call** Ollama's native `/api/chat` with `think: false`, streamed, temperature 0.8, top_p 0.9, at most 120 reply tokens (`max_reply_tokens`),
   `keep_alive` 10 minutes. Checked on Ollama 0.40.26: with `think: false` neither qwen3:8b nor qwen2.5:7b returns thinking text;
   `<think>` blocks are still removed in case another model or version sends them. The client never uses a proxy (the address is this PC).
6. **Bubbles** (`simulate.BubbleStream`): each output line is shown as a bubble as soon as it ends (at most 5). Speaker labels and wrapping quotes
   that the model sometimes adds are removed, and in a Traditional Chinese chat Simplified characters are converted with the built-in character
   pairs (`metrics.simplified_to_traditional`; OpenCC was not needed so far).

**Speed without a GPU** (decision D24). Ollama skips re-reading a prompt whose beginning is unchanged since the last call. New examples for every
message change the system message, so the whole prompt (about 300 tokens with 6 examples) is read again each time. Measured with qwen3:8b on the CPU of a
16 GB PC with no NVIDIA GPU, on invented data: about 15 s to load the model for the first reply, then 9-15 s per message to read the prompt, about 2 s
to write the reply. With the examples kept for the whole conversation, only the new turns are read: about 1.5 s per message.
So the setting `examples_refresh` is `auto`: `turn` (new examples for every message, the best match) on a PC with an NVIDIA GPU, `start` (examples
chosen for the first message and kept until `/clear`) without one. `eval-generate` and `blind-test` always pick per reply, because each test
conversation is separate. `chat --timing` shows the speed of every reply.

**Index** (`index.py`, `chatsim index PERSON [--role them|me|both] [--rebuild]`, decision D25): one SQLite file per person. Per exchange it stores an id
(a hash of role, context text, reply and time), the role, the reply time and the unit-length float32 vector of the context text, and **no text**
(a test checks this). Running it again embeds only new exchanges and deletes those that are gone (e.g. after a re-import).
A different embedding model, vector size, speaker labels or query length starts it over, because vectors of different models cannot be compared (D3).
Search is brute-force cosine in pure Python (`math.sumprod`); the vectors are loaded once when a chat starts, and only the query is embedded per search.
`numpy` is not needed unless a person's chat grows very large.

**Evaluation runs** (`eval-generate`, `blind-test`) search only replies from before the test period (`before` = the split cutoff), so a test reply
can never be its own example. The index holds every exchange (it is built for chatting); the cutoff is applied when searching, so an evaluation needs no
separate index. The roadmap asked that evaluation "never index the test split": this meets that goal, and a test checks that every example comes from before the cutoff.

Risks still open: replies are often very short, so the previous turns matter more than any "personality" description;
stickers and photos that text cannot express (Q6); and how well the small tiers (qwen3:1.7b, 4b) follow the examples (not measured yet).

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
  Use a well-known library (`cryptography`: AES-GCM + scrypt) or the `age` tool; do not invent cryptography. Python's standard library has
  scrypt (`hashlib.scrypt`) but no authenticated cipher, so packs need one of the two, and installing it needs the owner's OK (P6-1 waits for it).
  Per-PC settings (P6-2) are done: `<vault>/settings.json`, never in packs.
* Packs must not be stored in company-managed cloud folders (OneDrive/SharePoint at work). Use a USB drive or a personal storage the owner trusts.
* Model files, API keys and settings are per PC and are not in packs.
* Importing a pack into a vault that already has the person merges by message key, like importing another export.

## 10. Privacy and safety rules the design relies on

* Chats are private data about the owner **and the other person**. Nothing leaves the PC except local calls to Ollama (127.0.0.1) and model downloads the owner asked for.
  The program refuses an Ollama address that is not this PC unless the owner sets `allow_remote_ollama` (decision D26), and it never downloads a model itself (`doctor` prints the `ollama pull` command).
* The program only shows suggestions and simulated replies to the owner; it never sends messages anywhere. The live conversation in `chat` is not saved.
* Test data is invented. Commands that manage data print counts and ids, never message text (there is a test for it).
  Two commands show chat text on purpose, to the owner at the keyboard: `chat` (the simulated replies) and `blind-test` (real past conversations
  next to generated replies). AI agents never run them, or `eval-generate` (its output file holds generated text), on real data (AGENTS.md, rule 1).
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

* Is `qwen3-embedding:0.6b` good enough on short Chinese chat, or is `bge-m3` better? Neither is installed on the development PC yet (a download needs the owner's OK).
  How to decide (P4-4): build the index with each model (`chatsim settings embedding_model TAG`, then `chatsim index PERSON --rebuild`), run
  `eval-generate` and `eval-style` for both on the same person, run `blind-test`, and keep the better one in `config/tiers.json`.
  Until then lexical search is used, which works without any model.
* Answered (2026-12-31): `think: false` on `/api/chat` works on Ollama 0.40.26 for qwen3:8b and qwen2.5:7b. The program uses only the native API, not the OpenAI-compatible one.
* How many examples suit the small tiers (qwen3:1.7b/4b)? The table guesses 4 and 3; measure with `eval-style` on a PC of that tier.
* Best way to handle photos and stickers in replies: skip, or let the model emit `[sticker]`? Today the examples show `[sticker]`, so the model may copy it (Q6, ask the owner).
* Does Ollama's `ADAPTER` line load a LoRA trained on the chosen Qwen base? Ollama's adapter import was documented for only some model families, so test it
  on the installed version at the start of P5-1. If it does not work, the fallback is a merged model per person (several GB each) instead of a small adapter.
