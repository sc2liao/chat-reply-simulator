# Data flow: from a chat export to a simulated reply, and on to fine-tuning

This file follows the data through chatsim, one step at a time. Each step says which command runs it, which code does it,
what it reads and writes, and what the files look like. Every example below was produced by chatsim from the **invented** sample
chat in `tests/samples.py` (rule 1: no real chat text in the repository).

Short version:

```
 chat export (LINE .txt, Telegram result.json, WhatsApp .txt; the owner's original, never changed)
   |  chatsim import            importers/ -> clean.py -> store.py
   v
 <vault>/persons/<id>/person.json + messages.jsonl          (the saved chat, redacted)
   |  read by every later step: turns -> sessions -> exchanges (in memory, clean.py)
   +--> chatsim export-finetune  -> datasets/<role>-<split>.jsonl + .meta.json   (fine-tuning input, P2)
   +--> chatsim index            -> index.sqlite                                 (vectors for example search, P4)
   +--> chatsim chat / gui / ui  -> prompt -> Ollama -> reply bubbles on screen  (nothing saved, P3/P7)
   +--> chatsim ask              -> parts of the chat + question -> Ollama -> answer on screen (nothing saved, P8-5)
   +--> chatsim eval-generate    -> evals/candidates-*.jsonl -> chatsim eval-style (numbers on screen)
   +--> chatsim blind-test       -> evals/blind-tests.jsonl (scores only)
   +--> chatsim pack             -> one encrypted .cpack file for another PC (P6)
   +--> (P5, planned) chatsim train -> adapters/<base>/vNNNN/ -> an Ollama model -> used by chat like any model
```

## 1. The export file (input)

| | |
|---|---|
| Made by | the owner: LINE PC "Save chat" or phone 設定 > 傳送聊天記錄 (README step 3); Telegram Desktop "Export chat history" as JSON; WhatsApp "Export chat" |
| Format | UTF-8 text. LINE PC: `docs/LINE_PC_FORMAT.md`; LINE phone: `docs/LINE_PHONE_FORMAT.md`; Telegram: `docs/TELEGRAM_FORMAT.md`; WhatsApp: `docs/WHATSAPP_FORMAT.md` (DESIGN section 19 compares them) |
| Rule | It is the owner's original: never changed, never copied into the vault or the repository (rules 1 and 9) |

Two invented lines in the LINE PC format (a day line, then `time name text`):

```
2026.03.02 Monday
20:10 小明 你有看到那個新聞嗎？
```

`chatsim sniff FILE` reads it and prints only counts and names: which format, who wrote, how many messages of each kind.

## 2. Parsing (`chatsim import`, `importers/`)

`importing.read_export` decodes the file (UTF-8 with or without BOM, or UTF-16; a zip file is refused with advice to unzip it). The window's
Import chat… and the web page's Import a chat… run the same steps; the page sends the file's bytes, which stay in memory and are never saved.
`importers.detect` asks every importer for a score
(`sniff`) and takes the best one; `parse` returns a `ParseResult` (`importers/base.py`):

| Field | Meaning |
|---|---|
| `messages` | `Message` objects in file order, `seq` still 0 |
| `participants` | every sender, in order of first appearance |
| `system_events`, `events` | notices nobody typed (unsent, gift, call notices...), skipped and counted by type (D18) |
| `warnings` | counts only, never text |
| `uncertain_names` | names that may be cut at a space: the import stops until `--names` is given (D16) |
| `partner` | the chat's name when the file has one (LINE phone header, Telegram `name`, WhatsApp iPhone encryption notice): the other person, or the group |
| `date_order`, `uncertain_date_order` | WhatsApp: how dates were read (`dmy`, `mdy`, `ymd`); when the file fits both day first and month first, the import stops until `--date-order` is given (D41) |

Each importer has a `version`; the saved chat records `parser` (`line_pc-v3`, `line_phone-v1`, `telegram_json-v1`, `whatsapp_txt-v1`) so a later import with another parser
version is refused instead of creating duplicates (D15).

