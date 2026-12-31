"""Command-line interface.

Rule: output contains counts and ids, never message text.
"""
from __future__ import annotations

import argparse
import codecs
import getpass
import hashlib
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import __version__
from .clean import REDACT_MODES, assign_seq, redact_messages, redaction_profile
from .dataset import DEFAULT_CONTEXT_TURNS, DEFAULT_TEST_FRACTION, bubble_text, iter_chats, load_person, person_split
from .importers import IMPORTERS, ImporterError, detect, parser_id
from .llm import OllamaError
from .metrics import style_distance, style_metrics
from .models import KIND_EMPTY
from .prompts import ROLES, labels
from .runtime import QUERY_TURNS, RETRIEVAL_MODES, SetupError, index_for, make_simulator, resolve
from .settings import DEFAULTS as SETTING_DEFAULTS
from .settings import SPEC as SETTING_SPEC
from .settings import load_overrides, load_settings, set_value, settings_path
from . import hw, pack
from .setup_pc import PcSetup
from .simulate import LiveTurn, Simulator, run_chat
from .stats import compute_stats, format_stats
from .store import StoreError, Vault, inside_git_worktree, slugify, write_text_file


class CliError(Exception):
    """A problem with the command's input. The message is safe to show (no chat content)."""


def _setup_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if reconf:
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def read_export(path: Path) -> Tuple[str, bytes]:
    """Read an export file as text (UTF-8 with or without BOM, or UTF-16 with BOM)."""
    raw = path.read_bytes()
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16"), raw
    try:
        return raw.decode("utf-8-sig"), raw
    except UnicodeDecodeError as exc:
        raise ImporterError("The file is not UTF-8 text. Re-export it, or convert it to UTF-8 first.") from exc


def _fmt(d: Dict[str, int]) -> str:
    return ", ".join(f"{k} {v}" for k, v in d.items()) or "-"


# ------------------------------------------------------------------ commands
def cmd_sniff(args: argparse.Namespace) -> int:
    path = Path(args.file)
    text, raw = read_export(path)
    line_count = text.count("\n") + (0 if text.endswith("\n") or not text else 1)
    print(f"file: {path.name}  ({len(raw)} bytes, {line_count} lines)")
    scores = {name: imp.sniff(text) for name, imp in IMPORTERS.items()}
    print("format scores: " + ", ".join(f"{n} {s:.2f}" for n, s in scores.items()))
    try:
        importer = detect(text)
    except ImporterError as exc:
        print(f"detected: none ({exc})")
        return 1
    print(f"detected: {importer.name}")
    result = importer.parse(text)
    counts: Dict[str, int] = {}
    kinds: Dict[str, int] = {}
    for m in result.messages:
        counts[m.sender] = counts.get(m.sender, 0) + 1
        kinds[m.kind] = kinds.get(m.kind, 0) + 1
    print("participants: " + ", ".join(f"{n} ({c} messages)" for n, c in counts.items()))
    print(f"messages: {len(result.messages)}  ({_fmt(dict(sorted(kinds.items())))})")
    print(f"system lines skipped: {_events(result)}")
    for w in result.warnings:
        print(f"warning: {w}")
    return 0


def _events(result) -> str:
    """'3 (gift 1, unsent 2)': LINE notices that were skipped, by type."""
    return f"{result.system_events}" + (f" ({_fmt(result.events)})" if result.events else "")


# An import into a saved person stops when the file has at least this many messages inside the
# saved period and fewer than half of them are saved already: an export of the same chat repeats
# the saved messages there, a different chat with someone of the same display name does not.
SAME_CHAT_MIN_OVERLAP = 3
SAME_CHAT_MIN_SHARE = 0.5


def _looks_like_another_chat(plan: Dict) -> bool:
    n = plan["in_saved_period"]
    return plan["exists"] and n >= SAME_CHAT_MIN_OVERLAP and plan["duplicates_in_saved_period"] < SAME_CHAT_MIN_SHARE * n


