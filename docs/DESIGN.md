# DESIGN

Status (2027-01-01): P1-P4, P6 (packs, per-PC settings, `chatsim setup`, `chatsim uninstall`), P7 (local web page with import, settings and the
person tools; desktop window with model management), P8-1 (LINE phone importer), P8-3 (Telegram and WhatsApp importers, section 19), P8-4 (group chats, section 18)
and P8-5 (ask the chat, section 20) are implemented and tested.
P5 (fine-tuning; toolchain and recipe in `docs/TRAINING.md`) is design only; the rest of P8 is described in `docs/ROADMAP.md`.
How data moves from an export to a reply, with every file's format: `docs/DATA_FLOW.md`. Keep this file true. When a decision changes, edit it here and add a line to the decision log in `AGENTS.md`.

## 1. What the program does

1. **Import** a chat export (LINE for PC or phone, Telegram, WhatsApp; section 19) and save it as a *person* in a private folder, the vault.
2. **Simulate**: pick a saved person, type a message, get the reply that person would plausibly send (core mode).
   A switch can flip the direction ("suggest my own reply", secondary). Also: ask questions about a chat (section 20), chat statistics.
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
    datasets/                 (P2) <role>-<split>.jsonl + .meta.json (a group member: them-member<N>-<split>), rebuildable
    index.sqlite              (P4) embedding vectors (no text), rebuildable
    evals/                    (P4) candidates-<role>-<time>.jsonl + .meta.json, blind-tests.jsonl (scores only)
    adapters/<base-slug>/vNNNN/   (P5) LoRA adapters and manifests
```

Settings (`settings.py`, `chatsim settings KEY VALUE`): `ollama_url` (default `http://127.0.0.1:11434`; an address that is not this PC
is refused unless `allow_remote_ollama` is true, because chats would leave the PC, decision D26), `tier`, `chat_model`, `embedding_model`,
`examples`, `examples_refresh`, `temperature` (0.8), `max_reply_tokens` (120), `live_turns` (8), `timeout_s` (300),
the resource settings `cpu_threads` (0 = Ollama decides) and `keep_alive` (`10m`) (section 7, decision D30), and `preload` (true: load the chat
model in the background when a conversation opens, section 6, decision D38) and `time_in_prompt` (true: the date and time in the
prompt, section 6, decision D40).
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
* Stats and logs use the roles `me` (vault owner) and `them` (saved person), never names; in a group chat `me` and `member1`, `member2`, ...

