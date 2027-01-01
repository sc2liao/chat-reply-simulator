# Fine-tuning (P5): toolchain and recipe

Status: P5-1, written on 2027-01-01 on the development PC, which has no NVIDIA GPU. The choices below were made on paper: licenses were read
from the package metadata, the rest from the tools' documentation. The first run on the training PC (Q3 in `AGENTS.md`) confirms them with the
checklist in section 11 and writes the measured numbers into section 13. Read DESIGN sections 5, 7 and 8 first: they explain why there is a
second route, how an adapter belongs to one base model, and when to train again.

## 1. What training does

| | |
|---|---|
| Input | `chatsim export-finetune PERSON --role them --split train`: chat records `{"messages": [system, user, assistant, ..., assistant]}` in the person's vault folder (DESIGN section 11, D22, D23). |
| Method | LoRA: a small add-on (an *adapter*, tens of MB) trained on top of a base model that stays unchanged. QLoRA is the same with the base loaded in 4 bits, so it needs less GPU memory. |
| Output | `<vault>/persons/<id>/adapters/<base-slug>/vNNNN/`: the adapter files and `manifest.json` (P5-2). Never in git (`.gitignore` has `adapters/`, `*.safetensors`, `*.gguf`). |
| Use | Ollama serves base + adapter as a model of its own, `chatsim-<person>-vNNNN` (section 8), and only after it beats retrieval on the held-out replies (section 9). |

Train for the base model of the PCs that will *use* the adapter (D3), for example `qwen3:8b`. The training PC does not have to chat with that model itself.

## 2. Toolchain (decision D35)

| Option | License | Windows | Fit for chatsim | Result |
|---|---|---|---|---|
| **TRL + PEFT + transformers + bitsandbytes**, on PyTorch (the Hugging Face libraries) | Apache-2.0 (TRL, PEFT, transformers, accelerate), MIT (bitsandbytes), PyTorch: a mix of permissive licenses (section 3) | Native. bitsandbytes has official Windows support with CUDA since version 0.43.0: 4-bit QLoRA and 8-bit optimizers, NVIDIA compute capability 6.0 or newer, 7.5 or newer recommended (RTX 20xx and later) | A Python API. TRL's `SFTTrainer` reads the chat records that `export-finetune` already writes, so a thin wrapper is enough | **chosen** |
| Unsloth | `unsloth` is Apache-2.0, but it needs `unsloth_zoo`, which was published under AGPL-3.0 (its 2024 PyPI page; check the exact version); its Studio UI is AGPL-3.0 too | supported, with more parts to install (a Windows build of Triton) | The same libraries underneath; the publisher claims about twice the speed and much less memory | not now: copyleft, so rule 4 says ask the owner first. Worth asking only if the training GPU is too small for the chosen stack |
| LLaMA-Factory | Apache-2.0 | supported | Wraps the same libraries; a command line with YAML files plus a web UI, and many more packages to install and check | not chosen: it adds much that chatsim does not need |

Why: every part is permissive, these are the standard libraries that the other tools build on (so problems are easy to look up), there is no
extra UI, and the data format already fits. WeClone (AGPL-3.0) stays reading material only.

## 3. Where it is installed, and pinned versions

A separate virtual environment, `.venv-train` in the code folder (git-ignored), not the app's `.venv`:

* the app never imports the training libraries, so the core stays standard library only (D9, rule 4);
* it is several GB (PyTorch with CUDA alone is a few GB) and only the training PC needs it; the app's `.venv` stays small and quick to rebuild;
* `chatsim uninstall` can remove it on its own (P5-2 adds this, and adds `.venv-train` to the folders that `tests/test_hygiene.py` skips).

P5-2 adds `chatsim setup --train`: it creates `.venv-train` only on a PC with an NVIDIA GPU and only after asking, with the download size (D28).
`chatsim train` then runs the training in a separate process with that environment's Python (section 7).

PyTorch on Windows: the PyPI package has been the CPU build; the CUDA build comes from PyTorch's own package index
(`pip install torch==<pin> --index-url https://download.pytorch.org/whl/cuXXX`), chosen to match the CUDA version that `nvidia-smi` shows for
the driver. Check this on the training PC.

Pins, as a starting point. The first group was read from the wheel metadata of these exact versions on 2027-01-01. The second group is pinned
at the first install on the training PC, after reading each wheel's metadata the same way.