def cmd_import(args: argparse.Namespace) -> int:
    path = Path(args.file)
    text, raw = read_export(path)
    importer = detect(text) if args.format == "auto" else IMPORTERS[args.format]
    names = [n for n in args.names.split(",")] if args.names else None
    result = importer.parse(text, names=names)
    for w in result.warnings:
        print(f"warning: {w}", file=sys.stderr)
    if result.uncertain_names:
        raise ImporterError(
            f"The name(s) {', '.join(result.uncertain_names)} may be cut at a space, which would store the rest "
            'of the name at the start of every message. Pass both names with --names "Name One,Name Two" '
            "(full names, exactly as LINE shows them)."
        )

    if len(result.participants) != 2:
        raise ImporterError(
            f"Found {len(result.participants)} participants ({', '.join(result.participants) or 'none'}). "
            "Only one-to-one chats (exactly 2 people) are supported for now; "
            "group chats are planned (docs/ROADMAP.md, P8)."
        )
    me = args.me.strip()
    if me not in result.participants:
        raise ImporterError(f"--me '{me}' is not one of the participants: {', '.join(result.participants)}")
    other = next(p for p in result.participants if p != me)

    kept = [m for m in result.messages if m.kind != KIND_EMPTY]
    dropped_empty = len(result.messages) - len(kept)
    redacted, red = redact_messages(kept, args.redact)
    messages = assign_seq(redacted)
    pid = slugify(args.person) if args.person else slugify(other)
    kinds: Dict[str, int] = {}
    for m in messages:
        kinds[m.kind] = kinds.get(m.kind, 0) + 1

    print(f"format: {result.format}")
    print(
        f"messages parsed: {len(result.messages)}  (empty dropped {dropped_empty}, "
        f"system lines skipped {_events(result)})"
    )
    print(f"kept: {len(messages)}  ({_fmt(dict(sorted(kinds.items())))})")
    if args.redact == "off":
        print("redaction: OFF - links, numbers and e-mails are stored as they are")
    else:
        print(
            f"redacted: {red['url']} links, {red['email']} e-mails, {red['id']} ID numbers, "
            f"{red['number']} number runs (in {red['messages_changed']} messages)"
        )

    parser = parser_id(importer)
    profile = redaction_profile(args.redact)
    vault = Vault(args.vault)
    plan = vault.plan_import(
        pid, me_name=me, participants=result.participants, messages=messages,
        redaction_profile=profile, parser=parser,
    )
    if plan["exists"]:
        print(
            f"person id: {pid} (adds to the saved person: {plan['saved_total']} messages, "
            f"{str(plan['saved_first'])[:10]} .. {str(plan['saved_last'])[:10]}; "
            f"{plan['would_add']} new, {plan['duplicates']} already saved)"
        )
    else:
        print(f"person id: {pid} (new person)")
    if _looks_like_another_chat(plan) and not args.merge:
        raise ImporterError(
            f"{plan['in_saved_period']} messages of this file fall in the period already saved for '{pid}', "
            f"but only {plan['duplicates_in_saved_period']} of them are saved: this looks like a different chat "
            f"with someone of the same name. Save it as another person with --person NEW_ID, "
            f"or add --merge if it really is the same chat."
        )
    if args.dry_run:
        print("dry run: nothing was saved")
        return 0

    info = {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "format": result.format,
        "parser": parser,
        "parsed": len(result.messages),
        "dropped_empty": dropped_empty,
        "system_events": result.system_events,
        "events": result.events,
        "redact_mode": args.redact,
        "redactions": red,
    }
    res = vault.add_import(
        pid,
        display_name=other,
        me_name=me,
        participants=result.participants,
        source_format=result.format,
        messages=messages,
        import_info=info,
        redaction_profile=profile,
        parser=parser,
    )
    if res["already_imported"]:
        print("note: this exact file was imported before")
    print(f"saved: {res['added']} new, {res['duplicates']} already saved; {res['total']} messages in total")
    print(f"vault: {vault.root}")
    if res["added"]:
        print(f"next: chatsim index {pid} (better example search; again after each import), "
              f"then chatsim chat {pid} or chatsim ui")
    return 0