`person.json` fields: `schema_version`, `id`, `kind` (only in a group chat: `"group"`, section 18), `display_name` (the other person,
or the group's name), `me_name`, `participants` (every sender; in a group new members are added at the end), `source_format`,
`parser` (importer name and version, e.g. `line_pc-v3`), `redaction_profile`, `created`, `updated`, `first_ts`, `last_ts`,
`counts` (`total` + per kind), `imports[]` (sha256, bytes, format, parser, parsed, added, duplicates, dropped_empty, system_events,
events (skipped notices by type), redact_mode, redactions, at), and `note` when the owner wrote one (`chatsim note`, at most 500
characters, decision D40). The note is the owner's text about a real person: private like the messages, never printed by agents.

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

**What can move to another PC** (the owner's question: is trained data portable, and can another model use it or keep training?).
The saved messages are the source of everything else. Everything below them can be rebuilt from them, so nothing is lost when a PC uses another model.

| Item | Travels? | With another model? |
|---|---|---|
| Messages (`person.json`, `messages.jsonl`) | Yes, in a pack (section 9) | Yes. Any chat model can use them as examples, and any base model can be trained on them. |
| Datasets (`datasets/*.jsonl`) | Not packed: `export-finetune` rebuilds them from the messages in seconds | Yes (plain text) |
| Embedding index (`index.sqlite`) | Yes, in a pack, when both PCs use the same embedding model (the same everywhere by default, D3) | The chat model does not matter. With another embedding model, `chatsim index PERSON` rebuilds it (seconds to minutes). |
| LoRA adapter (P5) | Yes (tens of MB; packs will carry them in P5) | Only with the exact base it was trained on (e.g. `qwen3:8b`): it changes that model's weights and means nothing to another model, like a patch for one firmware version. On a PC with the same base it can be used, and trained further on new chats. A PC with another base (e.g. `qwen3:14b`) trains its own adapter from the same messages. |
| Chat and embedding models | No: each PC downloads its own (`chatsim setup`) | - |
| Settings (`settings.json`) | No: they describe one PC | - |

So a person can be trained once per base model. A fixed chat model per PC (`chatsim setup --model TAG` or `chatsim settings chat_model TAG`) keeps that PC's adapters valid when the tier table changes.

Tier table (from the owner's other project): NVIDIA GPU 22 GB+ or 30 GB+ RAM -> qwen3:30b; GPU 11 GB+ -> qwen3:14b; GPU 6 GB+ or 12 GB+ RAM -> qwen3:8b; 7 GB+ RAM -> qwen3:4b; otherwise qwen3:1.7b.
Each tier also sets `examples`, the number of real example replies put into the prompt (10, 8, 6, 4, 3): on a CPU every prompt token is waiting time.
Keep the table in config, not in code: model families change quickly (qwen3.5 tags already exist) and the owner's choice should be re-tested on the evaluation set.

Hardware detection (`hw.py`, shown by `chatsim doctor`): RAM from the operating system (Windows `GlobalMemoryStatusEx`, Linux `sysconf`), NVIDIA VRAM from
`nvidia-smi` when it exists. Other GPUs (Intel, AMD) are not counted, so such a PC is placed by its RAM and the chat model runs on the CPU.
A RAM limit counts as met within 0.5 GB, because the system reports a little less than is installed (a 12 GB PC shows about 11.8 GB).
Which model is used: a command-line option (`--model`, `--examples`) or a switch in the window or with `/model` (this run only) beats `settings.json`
(`chat_model`, `tier`, `examples`), which beats the tier. Section 16 describes changing the model while the program runs (D34).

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
4. **Prompt** (`simulate.build_messages`): the system message is the role's prompt (`prompts.py`), then the context lines
   (`prompts.context_lines`, D40: the date and time, and the owner's note), then the examples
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

**Warm-up** (decision D38, setting `preload`, on by default). Without a GPU, loading the chat model is most of the first reply. So when a conversation
opens (window, web page, terminal `chat`) and after a model switch, chatsim loads the models in the background while the owner reads and types
(`Simulator.start_warm_up`):
1. the embedding model, when the examples are found by meaning (a tiny `/api/embed` request);
2. the chat model, with a request that holds only the system prompt and asks for one token.

That request uses the reply's options, because another `num_thread` would make Ollama load the model again. Every prompt of this role starts with that
system prompt, so Ollama keeps what it read and the first reply does not read it again. A model that is already in memory is left alone.
A reply asked for while the warm-up still runs waits for it: it would have to wait for the load anyway, and two requests at once would share the CPU.
Nothing is loaded when `keep_alive` is `0` or `preload` is false. Measured on invented data (qwen3:8b on the CPU, 6 examples by word overlap):
the first reply took 23.3 s without the warm-up (12.9 s loading, 9.7 s reading the prompt); 6.5 s when the owner took 20 s to type;
20.1 s when the owner sent the message after 5 s (it waited for the load, and still came about 3 s sooner overall).

**Index** (`index.py`, `chatsim index PERSON [--role them|me|both] [--rebuild]`, decision D25): one SQLite file per person. Per exchange it stores an id
(a hash of role, context text, reply and time), the role, the reply time and the unit-length float32 vector of the context text, and **no text**
(a test checks this). Running it again embeds only new exchanges and deletes those that are gone (e.g. after a re-import).
A different embedding model, vector size, speaker labels or query length starts it over, because vectors of different models cannot be compared (D3).
Each batch of 32 texts is saved as soon as it is embedded (decision D39). The newest replies of the simulated side come first and the owner's
replies (`me`) last, so a build that stops (window closed, Ctrl+C, Ollama gone) keeps its work, and the next `index` goes on from there.
While a build has work left, the index's `meta` table holds `pending` (items still to embed), written with each batch and removed at the end;
`EmbeddingIndex.unfinished()` reads it, so chatsim knows after a restart, even after the PC was turned off, that a build did not finish (decision D45).
`build(stop=...)` pauses after the current batch (the window's and the page's Pause button). The setting `resume_index` says what happens when the
window or the page opens with an unfinished index: `ask` (default; the window asks, the page shows "Go on"), `auto` (goes on by itself, one person
after another), `off` (only Build index).
Embedding is the slow part: about 5 to 9 texts per second on this PC's 4-core CPU (about 16 tokens per text). The batch size (16 to 128) and Ollama's
thread count made no real difference, and each change of `num_thread` reloads the model. So a chat with 20,000 exchanges takes 40 to 70 minutes here.
Search is brute-force cosine in pure Python (`math.sumprod`). The vectors of the role are read once when a conversation opens (only that role's rows,
about 0.25 s for 12,000 replies). Each search embeds the query and compares it with every vector: about 0.3 s for 12,000 replies of 1024 numbers
(invented data, this PC; the query's vector is turned into Python floats once, `index.query_vector`, which saved 15%: `math.sumprod` otherwise
converts each of its numbers again for every stored vector). Without a GPU the examples are picked once per conversation (D24), so this cost comes once; with a GPU it comes with every message.
`numpy` would make the comparison much faster. It is not used: it needs the owner's OK, and its Windows wheel bundles compiled libraries whose licenses
must be checked first (rule 4). Consider it when a chat has tens of thousands of replies and a GPU PC picks examples for every message.
`Person` works out the sessions once and shares them with the copies made for each group member, so the exchanges of a role take about 20 ms
after the first (instead of about 180 ms each, measured on 29,000 invented messages).

**Where the time goes** (2027-01-01; an invented LINE chat of 14,606 messages over four years, this PC, the stub Ollama, so only chatsim's own work
counts): reading and checking the export 0.6 s, saving it 0.1 s; loading the person 0.1 s; statistics 0.2 s; opening a conversation 0.3 s with word
search and 0.4 s with the index (it reads the vectors); picking examples 0.04 s by words and 0.2 s by meaning; finding the parts for `ask` 0.4 s by
words and 1.2 s by meaning (about 0.4 s of it works out each passage's id to find its vector, the rest compares the vectors and the words).
Ollama's own work (loading the model, reading the prompt, writing the reply) takes seconds, so none of these steps needs more code now.

**Evaluation runs** (`eval-generate`, `blind-test`) search only replies from before the test period (`before` = the split cutoff), so a test reply
can never be its own example. The index holds every exchange (it is built for chatting); the cutoff is applied when searching, so an evaluation needs no
separate index. The roadmap asked that evaluation "never index the test split": this meets that goal, and a test checks that every example comes from before the cutoff.

**Embedding models compared** (P4-4, decision D31; 2026-12-31, invented data only, this PC's CPU). Invented chat lines were paired with a paraphrase
written with other words. For each paraphrase the search had to find its partner among all candidates; the table gives how often the partner came first
(top-1) and the mean reciprocal rank (MRR: 1.0 = always first, 0.5 = on average second).

| Test | Word overlap (TF-IDF) | `qwen3-embedding:0.6b` | `bge-m3` |
|---|---|---|---|
| One-line queries, 30 pairs | 20% (MRR 0.35) | 83% (MRR 0.91), 4.1 s for 60 texts | 93% (MRR 0.97), 2.9 s |
| Two-turn queries (what `index` stores), 20 pairs | 55% (MRR 0.60) | 100% (MRR 1.00), 4.8 s for 40 texts | 95% (MRR 0.97), 2.8 s |

Both embedding models find the meaning even when no word is shared, which word overlap cannot. Indexing about 300 invented exchanges took 37 s with
`qwen3-embedding:0.6b` and 29 s with `bge-m3`, model loading included; both give 1024 numbers per vector. The default stays `qwen3-embedding:0.6b`:
it is half the download (0.6 GB instead of 1.2 GB) and did best on the two-turn queries the program actually sends. These are small invented tests.
The final choice is made on the real chat, by the owner, with `eval-generate`, `eval-style` and `blind-test` (section 13).

**Context lines** (decision D40, built 2027-01-01 from the ideas list). After the system prompt come up to two lines:
* the date and time, e.g. `現在是 2026-03-06（星期五）23:05。` / `It is now Friday, 2026-03-06, 23:05.`, so a reply fits the time
  of day ("good night" at 23:00). Setting `time_in_prompt` (default true). Without a GPU (`examples_refresh` `start`) the time is fixed
  with the examples at the first message and kept until `/clear`, so the start of the prompt stays the same and Ollama's cache still works;
  with a GPU it is read for every message. `eval-generate` and `blind-test` give the time of the held-out reply, not today's.
* the owner's note about the chat, e.g. `關於這段對話的背景：大學同學，講話很直接` (`chatsim note PERSON "TEXT"`, or Person > Note about
  this person… in the window; stored in `person.json`, carried in packs; a merge from a pack takes the pack's note only when this PC has none).

`export-finetune` writes the same lines into every record (each with its own reply's time, and the note), and its `.meta.json` says
which (`"prompt": {"time": true, "note": false}`), so a fine-tuned model sees at chat time what it was trained with (D22).

**Another reply** (`/regen`, the window's button, the web page): the temperature is 0.2 higher than the setting (at most 1.5), so the
new answer differs more from the one it replaces (`simulate.REGEN_STEP`).

Risks still open: replies are often very short, so the previous turns matter more than any "personality" description;
stickers and photos that text cannot express (the owner kept placeholders like `[sticker]` in replies, Q6); and how well the small tiers (qwen3:1.7b, 4b) follow the examples (not measured yet).

## 7. Route B: fine-tuning (P5)

Planned right after retrieval works and the evaluation harness exists (the owner asked for it).

* **Data**: P2 exports exchanges as chat-format JSONL (`system` + context turns as `user`/`assistant` + the person's reply as the final `assistant`).
  The person is `assistant`, the owner is `user`. Bubbles of one turn are joined with a newline; the runtime splits on newlines (decision D10).
* **Method** (toolchain, pins and recipe: `docs/TRAINING.md`, decision D35): LoRA or QLoRA with TRL + PEFT on the publisher's original weights of the base
  that the target PCs run (e.g. `Qwen/Qwen3-8B` for `qwen3:8b`), in a separate environment `.venv-train` that only the training PC has.
  The starting recipe needs about 8-10 GB of GPU memory for an 8B base, 12-16 GB is comfortable; bigger bases need more. Training needs more memory than answering, so train on the strongest PC with an NVIDIA GPU (Q3: which one?).
  Training stays on the owner's PCs: renting a GPU would send the (redacted) chats to another company, which rule 2 excludes unless the owner explicitly decides otherwise.
* **Hardware reality**: a PC without an NVIDIA GPU (like the development PC) would need days for one training run and would be busy all that time,
  so the program will not offer training there. Such a PC still uses adapters trained elsewhere, if it runs the same base model.
* **Output**: `adapters/<base-slug>/vNNNN/` with the adapter files and `manifest.json` (base tag and digest, dataset hash, parameters, date, evaluation scores). Never overwrite an older version.
* **Serving**: an Ollama Modelfile with `FROM <base tag>` and `ADAPTER <path>`, then `ollama create chatsim-<person>-vNNNN`, if Ollama accepts the adapter for the base's
  model family (directly or converted to GGUF with llama.cpp); otherwise a merged model per version. Ollama advises adapters that are not QLoRA for its `ADAPTER` line,
  so a QLoRA adapter may need the merged way (TRAINING.md section 8). A mismatch between the base the adapter was trained on and the `FROM` model gives erratic output, so the program checks the tags before activating.
* **Gate**: an adapter is used only if it beats the retrieval baseline on the held-out data (P2 metrics + a blind test). Otherwise keep route A.
* Retrieval and fine-tuning can be combined (adapter model + retrieved examples).

**Training must not disturb normal use** (decision D30; the owner: "not broken the normal computer use, run in background, or the fixed model, adjust the resource occupy").
To be built in P5; the chat side exists today.

* **Separate background process** (a later `chatsim train PERSON`): it runs at low priority (Windows "below normal" or "idle" priority class,
  `nice` on Linux), so programs the owner uses get the CPU first, and a closed terminal does not stop it.
* **Limits per PC** (in `settings.json`): GPU memory (VRAM) share, CPU threads, batch size. Three ready profiles: `light` (small batch, half the
  threads, for use while working), `balanced` (default), `full` (everything, e.g. at night).
* **Checkpoints**: the adapter is saved every few minutes of training, so `pause`, `stop` and a crash lose at most that much; `resume` continues
  from the last checkpoint. An optional time window (e.g. 23:00-07:00) starts and pauses training by itself.
* **Chat during training**: on one GPU, the chat model and the training compete for memory. The program warns, and can pause training while a chat is open.
* **Fixed base model**: training always uses the base model fixed for that PC (`chat_model`), because an adapter works only with its base (section 5).
* **Chat today**: `cpu_threads` limits the CPU threads Ollama uses for chatsim (fewer threads keep the PC responsive, replies get slower);
  `keep_alive` frees the model's memory after a pause (`0` = at once, default `10m`). Both are sent with every request; they apply to the models chatsim loads.
  `preload` (default true) loads the chat model as soon as a conversation opens, so its memory is used from then on; false loads it at the first message (D38).

## 8. New chats after training (the owner's question)

| Route | When a newer export arrives | Cost |
|---|---|---|
| A, retrieval | `chatsim import` merges it (duplicates skipped); `chatsim index` embeds only the new exchanges. Works at once. | seconds to minutes, no GPU |
| B, fine-tune, default | Retrain from scratch on all cleaned data (old + new) and save a new adapter version. | minutes to hours on a GPU. Simplest and safest while datasets are small. |
| B, fine-tune, continue | Keep training the latest adapter on the new data plus a sample of old data (replay) with a lower learning rate. | cheaper, but can drift or forget; keep the old version for rollback and compare. |

Suggested policy: retrain when the new exchanges are at least 20% of the training set or at least 1,000, or monthly, whichever comes first.
Every version is evaluated on a time-based hold-out (the most recent part of the chat) before it is activated.

## 9. Moving people between PCs (P6)

* Code travels by git. The vault never does. A new PC is prepared with `chatsim setup` (section 14, `docs/NEW_PC.md`).
* A person travels as an **encrypted pack** (`pack.py`, decision D29): `chatsim pack PERSON --out FILE` on the old PC, `chatsim unpack FILE` on the new one.
  * **Contents**: a zip with `manifest.json` (person id, message count, parser, redaction profile, index model, a SHA-256 per file), `person.json`,
    `messages.jsonl` and, unless `--no-index`, `index.sqlite`. Adapters will be added in P5 (only usable where the same base model runs).
  * **Encryption**: AES-256-GCM (authenticated: any change to the file makes `unpack` fail, and nothing is saved) with a key made from the owner's
    passphrase by scrypt (n=2^17, r=8, p=1, a random salt per pack: about 0.8 s and 128 MB per guess, so guessing is slow).
    The file starts with `CHATSIM-PACK`, the header length and a small JSON header (format, key settings, nonce); the header holds nothing private,
    not even the person id, and is authenticated too. The library is `cryptography` (installed into `.venv` by setup); no home-made cryptography.
  * **Passphrase**: at least 10 characters, typed at a hidden prompt (twice when packing), never on the command line (shell history). The text is
    normalised (Unicode NFC), so the same passphrase typed on another PC or keyboard gives the same key. A lost passphrase cannot be recovered.
  * **Where**: `pack` refuses a folder inside a git working tree and company-managed cloud folders (OneDrive for work or school, SharePoint).
    Use a USB drive or a personal storage the owner trusts. It does not replace an existing file without `--force`.
  * **Unpack**: a new person is copied (and gets an import entry `format: pack`); a person who is already saved is merged by message key through
    `Vault.add_import`, like another export, so the redaction-profile and parser checks apply. The index is copied only if it was built with this
    PC's embedding model and the PC has no index for the person yet; otherwise `chatsim index PERSON` builds or updates it. `--person ID` saves under another id.
* Model files, API keys and settings are per PC and are not in packs. Per-PC settings (P6-2): `<vault>/settings.json`.

## 10. Privacy and safety rules the design relies on

* Chats are private data about the owner **and the other person**. Nothing leaves the PC except local calls to Ollama (127.0.0.1) and model downloads the owner asked for.
  The program refuses an Ollama address that is not this PC unless the owner sets `allow_remote_ollama` (decision D26). Only `chatsim setup` downloads
  (Ollama, models, Python packages), and it asks before each step (D28); `doctor` only prints the `ollama pull` command.
* The program only shows suggestions and simulated replies to the owner; it never sends messages anywhere. The live conversation in `chat` and `ui` is not saved.
* Test data is invented. Commands that manage data print counts and ids, never message text (there is a test for it).
  Three commands show chat text on purpose, to the owner at the keyboard: `chat` and `ui` (the simulated replies) and `blind-test` (real past conversations
  next to generated replies). AI agents never run them, or `eval-generate` (its output file holds generated text), on real data (AGENTS.md, rule 1).
* The web page (section 15) listens on 127.0.0.1 only and needs the random token of the address it opened; it loads nothing from the internet.
* Packs are encrypted and authenticated, and are refused inside git folders and company cloud folders (section 9).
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

* Is `qwen3-embedding:0.6b` good enough on the real chat, or is `bge-m3` better? Both are installed on the development PC and were close on invented
  paraphrases (section 6, D31); the default stays `qwen3-embedding:0.6b`. How the owner decides on the real chat: build the index with each model
  (`chatsim settings embedding_model TAG`, then `chatsim index PERSON --rebuild`), run `eval-generate` and `eval-style` for both on the same person,
  run `blind-test`, and keep the better one in `config/tiers.json` (the same on every PC, D3).
* Answered (2026-12-31): `think: false` on `/api/chat` works on Ollama 0.40.26 for qwen3:8b and qwen2.5:7b. The program uses only the native API, not the OpenAI-compatible one.
* How many examples suit the small tiers (qwen3:1.7b/4b)? The table guesses 4 and 3; measure with `eval-style` on a PC of that tier.
* Photos and stickers in replies: the owner kept the default (2026-12-31, Q6): the examples show `[sticker]` and `[photo]`, so a reply may contain them.
* Does Ollama's `ADAPTER` line load a LoRA trained on the chosen Qwen base? Ollama's adapter import was documented for only some model families, and its guide
  advises adapters that are not QLoRA. The smoke test on the training PC tries the three ways of TRAINING.md section 8 (adapter line, GGUF adapter, merged model)
  and records the one that works. The fallback, a merged model, costs several GB per version instead of a small adapter.
* Training tool: chosen on paper in P5-1 (D35: TRL + PEFT + transformers + bitsandbytes, which run on Windows directly). The first run on the training PC
  confirms it (TRAINING.md section 11); a Linux subsystem (WSL) would be new software and needs the owner's OK.
* Does `cpu_threads` (Ollama's `num_thread`) make Ollama reload a model that is already loaded with another value? If the owner changes it often, measure it with `chat --timing`.

## 14. Setting up a PC (`chatsim setup`, `setup_pc.py`)

`chatsim.bat setup` (Windows) or `python3 run_chatsim.py setup` (Linux) runs it (decision D28; one launcher, D44). It checks this PC and asks before every change;
`--check` only reports, `--yes` answers yes to every question, `--model TAG` fixes this PC's chat model, `--no-models` skips the model downloads,
`--skip-tests` skips the test run. Steps, in order:

1. **Python**: 3.10 or newer (otherwise it stops: install it from python.org).
2. **Device**: RAM, NVIDIA GPU and VRAM (`hw.py`), the tier and its models, and whether the disk has room for the models (`download_gb` in `config/tiers.json`, plus 2 GB).
   Without an NVIDIA GPU it says that replies run on the CPU and that training is not practical on this PC.
3. **Python packages**: creates `.venv` in the code folder (git-ignored; the system Python is not changed) and installs the pinned `requirements.txt`
   (today `cryptography`, for packs). `run_chatsim.py` then runs every command in `.venv` by itself, except `uninstall`; with no `.venv`, or one without its Python, it stays with this PC's Python (`CHATSIM_NO_VENV=1` turns the switch off).
4. **Ollama**: if it answers, fine. If it is not installed: on Windows with winget it offers `winget install --id Ollama.Ollama --exact`
   (the official package, installed for this user only, no administrator rights); on Linux it prints Ollama's install command, which needs
   administrator rights that chatsim never uses. If Ollama is installed but not running, it offers to start it, then waits up to 30 s.
   A remote `ollama_url` is only reported, never changed.
5. **Models**: `ollama pull` for the tier's chat model and the embedding model, with their sizes in the question.
6. **Git**: turns on the privacy check before each commit (`core.hooksPath .githooks`) and warns, without printing it, when the commit e-mail is not a GitHub noreply address (D17).
7. **Tests**: runs the test suite with the `.venv` Python.

Each step ends as `ok`, `done` (changed now), `todo` (with what is still needed) or `skipped`; the summary lists every `todo` and the exit code is 1 while any is left.
When a step fails because a security program blocked it, setup says to stop and ask IT (command, message, time) instead of trying other ways (AGENTS.md, rule 5).

## 15. Web page (`chatsim ui`, `webui.py`, `ui/index.html`)

`chatsim ui` (or `chatsim.bat ui`) starts a small web server on 127.0.0.1 and opens the page in the default browser (decision D27); `--no-browser` only prints the address,
`--port N` picks the port (default: any free port). Ctrl+C in the terminal stops it. The page shows the saved people, the chat model, tier, CPU/GPU and Ollama status,
a mode switch ("Simulate them" / "Suggest my reply"), "Another reply" (`/regen`), "New conversation" (`/clear`) and an optional speed line per reply.
Enter sends; Shift+Enter starts a new bubble; while a Chinese input method is composing, Enter belongs to the input method.
Since D43 the page also does what the desktop window does, except models and packs: **Import a chat…** (the window's three steps: the file, which name
is you, the id; it asks for both full names or for the date order when the file needs them, and before it adds a different chat to a saved person, D20),
**Settings…** (the window's fields in two groups), and **⋯** next to a person: Ask about the chat (D42), Statistics, Note (D40), Example index (build or
rebuild; the progress shows in the left column) and Remove. Model downloads and packs stay in the window and the terminal.

* **Server**: Python's `http.server` (no package), one thread per request. The work is done by `app.Core`, the code of the desktop window (D32):
  a conversation is a `simulate.Conversation` (the class `chat` uses), an import goes through `importing.prepare_import`/`save_import`, settings through
  `Core.save_settings`. Up to 20 conversations are kept in memory (the oldest is dropped). Only what the owner saves is written: an import, the index,
  a note, settings, or a removal.
* **Import**: the page sends the export file's bytes (`POST /api/import/upload`, at most 200 MB; the page checks the size first). The server keeps at
  most two such files in memory, under a random id, until they are saved, and never writes them to disk: like `chatsim import`, only the redacted
  messages are saved (D6). `importing.read_export`, `sniff_file` and `prepare_import` take a path or bytes.
* **One job at a time**: only one import, index build or removal runs at a time; a second one is refused as busy until the first has finished. The index
  build streams its progress; Pause (`/api/index/pause`) or closing the page stops it and keeps what was embedded (D39, D45), so the next build goes
  on from there. The page asks before it closes during a build, and offers "Go on" at start for an unfinished index (setting `resume_index`).
* **After a change** (settings, an import into the open person, a new index) the page asks the server to rebuild the open conversation (`/api/reload`):
  new settings, messages and index, with what was said kept (`Core.rebuild_conversation`); the model loads again in the background (D38).
* **API** (JSON): `GET /api/state`, `GET /api/settings`; `POST /api/session` (person, mode, member), `/api/mode`, `/api/clear`, `/api/reload`;
  `/api/import/upload` (the file's bytes), `/api/import/read` (the file again, with both full names or the date order), `/api/import/save`;
  `/api/stats`, `/api/note` (without `text` it reads the note), `/api/remove` (the person, and the same id again as `confirm`),
  `/api/settings` (`{"changes": {key: text}}`, '' = automatic), `/api/index/pause`. `/api/send`, `/api/regen`, `/api/ask` and `/api/index` stream one JSON object per line:
  pieces (`{"bubble"}`, `{"text"}` or `{"progress": [done, total]}`), then `{"done": ...}` or `{"error": ...}`. An unexpected error is shown on the page
  ("Something went wrong (type): ..."), not printed in the terminal.
* **Safety**: the address that is opened carries a random token after `#`; the page keeps it in the tab's session storage and removes it from the
  address bar. Every API call must send it (compared in constant time); requests whose Host is not `127.0.0.1:PORT`/`localhost:PORT` (DNS rebinding)
  or whose Origin is another site are refused. Bodies are limited to 64 KB (an export file to 200 MB, read only after these checks), a message or a
  question to 4,000 characters. The page loads nothing from the internet and runs under a strict Content-Security-Policy (only its own script, with a
  random nonce per start, and no inline event handlers); chat text is inserted with `textContent`, never as HTML. The terminal prints only the address;
  requests are not logged.
* **Two saved chats with the same name** (for example a LINE PC and a LINE phone export saved as two people, D36): the list, the dialogs and the window
  show the id in brackets when it is not made from the name (`app.person_label`), so the right one is removed.

## 16. Desktop window and changing models (`chatsim gui`, `gui.py`, `app.py`, `catalog.py`)

A double-click on `chatsim.bat` (no arguments) starts `pythonw run_chatsim.py gui`: the window opens and no console stays open (decisions D32, D44). `run_chatsim.py` switches to
`.venv\Scripts\pythonw.exe` when it was started with `pythonw`. If the window cannot start, the error shows in a message box, because a program
started by a double-click has no console. `chatsim gui` works on Linux too (Tkinter; Debian/Ubuntu need `python3-tk`).

* **Layout**: people on the left (name, messages, "by meaning" when the index is ready, otherwise "by words"); on the right the conversation as bubbles
  (the person on the left, the owner on the right), the mode buttons ("Simulate them" / "Suggest my reply"), the Model box and "Models…".
  Enter sends, Shift+Enter starts a new bubble. "Another reply", "New conversation", "Copy reply" (or right-click a bubble), "Show speed".
  A status line shows the model, tier, CPU or GPU, the Ollama version and the example search model; when Ollama does not answer it offers "Start Ollama".
* **Import** (Import chat…): choose the file, the window reads it (format, names, message counts), the owner picks which name is them, the person id is
  proposed from the other name. The same checks as `chatsim import` (names cut at a space, another chat with the same name: D16, D20), because both
  use `importing.py`. Building the index afterwards is offered and on by default; without the embedding model the window offers the download first.
  An export dropped onto `chatsim.bat` (or a shortcut to it) reaches `chatsim gui FILE` (the batch file takes a first argument with a `\` that names an existing file for a dropped file), and the window opens the import with that file when it
  is ready. Dropping a file onto the open window would need the Tk extension tkdnd, which Python does not ship, so it is not offered.
* **Threads**: model calls, import, indexing and downloads run in background threads. Results go back through a queue that the main thread reads every
  40 ms; only the main thread touches widgets. Tk objects must also be *freed* by the main thread, or Python stops with "Tcl_AsyncDelete", so the window
  objects stay referenced until the program ends. A closed dialog and its widgets refer to each other, so Python frees them with its cycle collector,
  which can run in any thread. While the window is open, Tk passes such work to the main thread. When the window closes, it first runs a collection
  in the main thread; otherwise each Tk variable would wait in the background for a main thread that is itself waiting.
  A conversation number guards against late answers from a conversation that was closed meanwhile.
* **Warm-up** (D38): after a conversation opens or the model changes, the activity line shows "Loading MODEL in the background…", then
  "MODEL is ready" with the example search. Closing the window while the index is being built asks first; the finished part is kept (D39).
  Pause next to the progress bar stops the build after its batch; at start the window offers to go on with an unfinished index (D45).
* **Testing**: `app.Core` holds all logic without Tk and is tested with the stub Ollama; `tests/test_gui.py` drives the real window, hidden, and is skipped
  where Tk cannot open one.

**Changing models while the program runs (D34).** The Model box lists the installed chat models; choosing one applies from the next reply on, for this
run only. The conversation stays, so "Another reply" shows how another model answers the same message, and the old model's memory is freed. The terminal
chat has the same: `/model TAG`, `/models` (installed chat models) and `/examples N`.

The Models dialog (`catalog.catalog`) lists the installed models and the suggested ones: every tier's chat model and both embedding models. For each it shows:
* the size (installed size, or the download size from `config/tiers.json`);
* whether it is on this PC, and whether this PC runs it well (its tier is this PC's hardware tier or a smaller one);
* the speed measured in this run (tokens per second);
* a note ("this PC's default", "faster, simpler replies", "better replies, slower", "very slow on this PC").

Its buttons are Use now, Make default (saves `chat_model` or `embedding_model` in `settings.json`), Download… (asks first and shows the size; progress in
the status bar), Remove from PC… and Free memory. Whether a model writes replies or finds examples comes from Ollama's `/api/show` capabilities ("completion"
or "embedding"), with the name as a fallback. Closing the window frees the memory of the models chatsim used, all at once, unless `keep_alive` is `-1`.
Models loaded by other programs are left alone.

## 17. Removing chatsim (`chatsim uninstall`, `uninstall_pc.py`)

`chatsim.bat uninstall` (Windows) or `python3 run_chatsim.py uninstall` runs with the system Python: `run_chatsim.py` never switches to `.venv` for `uninstall`,
because a program running from `.venv` cannot delete `.venv` on Windows (decisions D33, D44). It asks before every removal; `--check` only lists, `--yes` answers yes. Steps, in order:

1. **Models** that chatsim uses: every tier's chat model, the embedding model and its alternative, and the models chosen in this PC's settings. They are
   removed through Ollama (`DELETE /api/delete`), so Ollama must be running; the question shows each size. Other models are listed and kept.
2. **Ollama**, only with `--ollama`, because other programs may use it: `winget uninstall --id Ollama.Ollama --exact` on Windows; on Linux it prints the
   official removal steps, which need administrator rights that chatsim never uses. Ollama's model folder with any other models stays.
3. **`.venv`** (the packages from `requirements.txt`), with its size in the question.
4. **Saved people and this PC's settings**, only with `--data`, after typing DELETE (or with `--yes --data`). Only `persons/` and `settings.json` are
   deleted; the vault folder and anything else in it stay. A pack made before keeps a copy.

The code folder stays: delete it by hand. Each step ends as `ok`, `done`, `plan` (`--check`), `keep` (the owner said no, or not asked for) or `TODO`;
the exit code is 1 while a TODO is left. Setup and uninstall are started from a terminal (`chatsim.bat setup`, `chatsim.bat uninstall`), so their
summary stays on the screen; a double-click on `chatsim.bat` opens the window instead (D44).

## 18. Group chats (P8-4, decision D37)

A group chat is saved like a person, with `"kind": "group"` in `person.json`. Chats between two people are unchanged (no `kind`).

* **Import**: `import FILE --me NAME --group` (the window ticks "A group chat" by itself when more than two people wrote). The id comes from
  `--person ID`, else from the group's name in the file's header (LINE phone export); a LINE PC export has no header, so it needs `--person`.
  Without `--group`, a file with more than two writers stops with a message that names both ways out (`--group`, or `--names` when a name
  was read wrongly). A group and a chat of two never mix in one saved id. A later export may bring new members: they are added at the end
  of `participants`, so the numbers of the others stay. The other checks are the same as for two people (D15, D20, D36).
* **Members**: everyone in `participants` except the owner, numbered from 1 in that order (`chatsim members ID` lists them).
  Numbers name members in files, stats and logs (`member3`, `them-member3-train.jsonl`, the index), so no name is written where an agent
  may read it (D11). Names are used only where the owner reads: prompts, the chat, the member list.
* **Whom to simulate**: one member at a time: `--as NAME` or `--as NUMBER` on `chat`, `export-finetune`, `eval-*` and `blind-test`;
  the member box in the window; a member list on the web page. Without a choice the window and the page take the member who wrote most.
  Role "them" is that member; role "me" ("suggest my reply") needs no member for datasets and evaluation, but a conversation always has
  one member on the other side.
* **Speaker keys** (`dataset.Person.key_of`): `me`, `them` (a chat of two) or `m<N>` (member N). They are the dialog keys in
  `retrieve.render_dialog` and the `role` column of the index, so one group index serves every member and holds no names.
  `chatsim index ID` indexes every member and you; `--as` limits it to one member.
* **Prompts**: a group has its own system prompts (`prompts._GROUP_SYSTEM`) that name the member being simulated. In examples, datasets and
  the live conversation each line of the others starts with the writer's name ("小華：..."); the simulated member's own lines have none.
  The same rendering is used for fine-tuning records (`dataset.to_chat` with `label_of`), so a model trained on a group sees at chat time
  what it saw in training. A name the model writes at the start of a reply line is removed (`simulate.label_pattern`).
* **Notices**: group notices (joined, left, invited, renamed) in the LINE phone export are lines without a sender and are skipped like
  other notices. Their exact form in both exports is not confirmed yet: a group sample with names and text changed is wanted (Q2).
* Not built: simulating the whole group (who writes next, and what). The owner can ask for it later; the speaker keys already allow it.

## 19. Importers (`importers/`; P1, P8-1, P8-3)

One module per app, registered in `importers/__init__.py`. `detect` asks every importer's `sniff` for a score from 0 to 1 and takes the
highest (at least 0.5). `parse(text, names, date_order)` returns a `ParseResult`: messages, participants, skipped notices by type, warnings
(never message text), `partner` (the chat's name when the file has one), `uncertain_names`, `date_order` and `uncertain_date_order`.

| Importer | File | Names | Dates | Format document |
|---|---|---|---|---|
| `line_pc` | LINE for PC, Save chat (`.txt`) | a space ends a name, so a name with a space may be cut: `--names` (D16) | day lines with the English weekday (D14) | `docs/LINE_PC_FORMAT.md` |
| `line_phone` | LINE on a phone, Export chat history (`.txt`) | between tabs, exact | day lines with the Chinese weekday | `docs/LINE_PHONE_FORMAT.md` |
| `telegram_json` | Telegram Desktop, one chat, Machine-readable JSON (`result.json`) | `from`, exact | ISO date and time, local | `docs/TELEGRAM_FORMAT.md` |
| `whatsapp_txt` | WhatsApp on a phone, Export chat (`.txt`; unzip first) | ends at `: ` | day or month first: from the file, else `--date-order` (D41) | `docs/WHATSAPP_FORMAT.md` |

Rules every importer follows:
* Notices that nobody typed (unsent or deleted messages, gifts, payments, group changes, forwarded messages) are skipped and counted by
  type (D18). Non-text content keeps a kind (photo, sticker, video, call, file) and is shown as a tag in prompts and datasets.
* Times are local and cut to the minute; `seq` numbers repeats in one minute (D7). A caption becomes a text message after its media.
* Each importer has a `version`, recorded as `parser` in `person.json` (D15); a person comes from one kind of export (D36).
* Whatever cannot be decided safely stops the import with advice instead of guessing: names cut at a space (`--names`), a date order
  that fits both ways (`--date-order`), a whole-account Telegram export, a zip file.

Adding an app: a module with `name`, `version`, `sniff` and `parse`; invented samples in `tests/samples.py`; a format document; tests that
the new importer gives 0 to the other formats and the others give 0 to it (`tests/test_telegram.py` and `tests/test_whatsapp.py` show how);
the importer's name in the window's `FORMAT_NAMES` (`gui.py`).

## 20. Ask the chat (`chatsim ask`, `ask.py`; P8-5, decision D42)

The owner asks a question about a saved chat ("我們什麼時候去台南？"); the chat model answers from the chat's own messages.

1. **Places.** Every two turns in a row inside a session is a place to look (the second turn names it). These are the
   same passages the example index embeds (the two turns before each reply, section 6), so a person with an index needs
   no second build: `ask` reads the stored vectors by place. Places without a vector (turns nobody replied to, or messages
   imported after the last `index`) are found by shared words only.
2. **Score.** By meaning: the cosine similarity of the question's vector and the place's vector, plus 0.3 x the shared-words
   score, so exact names and places count. Without a usable index (none, another embedding model, the model missing):
   shared words alone (TF-IDF over character pairs, as in `retrieve.py`), with the question words (什麼時候, 我們, what,
   when, ...) left out and places below 35% of the best score dropped, so common words do not pull in unrelated parts.
3. **Parts.** The best places, each widened to 4 turns before and after inside its session; parts never overlap; at most
   3 (`--parts`), shown in time order with a header such as `[1] 2026-03-20（星期五）21:00 到 21:04` and one line per
   bubble with the writer's name.
4. **Answer.** A system prompt (`prompts.ask_system`, Chinese or English like the chat) tells the model to answer only from
   the parts, briefly, to name the date, and to say so when the parts do not hold the answer. Temperature 0.3, at most 400
   tokens, the chat model of this run. When no place shares anything with the question, the model is not asked.
5. **Shown, never saved.** The window shows the answer and the parts under it; the terminal prints the dates of the parts
   (`--show` prints them whole). Like `chat`, this is chat text for the owner (rule 1).

Measured on an invented chat with qwen3:8b on this PC's CPU: a prompt of 230-330 tokens, an answer in 6-17 s with the model
loaded (30 s for the first, 12 s of it loading).

Person > Statistics… shows `chatsim stats` in the window (with a line saying who is "me", "them" or "member N"), now with
the messages per hour of the day (`per_hour`, "busiest hours").