| Package | Version | License (wheel metadata) |
|---|---|---|
| torch | 2.16.0 (the CUDA build on the training PC) | Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib |
| transformers | 5.27.1 | Apache-2.0 |
| peft | 0.22.0 | Apache-2.0 |
| accelerate | 1.16.0 | Apache-2.0 |
| huggingface_hub, hf_xet | 2.9.0, 1.8.2 | Apache-2.0 |
| tokenizers, safetensors | 0.23.3, 0.8.0 | Apache-2.0 |
| kernels | 0.19.3 | Apache-2.0. It can download compiled code while a program runs; training runs offline (section 6) |
| tqdm (needed by transformers and huggingface_hub) | 4.70.2 | MPL-2.0 AND MIT: a weak copyleft license, free to use; used unchanged and not passed on to anyone. Allowed by the owner (Q11, 2027-01-01) |
| other dependencies | numpy 2.6.0, sympy 1.14.0, mpmath 1.3.0, networkx 3.7, jinja2 3.1.6, regex 2026.12.32, pyyaml 6.0.5, psutil 7.2.2, fsspec 2026.9.0, filelock 4.7.0, pydantic 2.14.4, ... | permissive: BSD, MIT, Apache-2.0, ISC, PSF-2.0, CNRI-Python, 0BSD, CC0-1.0 |
| trl | pin at the first install | Apache-2.0 (check the wheel) |
| bitsandbytes | pin at the first install | MIT (check the wheel) |
| datasets (needed by TRL) and what it brings (pyarrow, pandas, ...) | pin at the first install | Apache-2.0 and BSD (check each) |

## 4. Base weights

Ollama's models are GGUF files, already reduced to about 4 bits per weight; they cannot be trained. Training uses the publisher's original weights
of the same model from Hugging Face, and the result is then applied to Ollama's copy (section 8). Starting mapping, to confirm on the training PC
with `ollama show TAG` (architecture, parameter count) and `ollama show TAG --license`:

| Ollama tag (tier) | Hugging Face repository | Notes |
|---|---|---|
| `qwen3:0.6b` | `Qwen/Qwen3-0.6B` | smoke test only (section 10) |
| `qwen3:1.7b` (xs) | `Qwen/Qwen3-1.7B` | |
| `qwen3:4b` (s) | `Qwen/Qwen3-4B` | Ollama may point this tag to a newer 4B release: compare the details |
| `qwen3:8b` (m) | `Qwen/Qwen3-8B` | the first target |
| `qwen3:14b` (l) | `Qwen/Qwen3-14B` | |
| `qwen3:30b` (xl) | `Qwen/Qwen3-30B-A3B` | a mixture-of-experts model: LoRA training is heavier and less tested; not for the first version |

The download in 16-bit form is about 2 GB per billion parameters (about 16 GB for the 8B). It is a model download, so it happens only after the
owner's OK, into the Hugging Face cache (`HF_HOME`, by default under the user profile; never a company cloud folder). The manifest records both
sides: the Ollama tag with its digest, and the Hugging Face repository with its revision, so an adapter is refused on another base (D3).

## 5. Recipe (starting values; tune them on the evaluation set)