## 3. Cleaning (`importing.prepare_import`, `clean.py`)

In this order (the order matters, AGENTS.md section 7):

1. Stop if the names are uncertain, if a file of more than two writers is not marked `--group`, or if `--me` is not a writer.
2. Drop `empty` messages.
3. **Redact** (`clean.redact_messages`, profile `standard-v2`): links become `<URL>`, e-mail addresses `<EMAIL>`, ID numbers `<ID>`,
   long digit runs (phone, card and account numbers) `<NUMBER>`. `--redact off` keeps them (profile `off`).
4. **Number repeats** (`clean.assign_seq`): identical messages (same minute, sender and text) get `seq` 0, 1, 2... This runs after
   redaction, because two different links in one minute both become `<URL>`.
5. Compare with the vault (`Vault.plan_import`): new or existing person, how many messages are new, and the D20 check
   ("looks like a different chat"). `--dry-run` stops here; nothing is written.

## 4. The vault (`store.py`)

Default `%LOCALAPPDATA%\chatsim` (Windows) or `~/.local/share/chatsim` (Linux); `chatsim where` prints it. Never inside the repository.

```
<vault>/
  settings.json                this PC's settings (section 12)
  persons/<id>/
    person.json                metadata
    messages.jsonl             the messages, one JSON object per line
    datasets/  index.sqlite  evals/  (adapters/, P5)     made by the later steps; all can be rebuilt from messages.jsonl
```

`messages.jsonl` (UTF-8, `\n` line ends, sorted by time; read it with `Vault.load_messages`):

```
{"ts":"2026-03-02T20:10","sender":"小明","text":"你有看到那個新聞嗎？","kind":"text","seq":0}
{"ts":"2026-03-02T20:11","sender":"小華","text":"哈哈哈","kind":"text","seq":0}
{"ts":"2026-03-02T20:11","sender":"小華","text":"我也是","kind":"text","seq":0}
```

* `ts`: local time to the minute (exports have no seconds and no time zone). `kind`: text, photo, sticker, video, call, file.
  For a non-text kind, `text` keeps the export's word (`Stickers`, `[貼圖]`), a call's duration, or a file's name.
* Identity of a message: `(ts, sender, text, seq)`. Importing an overlapping export adds only the messages whose key is new, so the same
  export can be imported twice safely (D7).

`person.json` (shortened):

```json
{
  "schema_version": 1, "id": "小華", "display_name": "小華", "me_name": "小明",
  "participants": ["小明", "小華"], "source_format": "line_pc",
  "parser": "line_pc-v3", "redaction_profile": "standard-v2",
  "counts": {"total": 110, "text": 110}, "first_ts": "2026-03-02T20:10", "last_ts": "2026-03-13T20:43",
  "imports": [{"sha256": "...", "bytes": 3554, "format": "line_pc", "parser": "line_pc-v3", "parsed": 110,
               "added": 110, "duplicates": 0, "system_events": 0, "events": {}, "redact_mode": "standard",
               "redactions": {"url": 0, "email": 0, "id": 0, "number": 0, "messages_changed": 0}, "at": "..."}],
  "created": "...", "updated": "..."
}
```

A group chat (D37) adds `"kind": "group"`; `display_name` is then the group's name or id, and `participants` grows when a later export
brings new members (added at the end). `"note"` holds the owner's note about the chat when there is one (`chatsim note`, D40).
An import of a WhatsApp export also records `"date_order"` (`dmy`, `mdy` or `ymd`) in its `imports` entry (D41).
The saved file never holds the raw export, only redacted messages (D6).

## 5. Turns, sessions and exchanges (in memory, `clean.py`, `dataset.Person.exchanges`)

Everything after the import starts from `messages.jsonl` and rebuilds these on the fly (they are never saved):