def cmd_persons(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    people = vault.list_persons()
    if not people:
        print(f"No saved people yet in {vault.root}")
        return 0
    print(f"{len(people)} saved person(s) in {vault.root}")
    for p in people:
        c = p.get("counts", {})
        first = str(p.get("first_ts") or "-")[:10]
        last = str(p.get("last_ts") or "-")[:10]
        print(f"  {p['id']}  messages {c.get('total', 0)}  {first} .. {last}  [{p.get('source_format', '?')}]")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    meta = vault.load_meta(args.person)
    me = meta["me_name"]
    other = next(p for p in meta["participants"] if p != me)
    stats = compute_stats(vault.load_messages(args.person), me, other)
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    else:
        print(format_stats(stats))
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    if not args.yes:
        raise StoreError(f"This permanently deletes everything saved for '{args.person}'. Add --yes to confirm.")
    vault.remove_person(args.person)
    print(f"removed: {args.person}")
    return 0


def cmd_where(args: argparse.Namespace) -> int:
    print(Vault(args.vault).root)
    return 0


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _private_output(path: Path) -> Path:
    """Refuse to write private data (datasets, candidates) into a git working tree such as this program's folder."""
    if inside_git_worktree(path):
        raise CliError(
            f"Refusing to write private chat data into a git working tree ({path}). "
            "Leave out --out to write into the vault, or choose a folder outside any repository."
        )
    return path


def cmd_export_finetune(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    person = load_person(vault, args.person)
    train, test, cutoff = person_split(person, args.role, args.context_turns, args.test_fraction)
    chosen = {"train": train, "test": test, "all": train + test}[args.split]
    language = person.language()
    chats = list(iter_chats(chosen, person.name_of(args.role), args.role, language))
    data = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chats)
    name = f"{args.role}-{args.split}"
    if args.out:
        out = _private_output(Path(args.out))
        write_text_file(out, data)
    else:
        out = vault.write_person_file(person.pid, ["datasets", name + ".jsonl"], data)
    manifest = {
        "format": "chat-messages-v1",
        "person": person.pid,
        "role": args.role,
        "split": args.split,
        "context_turns": args.context_turns,
        "test_fraction": args.test_fraction,
        "test_period_from": cutoff,
        "counts": {"train": len(train), "test": len(test), "written": len(chats)},
        "language": language,
        "parser": person.meta.get("parser"),
        "redaction_profile": person.meta.get("redaction_profile"),
        "sha256": hashlib.sha256(data.encode("utf-8")).hexdigest(),
        "created": _now(),
        "chatsim": __version__,
    }
    write_text_file(out.with_name(out.name.rsplit(".", 1)[0] + ".meta.json"), json.dumps(manifest, indent=2) + "\n")
    print(f"exchanges: {len(train) + len(test)} (train {len(train)}, test {len(test)}; "
          f"test period from {str(cutoff or '-')[:10]})")
    print(f"wrote {len(chats)} chats (split {args.split}, role {args.role}, language {language}) to {out}")
    return 0


def read_candidates(path: Path) -> List[List[str]]:
    """Candidate replies from a JSONL file: {"reply": "bubble 1\\nbubble 2"} per line, or chat records
    ({"messages": [...]}, the last assistant message is the reply). Returns a list of bubble lists."""
    out: List[List[str]] = []
    with open(path, "r", encoding="utf-8", newline="\n") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                raise CliError(f"{path.name} line {n} is not JSON.") from None
            reply = obj.get("reply") if isinstance(obj, dict) else None
            if reply is None and isinstance(obj, dict) and isinstance(obj.get("messages"), list):
                last = [m for m in obj["messages"] if isinstance(m, dict) and m.get("role") == "assistant"]
                reply = last[-1].get("content") if last else None
            if not isinstance(reply, str):
                raise CliError(f'{path.name} line {n} has no "reply" text.')
            out.append([b for b in (x.strip() for x in reply.split("\n")) if b])
    return out


_METRIC_LABELS = (
    ("replies", "replies"),
    ("chars_median", "characters, median"),
    ("chars_mean", "characters, mean"),
    ("chars_p90", "characters, 90th percentile"),
    ("bubbles_mean", "bubbles per reply"),
    ("multi_bubble_share", "share with 2+ bubbles"),
    ("emoji_share", "share with emoji"),
    ("sticker_share", "share with a sticker"),
    ("ends_question_share", "ends with ?"),
    ("ends_exclaim_share", "ends with !"),
    ("ends_period_share", "ends with a full stop"),
    ("ends_tilde_share", "ends with ~"),
    ("ends_ellipsis_share", "ends with ..."),
    ("ends_plain_share", "ends without punctuation"),
    ("comma_share", "share with a comma"),
    ("laugh_share", "share with laughing (哈哈, XD)"),
    ("traditional_share", "Traditional share of script-specific characters"),
)


def cmd_eval_style(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    person = load_person(vault, args.person)
    train, test, cutoff = person_split(person, args.role, args.context_turns, args.test_fraction)
    if not test:
        raise CliError("Not enough replies for a test set. Import more of the chat or raise --test-fraction.")
    candidates = read_candidates(Path(args.candidates))
    if not candidates:
        raise CliError("The candidates file has no replies.")
    real = [[bubble_text(b) for b in e.reply.bubbles] for e in test]
    pool = [[bubble_text(b) for b in e.reply.bubbles] for e in train]
    baseline = random.Random(args.seed).sample(pool, min(len(real), len(pool)))
    columns = {"real": style_metrics(real), "candidates": style_metrics(candidates)}
    if baseline:
        columns["random real"] = style_metrics(baseline)
    distances = {k: style_distance(v, columns["real"]) for k, v in columns.items() if k != "real"}
    if args.json:
        print(json.dumps({"person": person.pid, "role": args.role, "test_period_from": cutoff,
                          "metrics": columns, "distance_to_real": distances}, indent=2))
        return 0
    print(f"person: {person.pid}  role: {args.role}  test period from {str(cutoff)[:10]}")
    print("real = the person's replies in the test period; random real = replies from before it, chosen at random")
    print(f"{'metric':<50}" + "".join(f"{k:>14}" for k in columns))
    for key, label in _METRIC_LABELS:
        print(f"{label:<50}" + "".join(f"{columns[k][key]:>14g}" for k in columns))
    print("style distance to the real replies (0 = same style, lower is closer): "
          + ", ".join(f"{k} {v:g}" for k, v in distances.items()))
    return 0


# ------------------------------------------------------------------ P3/P4: runtime commands
def cmd_settings(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    if args.key and (args.value is not None or args.unset):
        set_value(vault.root, args.key, None if args.unset else args.value)
    elif args.key and args.key not in SETTING_SPEC:
        raise CliError(f"Unknown setting '{args.key}'. Known: {', '.join(SETTING_SPEC)}")
    overrides = load_overrides(vault.root)
    print(f"settings file: {settings_path(vault.root)}")
    for key in ([args.key] if args.key else list(SETTING_SPEC)):
        value = overrides.get(key, SETTING_DEFAULTS[key])
        source = "set on this PC" if key in overrides else "default"
        shown = "(from the hardware tier)" if value is None else json.dumps(value)
        print(f"  {key:<20} {shown:<28} {source:<15} {SETTING_SPEC[key][2]}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    problems = 0
    rt = resolve(vault)
    hwinfo = rt.hardware
    gpus = ", ".join(f"{g['name']} {g['vram_gb']:g} GB" for g in hwinfo["gpus"]) or "none (no nvidia-smi)"
    ram = f"{hwinfo['ram_gb']:g} GB" if hwinfo["ram_gb"] else "unknown"
    print(f"hardware: {hwinfo['os']}, RAM {ram}, NVIDIA GPU: {gpus}")
    print(f"tier: {rt.tier['name']} ({rt.tier['reason']}) -> chat model {rt.tier['chat_model']}, "
          f"{rt.tier.get('examples', '?')} examples per reply")
    overrides = load_overrides(vault.root)
    print(f"settings: {settings_path(vault.root)}"
          + (" (" + ", ".join(f"{k}={v}" for k, v in overrides.items()) + ")" if overrides else " (no overrides)"))
    print(f"using: chat model {rt.chat_model}, embedding model {rt.embedding_model}, {rt.examples} examples")
    models: Optional[List[str]] = None
    try:
        version = rt.client.version()
        models = rt.client.list_models()
        print(f"ollama: answers at {rt.client.base_url} (version {version}, {len(models)} models)")
    except OllamaError as exc:
        print(f"ollama: {exc}")
        problems += 1
    missing = []
    if models is not None:
        for purpose, tag in (("chat", rt.chat_model), ("embedding", rt.embedding_model)):
            ok = rt.client.has_model(tag, models)
            print(f"model {purpose}: {tag} - {'installed' if ok else 'MISSING'}")
            if not ok:
                missing.append(tag)
    if missing:
        problems += 1
        print("To download the missing models (large downloads; chatsim never downloads anything by itself), run:")
        for tag in missing:
            print(f"  ollama pull {tag}")
    if not hwinfo["gpus"]:
        print("note: without an NVIDIA GPU the chat model runs on the CPU: expect a few seconds per reply, "
              "longer for the first reply while the model loads.")
    for p in vault.list_persons():
        info = index_for(vault, load_person(vault, p["id"])).info()
        status = (f"index {info['model']}, " + ", ".join(f"{r} {n}" for r, n in sorted(info["items"].items()))) \
            if info else "no embedding index (chatsim index PERSON)"
        print(f"person {p['id']}: {p.get('counts', {}).get('total', 0)} messages, {status}")
    return 1 if problems else 0


def _passphrase(confirm: bool) -> str:
    """Typed at a hidden prompt only: a passphrase on the command line would stay in the shell history."""
    first = getpass.getpass("Passphrase for the pack (not shown): ")
    if confirm:
        if len(first) < pack.MIN_PASSPHRASE:
            raise CliError(f"Use a passphrase of at least {pack.MIN_PASSPHRASE} characters (a few words are easiest to remember).")
        if getpass.getpass("The same passphrase again: ") != first:
            raise CliError("The two passphrases differ. Nothing was written.")
    return first


def cmd_pack(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    vault.load_meta(args.person)                       # a clear error before asking for a passphrase
    out = Path(args.out)
    pack.check_location(out)
    if out.exists() and not args.force:
        raise CliError(f"{out} exists already. Choose another name, or add --force to replace it.")
    res = pack.make_pack(vault, args.person, out, _passphrase(confirm=True), include_index=not args.no_index,
                         force=args.force)
    print(f"packed {res['person']}: {res['messages']} messages" + (", with the embedding index" if res["index"] else "")
          + f"; {res['bytes']} bytes written to {out}")
    print("Keep the passphrase safe: without it the pack cannot be opened. Carry the file on a USB drive or a personal "
          "storage, never in a company cloud folder.")
    return 0


def cmd_unpack(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    model = load_settings(vault.root).get("embedding_model") or hw.load_tiers().get("embedding_model")
    res = pack.unpack(vault, Path(args.file), _passphrase(confirm=False), person=args.person, embedding_model=model)
    if res["new"]:
        print(f"person id: {res['person']} (new person): {res['added']} messages")
    else:
        print(f"person id: {res['person']} (adds to the saved person): {res['added']} new, {res['total']} in total")
    print(f"  {res['index']}")
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    """The local web page. The page shows chat text (for the owner); this console shows only the address."""
    import webbrowser
    from .webui import WebUI
    vault = Vault(args.vault)
    ui = WebUI(vault, resolve(vault, model=args.model, examples=args.examples), retrieval=args.retrieval, port=args.port)
    print(f"chatsim ui is running at {ui.url}")
    print("Keep this window open while you use the page; Ctrl+C stops it. Only this PC can open the page, "
          "and nothing is sent to anyone.", flush=True)
    if not args.no_browser:
        webbrowser.open(ui.url)
    try:
        ui.serve_forever()
    except KeyboardInterrupt:
        print("stopped")
    finally:
        ui.server.server_close()
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    return PcSetup(Vault(args.vault), yes=args.yes, check_only=args.check, model=args.model,
                   pull_models=not args.no_models, run_tests=not args.skip_tests).run()


def _simulator(vault: Vault, person, rt, retrieval: str, before: Optional[str] = None,
               notes: Optional[List[str]] = None, context_turns: int = DEFAULT_CONTEXT_TURNS,
               refresh: Optional[str] = None) -> Simulator:
    return make_simulator(vault, person, rt, retrieval, before=before, notes=notes, context_turns=context_turns,
                          refresh=refresh)


def cmd_chat(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    person = load_person(vault, args.person)
    rt = resolve(vault, model=args.model, examples=args.examples)
    notes: List[str] = []
    sim = _simulator(vault, person, rt, args.retrieval, notes=notes)
    sim.picker(args.mode)                      # build it now, so its note is shown before the first message
    when = "for every message" if sim.refresh == "turn" else "once per conversation (/clear picks new ones)"
    print(f"simulating {person.pid} with {rt.chat_model}; {rt.examples} example replies, chosen {when}")
    for n in notes:
        print(f"  {n}")
    return run_chat(sim, args.mode, show_timing=args.timing)


def cmd_index(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    person = load_person(vault, args.person)
    rt = resolve(vault)
    if not rt.client.has_model(rt.embedding_model):
        raise OllamaError(f"The embedding model '{rt.embedding_model}' is not on this PC. "
                          f"Download it once with:  ollama pull {rt.embedding_model}")
    roles = list(ROLES) if args.role == "both" else [args.role]
    index = index_for(vault, person)

    def progress(done: int, total: int) -> None:
        print(f"  embedded {done}/{total}", flush=True)

    res = index.build(person, rt.client, rt.embedding_model, roles, labels(person.language()),
                      query_turns=QUERY_TURNS, rebuild=args.rebuild, progress=progress,
                      keep_alive=rt.keep_alive, options=rt.ollama_options())
    info = index.info()
    print(("rebuilt" if res["rebuilt"] or args.rebuild else "updated")
          + f" index for {person.pid} with {rt.embedding_model}: {res['added']} added, {res['kept']} kept, "
          f"{res['removed']} removed; items " + ", ".join(f"{r} {n}" for r, n in sorted(info["items"].items()))
          + f"; vector size {info['dim']}")
    return 0


def _even_sample(items: List, n: int) -> List:
    """n items spread evenly over the list (deterministic)."""
    if n >= len(items):
        return list(items)
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]


def _context_transcript(person, ex) -> List[LiveTurn]:
    return [LiveTurn(person.role_of(t.sender), [bubble_text(b) for b in t.bubbles]) for t in ex.context]


def cmd_eval_generate(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    person = load_person(vault, args.person)
    rt = resolve(vault, model=args.model, examples=args.examples)
    train, test, cutoff = person_split(person, args.role, args.context_turns, args.test_fraction)
    if not test:
        raise CliError("Not enough replies for a test set. Import more of the chat or raise --test-fraction.")
    chosen = _even_sample(test, args.limit)
    notes: List[str] = []
    sim = _simulator(vault, person, rt, args.retrieval, before=cutoff, notes=notes, context_turns=args.context_turns,
                     refresh="turn")
    sim.picker(args.role)
    for n in notes:
        print(f"  {n} (only replies before the test period)")
    rows, seconds = [], 0.0
    for i, ex in enumerate(chosen, 1):
        bubbles, result = sim.reply(_context_transcript(person, ex), args.role)
        seconds += result.total_seconds
        rows.append({"reply_ts": ex.reply.start, "reply": "\n".join(bubbles)})
        print(f"  generated {i}/{len(chosen)} ({result.total_seconds:.1f} s)", flush=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    out = vault.write_person_file(person.pid, ["evals", f"candidates-{args.role}-{stamp}.jsonl"], data)
    meta = {"person": person.pid, "role": args.role, "model": rt.chat_model, "retrieval": args.retrieval,
            "examples": rt.examples, "test_period_from": cutoff, "generated": len(rows),
            "seconds_total": round(seconds, 1), "created": _now(), "chatsim": __version__}
    write_text_file(out.with_name(out.name[:-len(".jsonl")] + ".meta.json"), json.dumps(meta, indent=2) + "\n")
    print(f"wrote {len(rows)} candidate replies to {out} (average {seconds / max(len(rows), 1):.1f} s per reply)")
    print(f"next: chatsim eval-style {person.pid} --role {args.role} --candidates \"{out}\"")
    return 0


def cmd_blind_test(args: argparse.Namespace) -> int:
    """Shows chat text on purpose: the owner judges real against generated replies (never run by agents on real data)."""
    vault = Vault(args.vault)
    person = load_person(vault, args.person)
    rt = resolve(vault, model=args.model, examples=args.examples)
    train, test, cutoff = person_split(person, args.role, DEFAULT_CONTEXT_TURNS, args.test_fraction)
    if not test:
        raise CliError("Not enough replies for a test set. Import more of the chat or raise --test-fraction.")
    rng = random.Random(args.seed)
    rounds = rng.sample(test, min(args.rounds, len(test)))
    sim = _simulator(vault, person, rt, args.retrieval, before=cutoff, refresh="turn")
    lab = labels(person.language())
    print(f"blind test: {len(rounds)} rounds. Each round shows a conversation and two replies of "
          f"'{lab[args.role]}': one real, one generated by {rt.chat_model}.")
    correct = answered = 0
    for n, ex in enumerate(rounds, 1):
        try:
            generated, _ = sim.reply(_context_transcript(person, ex), args.role)
        except OllamaError as exc:
            print(f"error: {exc}")
            break
        real = [bubble_text(b) for b in ex.reply.bubbles]
        print(f"\n--- round {n}/{len(rounds)}")
        for t in ex.context:
            for b in t.bubbles:
                print(f"  {lab[person.role_of(t.sender)]}: {bubble_text(b)}")
        real_first = rng.random() < 0.5
        for name, bubbles in zip("AB", (real, generated) if real_first else (generated, real)):
            print(f"{name}:")
            for b in bubbles or ["(empty)"]:
                print(f"     {b}")
        try:
            answer = input("which one is real? [a/b, s = skip, q = quit] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("")
            break
        if answer == "q":
            break
        if answer not in ("a", "b"):
            continue
        answered += 1
        hit = (answer == "a") == real_first
        correct += int(hit)
        print("right: that was the real one" if hit else "wrong: the other one was real")
    if not answered:
        print("no rounds answered; nothing saved")
        return 0
    print(f"\nyou found the real reply in {correct} of {answered} rounds ({100 * correct / answered:.0f}%). "
          "Around 50% means you could not tell real and generated replies apart.")
    path = vault.person_path(person.pid, "evals", "blind-tests.jsonl")
    old = path.read_text(encoding="utf-8") if path.is_file() else ""
    record = {"at": _now(), "role": args.role, "model": rt.chat_model, "retrieval": args.retrieval,
              "examples": rt.examples, "rounds": answered, "correct": correct}
    write_text_file(path, old + json.dumps(record) + "\n")
    print(f"score saved in {path}")
    return 0


# ------------------------------------------------------------------ parser
def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--vault", help="vault folder (default: $CHATSIM_HOME, else the per-user data folder)")

    parser = argparse.ArgumentParser(
        prog="chatsim",
        description="Chat-reply simulator: import chat exports as saved people and simulate their replies "
                    "with a local model (Ollama). Nothing is ever sent to anyone.",
    )
    parser.add_argument("--version", action="version", version=f"chatsim {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("sniff", help="detect the format of an export file and show what it contains (nothing is saved)")
    p.add_argument("file")
    p.set_defaults(func=cmd_sniff)

    p = sub.add_parser("import", parents=[common], help="import an export file as a saved person (or add to one)")
    p.add_argument("file")
    p.add_argument("--me", required=True, help="your own name exactly as it appears in the export")
    p.add_argument("--person", help="id for the saved person (default: made from the other person's name)")
    p.add_argument("--names", help='comma-separated participant names, e.g. "A,B" (when auto-detection fails)')
    p.add_argument("--redact", choices=list(REDACT_MODES), default="standard", help="mask links/numbers (default: standard)")
    p.add_argument("--format", default="auto", choices=["auto"] + sorted(IMPORTERS), help="export format (default: auto)")
    p.add_argument("--dry-run", action="store_true", help="parse and report only; save nothing")
    p.add_argument("--merge", action="store_true",
                   help="add to the saved person even if the file looks like a different chat")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("persons", parents=[common], help="list saved people")
    p.set_defaults(func=cmd_persons)

    p = sub.add_parser("stats", parents=[common], help="show numbers about a saved person's chat")
    p.add_argument("person")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("remove", parents=[common], help="delete a saved person (cannot be undone)")
    p.add_argument("person")
    p.add_argument("--yes", action="store_true", help="confirm the deletion")
    p.set_defaults(func=cmd_remove)

    p = sub.add_parser("where", parents=[common], help="print the vault folder")
    p.set_defaults(func=cmd_where)

    split = argparse.ArgumentParser(add_help=False)
    split.add_argument("--context-turns", type=int, default=DEFAULT_CONTEXT_TURNS,
                       help=f"turns before the reply used as context (default {DEFAULT_CONTEXT_TURNS})")
    split.add_argument("--test-fraction", type=float, default=DEFAULT_TEST_FRACTION,
                       help=f"newest share of the replies kept for testing (default {DEFAULT_TEST_FRACTION})")

    p = sub.add_parser("export-finetune", parents=[common, split],
                       help="write a chat-format JSONL dataset for fine-tuning (into the vault)")
    p.add_argument("person")
    p.add_argument("--role", choices=ROLES, default="them",
                   help="who replies: them = simulate the person (default), me = suggest your reply")
    p.add_argument("--split", choices=["train", "test", "all"], default="train", help="which part (default train)")
    p.add_argument("--out", help="output file (default: <vault>/persons/<id>/datasets/<role>-<split>.jsonl)")
    p.set_defaults(func=cmd_export_finetune)

    p = sub.add_parser("eval-style", parents=[common, split],
                       help="compare the style of candidate replies with the person's real held-out replies")
    p.add_argument("person")
    p.add_argument("--candidates", required=True, help='JSONL file: {"reply": "..."} per line, or chat records')
    p.add_argument("--role", choices=ROLES, default="them", help="whose replies to compare (default them)")
    p.add_argument("--seed", type=int, default=0, help="seed for the random-real-reply baseline (default 0)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_eval_style)

    p = sub.add_parser("settings", parents=[common], help="show or change this PC's settings (model, Ollama address)")
    p.add_argument("key", nargs="?", help="setting to show or change")
    p.add_argument("value", nargs="?", help="new value")
    p.add_argument("--unset", action="store_true", help="go back to the default")
    p.set_defaults(func=cmd_settings)

    p = sub.add_parser("doctor", parents=[common],
                       help="check hardware, chosen model, Ollama and missing models (installs nothing)")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("pack", parents=[common], help="write a saved person into an encrypted file for another PC")
    p.add_argument("person")
    p.add_argument("--out", required=True, help="pack file to write, e.g. E:\\person.cpack (not a git or company cloud folder)")
    p.add_argument("--no-index", action="store_true", help="leave the embedding index out (it can be rebuilt)")
    p.add_argument("--force", action="store_true", help="replace an existing file")
    p.set_defaults(func=cmd_pack)

    p = sub.add_parser("unpack", parents=[common], help="add the person in an encrypted pack file to this PC")
    p.add_argument("file")
    p.add_argument("--person", help="save under this id instead of the one in the pack")
    p.set_defaults(func=cmd_unpack)

    p = sub.add_parser("setup", parents=[common],
                       help="check this PC and install what chatsim needs (asks before every change)")
    p.add_argument("--check", action="store_true", help="only check the device and what is missing; change nothing")
    p.add_argument("--yes", action="store_true", help="answer yes to every question (installs and downloads)")
    p.add_argument("--model", help="fix this PC's chat model (saved in settings), e.g. qwen3:4b")
    p.add_argument("--no-models", action="store_true", help="do not download models")
    p.add_argument("--skip-tests", action="store_true", help="do not run the tests at the end")
    p.set_defaults(func=cmd_setup)

    model = argparse.ArgumentParser(add_help=False)
    model.add_argument("--model", help="chat model tag for this run (default: settings, else the hardware tier)")
    model.add_argument("--examples", type=int, help="example replies per answer (default: settings, else the tier)")
    model.add_argument("--retrieval", choices=RETRIEVAL_MODES, default="auto",
                       help="how examples are found: auto (embedding index if usable, else word overlap), "
                            "embedding, lexical, none")

    p = sub.add_parser("chat", parents=[common, model], help="chat with a simulation of a saved person")
    p.add_argument("person")
    p.add_argument("--mode", choices=ROLES, default="them",
                   help="them = the program answers as the person (default); me = it suggests your reply")
    p.add_argument("--timing", action="store_true", help="show the speed after each reply")
    p.set_defaults(func=cmd_chat)

    p = sub.add_parser("ui", parents=[common, model], help="open the chat page in your browser (local only)")
    p.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free port)")
    p.add_argument("--no-browser", action="store_true", help="only print the address")
    p.set_defaults(func=cmd_ui)

    p = sub.add_parser("index", parents=[common], help="build or update the embedding index of a saved person")
    p.add_argument("person")
    p.add_argument("--role", choices=list(ROLES) + ["both"], default="both", help="whose replies to index (default both)")
    p.add_argument("--rebuild", action="store_true", help="start over")
    p.set_defaults(func=cmd_index)

    p = sub.add_parser("eval-generate", parents=[common, model, split],
                       help="generate replies for held-out conversations (input for eval-style)")
    p.add_argument("person")
    p.add_argument("--role", choices=ROLES, default="them", help="whose replies to generate (default them)")
    p.add_argument("--limit", type=int, default=50, help="how many test conversations (default 50)")
    p.set_defaults(func=cmd_eval_generate)

    p = sub.add_parser("blind-test", parents=[common, model],
                       help="guess which reply is real: shows chat text, for the owner only")
    p.add_argument("person")
    p.add_argument("--role", choices=ROLES, default="them", help="whose replies to test (default them)")
    p.add_argument("--rounds", type=int, default=10, help="number of rounds (default 10)")
    p.add_argument("--test-fraction", type=float, default=DEFAULT_TEST_FRACTION, help="newest share used for testing")
    p.add_argument("--seed", type=int, help="fixed seed (default: different every run)")
    p.set_defaults(func=cmd_blind_test)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    _setup_stdio()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ImporterError, StoreError, CliError, OllamaError, SetupError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