| Item | Value | Why |
|---|---|---|
| Data | `them-train.jsonl`; its newest 5% by time is the validation slice; the test split is used only by the gate (section 9) | the time split keeps the test fair (DESIGN section 11) |
| What is learned | prompt = every message but the last; completion = the last one (the person's reply); the loss counts the completion only | earlier assistant turns are real messages of the person too, but each is also the reply of its own record: learning them again would count the same message several times |
| Chat template | the base model's own template, thinking off (Qwen3: `enable_thinking=False`) | must match what Ollama sends with `think: false` (D24); the smoke test checks it (section 10) |
| System prompt | as in the records (`prompts.py`, D22), with the context lines the records carry (date and time, note; D40, `.meta.json` `"prompt"`) | the runtime sends the same text; train and serve with the same `time_in_prompt` setting and note |
| Method | QLoRA: the base in 4-bit NF4 with double quantization, computing in bf16 (fp16 on GPUs older than RTX 30xx, which have no bf16) | fits an 8B base on a mid-range GPU |
| | plain LoRA on the 16-bit base when the GPU has room (roughly 2.5 times the 16-bit size) | Ollama's import guide advises adapters that are not QLoRA for its `ADAPTER` line (section 8) |
| LoRA | rank 16, alpha 32, dropout 0.05, all linear layers of attention and MLP (`q_proj k_proj v_proj o_proj gate_proj up_proj down_proj`), no bias | common defaults; enough to learn a writing style |
| Sequence length | 1024 tokens; longer records are left out (and counted), not cut | records are short (4 context turns and a reply); cutting could remove the reply |
| Optimizer | paged 8-bit AdamW, learning rate 2e-4, cosine schedule, 3% warm-up, weight decay 0 | usual QLoRA values; the 8-bit optimizer saves memory |
| Batch | 4 per step, 4 steps accumulated = 16 (profile `light`: 1 x 16) | the same effective batch with less memory |
| Epochs | 2; stop early when the validation loss rises twice in a row | small datasets overfit fast: the model starts repeating real replies word for word |
| Gradient checkpointing | on | about 20-30% slower, much less memory |
| Checkpoints | every 50 steps, keep the last 3 (section 7) | a pause or a crash loses at most one interval |
| Seed | 42, recorded in the manifest | the same data order every run |

Rough GPU memory with this recipe (QLoRA, rank 16, batch 1, 1024 tokens); measure on the PC:

| Base | About |
|---|---|
| Qwen3-1.7B | 3-4 GB |
| Qwen3-4B | 5-6 GB |
| Qwen3-8B | 8-10 GB (less with shorter sequences) |
| Qwen3-14B | 12-16 GB |

The input and output layers stay in 16 bits (about 2.5 GB of the total for Qwen3-8B), so a model needs clearly more than half a byte per parameter.
Training time is not known until measured on the training PC (section 13).

Examples in the prompt: the records have only the system prompt, while route A adds example replies to it. The gate therefore tests the adapter
model both without examples (`--retrieval none`, the way it was trained) and with them, and the better setting is used.

## 6. Privacy and safety during training

* Training runs only on the owner's PCs. No rented GPU and no cloud notebook: they would send the (redacted) chats to another company (rule 2).
  Only the owner can decide otherwise, explicitly.
* Offline while training: the worker sets `HF_HUB_OFFLINE=1` (after the base weights are downloaded) and `HF_HUB_DISABLE_TELEMETRY=1`, and the
  trainer gets `report_to="none"` (no Weights & Biases, no TensorBoard upload). Offline mode also stops the `kernels` package from downloading code.
* No copies of chat text outside the vault: the dataset is built in memory (`datasets.Dataset.from_list`), and the `datasets` cache
  (`HF_DATASETS_CACHE`) points into the run folder in the vault; it is deleted at the end.
* Logs print counts, steps, losses and times, never text. The run folder is in the vault. Checkpoints and adapters are derived from the chat and
  are private like everything there; packs carry them encrypted.
* Numbers about a real dataset (record counts, lengths, losses on the real chat) stay out of git (rule 1). Only hardware numbers measured on
  invented data go into this file.
* On a company-managed PC, ask IT before installing the training stack (section 12).

## 7. Resource control (D30; built in P5-5)

* **A separate process.** `chatsim train` starts a worker with `.venv-train`'s Python at low priority: Windows `BELOW_NORMAL_PRIORITY_CLASS`
  (profiles `balanced` and `full`) or `IDLE_PRIORITY_CLASS` (`light`), both constants of Python's `subprocess` module; `os.nice(10)` on Linux.
  The worker writes `status.json` (step, total steps, loss, seconds per step, peak GPU memory) into its run folder; the window and
  `chatsim train --status` read it.
* **Profiles** (`settings.json`: `train_profile`, with the overrides `train_batch`, `train_threads`, `train_gpu_fraction`):

  | Profile | Batch x accumulation | CPU threads | GPU memory cap | Priority |
  |---|---|---|---|---|
  | `light` | 1 x 16 | half | 60% | idle |
  | `balanced` (default) | 4 x 4 | all but 2 | 85% | below normal |
  | `full` | 8 x 2, if it fits | all | 95% | below normal |

  The cap uses `torch.cuda.set_per_process_memory_fraction`: training stops with a clear message instead of taking memory that the desktop needs.
  It does not make training smaller; the batch size does.
* **Stop and pause.** The wrapper writes a `stop` file into the run folder; a trainer callback looks for it after every step, saves a checkpoint and
  ends. Pause means stop; resume starts again from the last checkpoint (`resume_from_checkpoint`). A suspended process would keep its GPU memory,
  so pausing ends the process. This works the same on Windows and Linux, with no signals.
* **Time window** (`train_window`, e.g. `23:00-07:00`): the wrapper starts the worker inside the window and writes `stop` at its end, and goes on
  the next night. No Windows Task Scheduler entry (a system change, which would need the owner's OK).
* **Chat during training**: the worker holds `training.lock` in the vault; `chat`, `ui` and the window warn when they start on the same GPU, and
  offer to pause the training.
* **Fixed base**: training uses this PC's `chat_model` (or `--base`), never a tier choice that may change (DESIGN section 5).

## 8. Serving with Ollama (P5-3)

Three ways, tried in this order by the smoke test; the manifest records which one works with the training PC's Ollama version:

1. **Adapter line**: a Modelfile with `FROM qwen3:8b` and `ADAPTER <adapter folder>` (the PEFT safetensors files), then
   `ollama create chatsim-<person>-v0001 -f Modelfile`. The smallest (tens of MB). Ollama's import guide lists the model families it accepts for
   safetensors adapters (the list differed between versions of the guide, so Qwen3 must be tested) and advises adapters that are not QLoRA,
   because training tools quantize differently from Ollama's base.
2. **GGUF adapter**: convert the adapter with llama.cpp's `convert_lora_to_gguf.py` (MIT; needs the llama.cpp source and its `gguf` package), then
   `ADAPTER adapter.gguf`. Also small.
3. **Merged model**: merge the adapter into the 16-bit base (PEFT `merge_and_unload`), save it, and import it into Ollama quantized
   (`ollama create --quantize q4_K_M` where Ollama can import that architecture, otherwise llama.cpp's `convert_hf_to_gguf.py` and `llama-quantize`).
   This always works, QLoRA adapters included, but costs a whole model per version (about 5 GB for an 8B at Q4_K_M), so keep only the active
   and the previous version. Copy the base's `TEMPLATE` and `PARAMETER` lines (`ollama show qwen3:8b --modelfile`) into its Modelfile, so `think: false` still works.

Before activating a version, the program compares the base digest in the manifest with the installed model (D3); a mismatch falls back to retrieval.

## 9. Evaluation gate and versions (P5-4)

* The same test split as the retrieval baseline: `eval-generate` with the adapter model (`--retrieval none`, and with retrieval), `eval-style` on
  each output, then the owner's `blind-test`.
* A version is activated only when its style distance is lower than the retrieval baseline's and its blind-test score is not worse; otherwise
  route A stays. The scores go into the manifest.
* `chatsim adapters PERSON` lists the versions (date, base, scores, which is active), with `--activate vNNNN` and `--rollback`. Older versions are
  never overwritten (DESIGN section 7).
* When to train again: DESIGN section 8 (from scratch by default; after 20% or 1,000 new exchanges, or monthly).

## 10. Smoke test (part of P5's acceptance)

Invented data only: the sample chats of `tests/samples.py`, `Qwen/Qwen3-0.6B`, rank 8, 256 tokens, 10 steps. It runs on a CPU in minutes, so it
checks the whole path on any PC where the stack may be installed: export, train, checkpoint, `stop`, resume, adapter and manifest, an Ollama model
by path 1, 2 or 3 from `qwen3:0.6b`, and one reply through `chatsim chat`. It also renders one record with the tokenizer's chat template and
compares it with the base's Ollama template (`ollama show qwen3:0.6b --template`) with thinking off.

The unit tests (`python -m unittest discover -s tests`) test the wrapper with a fake worker and need no training package. The smoke test is a
separate script that runs only when `.venv-train` exists and `CHATSIM_SMOKE_TRAIN=1` is set.

## 11. First run on the training PC (checklist)

1. `chatsim.bat setup --check`: GPU name and memory; `nvidia-smi`: driver and CUDA version. Answer Q3 in `AGENTS.md`.
2. On a company-managed PC: IT's OK first (section 12).
3. Create `.venv-train`; install the pins (PyTorch's CUDA build); read each new wheel's license metadata; fill in the open pins in section 3 and
   the register in `AGENTS.md`.
4. Check `torch.cuda.is_available()`, bf16 support, and a 4-bit load of `Qwen/Qwen3-0.6B` with bitsandbytes.
5. Run the smoke test (section 10); write down the seconds per step and the peak GPU memory.
6. Find which Ollama path works for Qwen3 (section 8); record it here and in DESIGN section 13.
7. Train the first target base on invented data with the `light` profile while using the PC normally: does the PC stay usable (P5 acceptance)?
8. Write the measured hardware numbers into section 13, never numbers about the real chat.

## 12. Managed PCs and endpoint protection

The stack brings large native libraries (PyTorch with CUDA, bitsandbytes, tokenizers, hf_xet), and the `kernels` package can download compiled
code while a program runs. Endpoint protection on a company-managed PC may block or remove such files. So:

* install it only on a PC where the owner may do so, and on a managed PC only after IT's OK: plain wheels from PyPI and PyTorch's index into
  `.venv-train`, no administrator rights, no packed EXE files (rule 5);
* if files disappear or a program is blocked: stop, look without changing anything, and report it to IT with the time, the path and the command.
  No reinstalling and no variants until IT has cleared it (rule 5).

## 13. Measured on the training PC

Nothing yet (Q3).