* **Turn** (`merge_bursts`): one sender's messages in a row, each at most 2 minutes after the previous one. `Turn.bubbles` are the
  texts; non-text messages show as `[photo]`, `[sticker]`, `[video]`, `[call]`, `[file]`.
* **Session** (`sessionize`): turns with less than 6 hours of silence between them.
* **Exchange** (`iter_exchanges`): a reply turn and up to 4 turns before it in the same session. A reply must hold typed text (a message
  that was only `<URL>` does not count, D21) and must answer someone else (openers and the replier's own follow-ups are skipped).

Roles: `them` = the saved person replies (simulate them), `me` = the owner replies (suggest my reply). In a group, `them` is the member
chosen with `--as` (or in the window), and the turns before a reply may come from any member.

In the sample above, `小明: 你有看到那個新聞嗎？` (20:10), then `小華: 哈哈哈` and `我也是` (both 20:11: one turn of two bubbles) make one
exchange for role `them`: context = 小明's turn, reply = 小華's two bubbles.

## 6. Datasets for fine-tuning (`chatsim export-finetune`, `dataset.py`)

```
chatsim export-finetune PERSON [--role them|me] [--split train|test|all] [--as MEMBER]
  -> <vault>/persons/<id>/datasets/<role>-<split>.jsonl  and  <role>-<split>.meta.json
     (group member N: them-memberN-<split>.jsonl)
```

* **Split by time** (`time_split`): the newest 10% of the replies (`--test-fraction`) are the test set, everything before is the training
  set; replies in the cutoff minute all go to the test set, so every test reply is later than every training reply (D23).
* **One line = one exchange** in the chat format that TRL, most fine-tuning tools and chat templates read: a system prompt, then the context
  as alternating `user`/`assistant` messages starting with `user`, then the reply as the last `assistant` message. The replier is the
  `assistant`. Bubbles of one turn are joined with a newline (D10). Example line (from the invented chat):

```json
{"messages": [
  {"role": "system", "content": "你在 LINE 上扮演「對方」，和「我」聊天。照對方平常的樣子回覆：……用繁體中文（台灣用語）。\n現在是 2026-03-03（星期二）20:19。"},
  {"role": "user", "content": "明天要上班嗎？"},
  {"role": "assistant", "content": "哈哈哈"},
  {"role": "user", "content": "等一下打給你可以嗎？"},
  {"role": "assistant", "content": "好喔\n要啊"}]}
```

  In a group, each line of a `user` message starts with the writer's name (`小華：好啊`), and the system prompt names the member.
* The system prompt comes from `prompts.system_prompt(role, language, speaker)`; chat time uses the same text (D22), so a model trained on
  these records sees the same instructions later. The language (`zh-Hant` or `other`) is detected from the chat.
  The context lines follow it as at chat time (D40): the reply's own date and time (setting `time_in_prompt`) and the owner's note, if any.
* `.meta.json` describes the file (no chat text, no names):

```json
{"format": "chat-messages-v1", "person": "小華", "role": "them", "split": "train", "context_turns": 4, "test_fraction": 0.1,
 "test_period_from": "2026-03-13T20:16", "counts": {"train": 41, "test": 4, "written": 41}, "language": "zh-Hant",
 "prompt": {"time": true, "note": false},
 "parser": "line_pc-v3", "redaction_profile": "standard-v2", "sha256": "<of the .jsonl>", "created": "...", "chatsim": "0.1.0"}
```

  A group adds `"group": true, "member": N`. `--out FILE` writes elsewhere, but never into a git working tree.

## 7. The example index (`chatsim index`, `index.py`)

Purpose: find past exchanges whose context is similar to the live conversation, so the prompt can show the person's real replies.

* What is embedded: the last 2 context turns of each exchange, one line per bubble with a speaker label, for example `我：好想睡覺`
  (labels `我`/`對方`, or `Me`/`Them`; in a group the members' names). The live conversation is rendered the same way when searching.
* The embedding model: `qwen3-embedding:0.6b` by default (`config/tiers.json`, the same on every PC, D3, D31), through Ollama's `/api/embed`.
* `index.sqlite` holds **no text and no names**:

```
meta(key, value)         format, model, dim, query_turns, labels (+ speakers in a group; + pending while a build is unfinished, D45)
items(id, role, reply_ts, vector)
  id       = first 32 hex characters of sha256(role, context text, reply text, reply time)
  role     = me / them, or me / m<N> for member N of a group
  vector   = float32 unit vector (1024 numbers for qwen3-embedding)
```

* Each batch of 32 texts is saved as soon as it is embedded, the newest replies of the simulated side first, the owner's (`me`) last (D39):
  a build that stops keeps its work, and the next one goes on from there. `pending` counts the items still to embed; the window and the page
  show "62% built" from it and offer to go on when they open (setting `resume_index`, D45).
* `index` only embeds exchanges that are new and deletes vanished ones (seconds after an import). Another embedding model, vector size,
  label set or query length starts over (`--rebuild` does it by hand). Without an index, word overlap (TF-IDF over character pairs) finds
  the examples instead (`retrieve.LexicalSearch`), so a person can be simulated right after the import.

## 8. A simulated reply (`chatsim chat`, `gui`, `ui`; `runtime.py`, `simulate.py`, `llm.py`)

1. Settings and hardware choose the chat model (`runtime.resolve`: command line > `settings.json` > the hardware tier). When the conversation
   opens, the models are loaded in the background while the owner types (`Simulator.start_warm_up`, setting `preload`, D38): a request with
   only the system prompt below and one token to write. The first reply waits for it if it is still running.
2. The example picker searches for the most similar past exchanges of the replier (6 by default, the tier's `examples`). On a PC without
   an NVIDIA GPU they are chosen once per conversation, so Ollama can reuse the prompt it has already read (D24).
3. The messages sent to Ollama's `/api/chat` (`think: false`, streamed, only to this PC's Ollama, D26). From the invented chat, with 2 examples:

```json
[{"role": "system", "content": "你在 LINE 上扮演「對方」，和「我」聊天。照對方平常的樣子回覆：……\n現在是 2027-01-01（星期五）21:30。\n\n以下是過去真實對話的例子（「對方」的回覆是要模仿的對象）：\n\n例 1\n對方：好啊～\n我：晚餐要吃什麼？\n對方：早點睡\n\n例 2\n我：晚餐要吃什麼？\n對方：我也是\n對方：有看到"},
 {"role": "user", "content": "晚餐要吃什麼？"}]
```

   The live conversation follows the system message as `user`/`assistant` messages (the last 8 turns, `live_turns`). In a group each `user`
   line starts with the writer's name (`我：晚餐要吃什麼？`).
4. The streamed answer is cut into bubbles at each line end. Speaker labels and wrapping quotes are removed; in a Traditional Chinese chat,
   Simplified characters are turned into Traditional ones; at most 5 bubbles.
5. The bubbles are shown. **Nothing is sent to anyone** (rule 3) and the conversation is not saved: it lives in memory until the window,
   page or terminal closes.

**Asking about a chat** (`chatsim ask`, Person > Ask about this chat…; `ask.py`, D42, DESIGN section 20) uses the same saved chat and the
same index, but writes nothing: the question is compared with every two turns in a row (by the index's vectors when it is usable, else
by shared words), the best three are widened to 4 turns before and after, and the chat model gets one user message with those parts and
the question. From the invented trip chat of `tests/test_ask.py`:

```
[1] 2026-03-20（星期五）21:00 到 21:04
小明：週六要不要去台南玩？
小華：好啊～我想吃牛肉湯
小明：那我們搭早上八點的高鐵
小華：好，我來訂車票

問題：我們什麼時候去台南？
```

The answer and the parts are shown to the owner; the parts carry real names, because only the owner sees them.

## 9. Evaluation (`eval-generate`, `eval-style`, `blind-test`; `metrics.py`)

* `chatsim eval-generate PERSON [--limit 50] [--as MEMBER]` replays held-out conversations of the test period and writes the model's
  replies to `evals/candidates-<role>-<time>.jsonl`, one `{"reply_ts": "2026-03-13T20:16", "reply": "bubble 1\nbubble 2"}` per line,
  plus a `.meta.json` (model, retrieval, examples, timing). Examples come only from before the test period.
* `chatsim eval-style PERSON --candidates FILE` compares style numbers (length, bubbles, emoji, endings, laughing, Traditional share) of the
  candidates, of the real test replies and of random older real replies, and prints a style distance (lower = closer). Nothing is written.
* `chatsim blind-test PERSON` shows a held-out conversation with the real and a generated reply in random order; the owner guesses.
  Only the score is saved, in `evals/blind-tests.jsonl`: `{"at", "role", "model", "retrieval", "examples", "rounds", "correct"}`.

These commands show or write chat text by design (for the owner): agents run them on invented data only.

## 10. Fine-tuning (P5, planned; details in `docs/TRAINING.md`)

```
datasets/them-train.jsonl (section 6)
  -> chatsim train PERSON  (planned; .venv-train with TRL + PEFT, QLoRA on an NVIDIA GPU, offline, low priority, stoppable)
  -> <vault>/persons/<id>/adapters/<base-slug>/vNNNN/   adapter_model.safetensors, adapter_config.json, manifest.json
  -> Modelfile (FROM qwen3:8b + ADAPTER <folder>, or a merged model) -> ollama create chatsim-<person>-vNNNN
  -> eval-generate / eval-style / blind-test against retrieval -> chat_model chatsim-<person>-vNNNN when it wins
```

The manifest records the base model and its digest, the dataset's sha256, the recipe, the seed and the scores. An adapter works only with
the exact base model it was trained on (D3). Waiting for Q3: which PC has an NVIDIA GPU.

## 11. Moving a person to another PC (`chatsim pack` / `unpack`, `pack.py`, D29)

```
CHATSIM-PACK\n | 4-byte header length | JSON header (format, scrypt salt and settings, nonce) | AES-256-GCM( zip )
zip: manifest.json (person, counts, parser, redaction profile, index model, sha256 per file), person.json, messages.jsonl, [index.sqlite]
```

The passphrase (at least 10 characters) is typed at a hidden prompt. `unpack` adds a new person or merges into a saved one by message key,
with the same checks as an import. Settings are never packed (they describe one PC).

## 12. Per-PC settings (`chatsim settings`, `settings.py`)

`<vault>/settings.json`, written only by `chatsim settings KEY VALUE`, the Settings of the window or the web page, or `setup --model`:

```json
{"chat_model": "qwen3:8b", "examples": 6, "cpu_threads": 4, "keep_alive": "10m", "preload": true, "time_in_prompt": true}
```

Keys and their meaning: `chatsim settings` (lists all with defaults) and `settings.SPEC`.

## 13. What each file holds

| File | Chat text | Names | In packs | Can be rebuilt from |
|---|---|---|---|---|
| the export (outside chatsim) | yes | yes | no | - (the owner's original) |
| `person.json` | no | yes (participants) | yes | - |
| `messages.jsonl` | yes (redacted) | yes (senders) | yes | the exports |
| `datasets/*.jsonl` | yes | only in a group (the writer's name before each line of the others) | no | `messages.jsonl` |
| `datasets/*.meta.json`, `evals/*.meta.json`, `blind-tests.jsonl` | no | no | no | - |
| `index.sqlite` | no (vectors only) | no | optional | `messages.jsonl` + the embedding model |
| `evals/candidates-*.jsonl` | yes (generated) | no | no | `eval-generate` |
| `adapters/` (P5) | no, but learned from the chat | no | not decided | the dataset |
| `settings.json` | no | no | no | - |

All of them are private (they come from a chat) and stay out of git (rule 1). Commands that manage data print counts and ids only; `sniff`
and `members` print names, as `--me` and `--as` need.
