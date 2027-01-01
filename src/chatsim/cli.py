"""Command-line interface.

Rule: output contains counts and ids, never message text.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .ask import PARTS, SEARCH_MODES, ask as ask_chat
from .clean import REDACT_MODES
from .dataset import (DEFAULT_CONTEXT_TURNS, DEFAULT_TEST_FRACTION, MemberError, Person, bubble_text, iter_chats,
                      load_person, person_split)
from .importers import IMPORTERS, ImporterError
from .importers.whatsapp_txt import DATE_ORDERS
from .importing import events_text, fmt_counts, prepare_import, save_import, sniff_file
from .index import EmbeddingIndex
from .index import FILE_NAME as INDEX_FILE
from .llm import OllamaError
from .metrics import style_distance, style_metrics
from .prompts import ROLES, labels
from .runtime import QUERY_TURNS, RETRIEVAL_MODES, SetupError, index_for, make_simulator, resolve
from .settings import DEFAULTS as SETTING_DEFAULTS
from .settings import SPEC as SETTING_SPEC
from .settings import load_overrides, load_settings, set_value, settings_path
from . import hw, pack
from .setup_pc import PcSetup
from .uninstall_pc import PcUninstall
from .simulate import LiveTurn, Simulator, run_chat
from .stats import compute_stats, format_stats
from .store import StoreError, Vault, inside_git_worktree, write_text_file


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


def _fmt(d: Dict[str, int]) -> str:
    return fmt_counts(d)


# ------------------------------------------------------------------ commands
DATE_ORDER_TEXT = {"dmy": "day/month/year", "mdy": "month/day/year", "ymd": "year/month/day"}


def cmd_sniff(args: argparse.Namespace) -> int:
    s = sniff_file(Path(args.file), date_order=args.date_order)
    print(f"file: {s.file_name}  ({s.size} bytes, {s.lines} lines)")
    print("format scores: " + ", ".join(f"{n} {v:.2f}" for n, v in s.scores.items()))
    if s.error:
        print(f"detected: none ({s.error})")
        return 1
    print(f"detected: {s.format}")
    print("participants: " + ", ".join(f"{n} ({c} messages)" for n, c in s.participants.items()))
    if s.suggested_me:
        print(f"you are probably: {s.suggested_me} (the file's header names the other person); use --me \"{s.suggested_me}\"")
    if s.looks_like_group:
        print(f"group chat: {len(s.participants)} people wrote; import it with --group"
              + (" (its id comes from the header unless you give --person ID)" if s.partner else " --person ID"))
    print(f"messages: {s.messages}  ({_fmt(s.kinds)})")
    print(f"system lines skipped: {events_text(s.system_events, s.events)}")
    if s.uncertain_date_order:
        print("dates: they fit both day/month/year and month/day/year; import with --date-order dmy "
              "(31/1/26 is 31 January) or --date-order mdy (1/31/26)")
    elif s.date_order:
        how = "as given with --date-order" if args.date_order else "read from the file"
        print(f"dates: {DATE_ORDER_TEXT.get(s.date_order, s.date_order)} ({how})")
    for w in s.warnings:
        print(f"warning: {w}")
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    names = [n for n in args.names.split(",")] if args.names else None
    p = prepare_import(vault, Path(args.file), args.me, person=args.person, names=names, redact=args.redact,
                       fmt=args.format, on_warning=lambda w: print(f"warning: {w}", file=sys.stderr), group=args.group,
                       date_order=args.date_order)
    print(f"format: {p.format}")
    if p.date_order:
        print(f"dates: {DATE_ORDER_TEXT.get(p.date_order, p.date_order)}")
    if p.is_group:
        print(f"group chat: {p.members} members besides you in this file")
    print(
        f"messages parsed: {p.parsed}  (empty dropped {p.dropped_empty}, "
        f"system lines skipped {events_text(p.system_events, p.events)})"
    )
    print(f"kept: {len(p.messages)}  ({_fmt(p.kinds)})")
    red = p.redactions
    if args.redact == "off":
        print("redaction: OFF - links, numbers and e-mails are stored as they are")
    else:
        print(
            f"redacted: {red['url']} links, {red['email']} e-mails, {red['id']} ID numbers, "
            f"{red['number']} number runs (in {red['messages_changed']} messages)"
        )
    plan, pid = p.plan, p.pid
    if plan["exists"]:
        print(
            f"person id: {pid} (adds to the saved person: {plan['saved_total']} messages, "
            f"{str(plan['saved_first'])[:10]} .. {str(plan['saved_last'])[:10]}; "
            f"{plan['would_add']} new, {plan['duplicates']} already saved)"
        )
    else:
        print(f"person id: {pid} (new {'group chat' if p.is_group else 'person'})")
    if p.another_chat and not args.merge:
        raise ImporterError(
            p.another_chat_text() + " Save it as another person with --person NEW_ID, "
            "or add --merge if it really is the same chat."
        )
    if args.dry_run:
        print("dry run: nothing was saved")
        return 0
    res = save_import(vault, p)
    if res["already_imported"]:
        print("note: this exact file was imported before")
    print(f"saved: {res['added']} new, {res['duplicates']} already saved; {res['total']} messages in total")
    print(f"vault: {vault.root}")
    if res["added"] and p.is_group:
        print(f"next: chatsim members {pid} (names and numbers), chatsim index {pid} (better example search; again "
              f"after each import), then chatsim gui or chatsim chat {pid} --as NAME")
    elif res["added"]:
        print(f"next: chatsim index {pid} (better example search; again after each import), "
              f"then chatsim gui, chatsim chat {pid} or chatsim ui")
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
        group = f", group of {len(p.get('participants', [])) - 1} + you" if p.get("kind") == "group" else ""
        left = EmbeddingIndex(vault.person_dir(p["id"]) / INDEX_FILE).unfinished()
        note = (f"  (example index {int(100 * left['done'] / max(left['total'], 1))}% built: "
                f"index {p['id']} goes on)") if left else ""
        print(f"  {p['id']}  messages {c.get('total', 0)}  {first} .. {last}  [{p.get('source_format', '?')}{group}]{note}")
    return 0


def cmd_members(args: argparse.Namespace) -> int:
    """Member numbers and names of a saved chat: for the owner, who chooses with --as (names, never message text)."""
    person = load_person(Vault(args.vault), args.person)
    counts: Dict[str, int] = {}
    for m in person.messages:
        counts[m.sender] = counts.get(m.sender, 0) + 1
    if person.is_group:
        print(f"{person.pid} is a group chat with {len(person.members)} members besides you; "
              "choose one with --as NAME or --as NUMBER:")
    else:
        print(f"{person.pid} is a chat between two people:")
    for i, name in enumerate(person.members, 1):
        print(f"  {i:>3}  {name}  ({counts.get(name, 0)} messages)")
    return 0


def _person(vault: Vault, args: argparse.Namespace, role: Optional[str] = "them") -> Person:
    """The saved chat named on the command line, with the member from --as. In a group chat, role "them"
    (or role None: a conversation, which always has someone on the other side) needs that member."""
    person = load_person(vault, args.person, getattr(args, "member", None))
    if person.is_group and person.member is None and role != "me":
        raise MemberError(person.member_help("Choose the member to simulate"))
    return person


def _role_tag(person: Person, role: str) -> str:
    """Role in file names: "them", "me", and "them-member3" for member 3 of a group."""
    return f"{role}-member{person.member_number(person.member)}" if person.is_group and role == "them" else role


def _items_text(items: Dict[str, int]) -> str:
    """Index items per role, with group members as member1, member2, ... (no names)."""
    return ", ".join(f"{'member' + k[1:] if k[:1] == 'm' and k[1:].isdigit() else k} {n}" for k, n in sorted(items.items()))


def cmd_stats(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    person = load_person(vault, args.person)
    stats = compute_stats(person.messages, person.me, person.members if person.is_group else person.other)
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


def cmd_note(args: argparse.Namespace) -> int:
    """Shows the owner's note on purpose (it is the owner's own text about a real person: agents use invented data)."""
    vault = Vault(args.vault)
    if args.clear or args.text is not None:
        meta = vault.set_note(args.person, "" if args.clear else args.text)
        note = meta.get("note", "")
        print(f"note saved for {args.person} ({len(note)} characters); it is added to every prompt from the next conversation on"
              if note else f"note removed for {args.person}")
        return 0
    note = str(vault.load_meta(args.person).get("note") or "")
    print(note if note else f"no note for {args.person}. Add one with: chatsim note {args.person} \"TEXT\"")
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
    person = _person(vault, args, args.role)
    train, test, cutoff = person_split(person, args.role, args.context_turns, args.test_fraction)
    chosen = {"train": train, "test": test, "all": train + test}[args.split]
    language = person.language()
    with_time = bool(load_settings(vault.root).get("time_in_prompt", True))      # as the runtime's prompt (D40)
    chats = list(iter_chats(chosen, person.name_of(args.role), args.role, language, person, time_in_prompt=with_time))
    data = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chats)
    name = f"{_role_tag(person, args.role)}-{args.split}"
    if args.out:
        out = _private_output(Path(args.out))
        write_text_file(out, data)
    else:
        out = vault.write_person_file(person.pid, ["datasets", name + ".jsonl"], data)
    manifest = {
        "format": "chat-messages-v1",
        "person": person.pid,
        "role": args.role,
        **({"group": True, "member": person.member_number(person.member) if args.role == "them" else None}
           if person.is_group else {}),
        "split": args.split,
        "context_turns": args.context_turns,
        "test_fraction": args.test_fraction,
        "test_period_from": cutoff,
        "counts": {"train": len(train), "test": len(test), "written": len(chats)},
        "language": language,
        "prompt": {"time": with_time, "note": bool(person.note)},     # what follows the system prompt (D40)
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
    person = _person(vault, args, args.role)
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
        status = (f"index {info['model']}, " + _items_text(info["items"])) \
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
    from .app import Core
    from .webui import WebUI
    vault = Vault(args.vault)
    ui = WebUI(Core(vault, model=args.model, examples=args.examples, retrieval=args.retrieval), port=args.port)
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


def _show_error_window(text: str) -> None:
    """An error must be seen even when the window was started by a double-click (pythonw: no console)."""
    if sys.stderr is not None:
        print(f"error: {text}", file=sys.stderr)
        return
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "chatsim", 0x10)
        except Exception:
            pass


def cmd_gui(args: argparse.Namespace) -> int:
    """The desktop window (D32). It shows chat text (for the owner); nothing is printed."""
    try:
        from .gui import run_gui
    except ImportError as exc:
        if getattr(exc, "name", "") in ("tkinter", "_tkinter"):
            _show_error_window("The chatsim window needs Tkinter, which this Python does not have (Debian/Ubuntu: "
                               "sudo apt install python3-tk). The web page works without it: chatsim ui")
        else:
            _show_error_window(f"The chatsim window could not start: {exc}")
        return 2
    try:
        return run_gui(Vault(args.vault), model=args.model, examples=args.examples, retrieval=args.retrieval,
                       import_file=Path(args.file) if args.file else None)
    except Exception as exc:                 # e.g. no screen (tk.TclError)
        _show_error_window(f"The chatsim window could not start: {exc}")
        return 2


def cmd_uninstall(args: argparse.Namespace) -> int:
    return PcUninstall(Vault(args.vault), yes=args.yes, check_only=args.check, remove_ollama=args.ollama,
                       remove_data=args.data).run()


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
    person = _person(vault, args, None)
    rt = resolve(vault, model=args.model, examples=args.examples)
    notes: List[str] = []
    sim = _simulator(vault, person, rt, args.retrieval, notes=notes)
    sim.picker(args.mode)                      # build it now, so its note is shown before the first message
    when = "for every message" if sim.refresh == "turn" else "once per conversation (/clear picks new ones)"
    who = f"{person.member} (member {person.member_number(person.member)} of {person.pid})" if person.is_group else person.pid
    print(f"simulating {who} with {rt.chat_model}; {rt.examples} example replies, chosen {when}")
    for n in notes:
        print(f"  {n}")
    if sim.start_warm_up(args.mode) is not None:
        print("  the model is loaded in the background while you type (setting preload)")
    return run_chat(sim, args.mode, show_timing=args.timing)


def cmd_ask(args: argparse.Namespace) -> int:
    """Questions about a saved chat, answered from parts of it (P8-5, D42). Shows chat text: for the owner."""
    if args.parts < 1:
        raise CliError("--parts must be 1 or more")
    vault = Vault(args.vault)
    person = load_person(vault, args.person)
    rt = resolve(vault, model=args.model)

    def one(question: str) -> None:
        streamed: List[str] = []

        def on_text(piece: str) -> None:
            if not streamed:
                piece = piece.lstrip()
            streamed.append(piece)
            print(piece, end="", flush=True)

        print("answer: ", end="", flush=True)
        answer = ask_chat(vault, person, question, rt, k=args.parts, search=args.search, on_text=on_text)
        print("" if streamed else answer.text)
        if streamed:
            print()
        print(f"  ({answer.note}; {rt.chat_model})")
        if answer.parts:
            print("  from: " + "; ".join(text.split("\n", 1)[0] for text in answer.texts))
        if args.show:
            for text in answer.texts:
                print()
                print(text)
        if args.timing and answer.result is not None:
            print(f"  [{answer.result.timing()}]")

    if args.question:
        one(args.question)
        return 0
    print(f"Ask about {person.pid} with {rt.chat_model}: one question per line; an empty line or /quit ends. "
          "Nothing is saved.")
    while True:
        try:
            line = input("ask> ").strip()
        except EOFError:
            break
        if not line or line in ("/quit", "/exit", "/q"):
            break
        one(line)
    return 0


def cmd_index(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    every = str(args.member or "").strip().lower() == "all"
    person = load_person(vault, args.person, None if every else args.member)
    rt = resolve(vault)
    if not rt.client.has_model(rt.embedding_model):
        raise OllamaError(f"The embedding model '{rt.embedding_model}' is not on this PC. "
                          f"Download it once with:  ollama pull {rt.embedding_model}")
    roles = list(ROLES) if args.role == "both" else [args.role]
    if person.is_group and person.member is None:          # no --as (or --as all): every member's replies
        roles = ["members" if r == "them" else r for r in roles]
    index = index_for(vault, person)

    def progress(done: int, total: int) -> None:
        print(f"  embedded {done}/{total}", flush=True)

    try:
        res = index.build(person, rt.client, rt.embedding_model, roles, labels(person.language()),
                          query_turns=QUERY_TURNS, rebuild=args.rebuild, progress=progress,
                          keep_alive=rt.keep_alive, options=rt.ollama_options())
    except KeyboardInterrupt:                  # Ctrl+C: every finished batch is saved (D39)
        print("stopped; saved so far: items " + (_items_text(index.info().get("items") or {}) or "none")
              + ". Run the same command again to go on from there.")
        return 130
    info = index.info()
    print(("rebuilt" if res["rebuilt"] or args.rebuild else "updated")
          + f" index for {person.pid} with {rt.embedding_model}: {res['added']} added, {res['kept']} kept, "
          f"{res['removed']} removed; items " + _items_text(info["items"]) + f"; vector size {info['dim']}")
    return 0


def _even_sample(items: List, n: int) -> List:
    """n items spread evenly over the list (deterministic)."""
    if n >= len(items):
        return list(items)
    step = len(items) / n
    return [items[int(i * step)] for i in range(n)]


def _context_transcript(person: Person, ex) -> List[LiveTurn]:
    """A held-out conversation as a live transcript ("me", "them", and other group members as "m<N>")."""
    return [LiveTurn(person.live_role(t.sender), [bubble_text(b) for b in t.bubbles]) for t in ex.context]


def cmd_eval_generate(args: argparse.Namespace) -> int:
    vault = Vault(args.vault)
    person = _person(vault, args, args.role)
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
        bubbles, result = sim.reply(_context_transcript(person, ex), args.role, now=ex.reply.start)
        seconds += result.total_seconds
        rows.append({"reply_ts": ex.reply.start, "reply": "\n".join(bubbles)})
        print(f"  generated {i}/{len(chosen)} ({result.total_seconds:.1f} s)", flush=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    out = vault.write_person_file(person.pid, ["evals", f"candidates-{_role_tag(person, args.role)}-{stamp}.jsonl"], data)
    meta = {"person": person.pid, "role": args.role, "model": rt.chat_model, "retrieval": args.retrieval,
            **({"member": person.member_number(person.member)} if person.is_group and args.role == "them" else {}),
            "examples": rt.examples, "test_period_from": cutoff, "generated": len(rows),
            "seconds_total": round(seconds, 1), "created": _now(), "chatsim": __version__}
    write_text_file(out.with_name(out.name[:-len(".jsonl")] + ".meta.json"), json.dumps(meta, indent=2) + "\n")
    print(f"wrote {len(rows)} candidate replies to {out} (average {seconds / max(len(rows), 1):.1f} s per reply)")
    member = f" --as {person.member_number(person.member)}" if person.is_group and args.role == "them" else ""
    print(f"next: chatsim eval-style {person.pid} --role {args.role}{member} --candidates \"{out}\"")
    return 0


def cmd_blind_test(args: argparse.Namespace) -> int:
    """Shows chat text on purpose: the owner judges real against generated replies (never run by agents on real data)."""
    vault = Vault(args.vault)
    person = _person(vault, args, args.role)
    rt = resolve(vault, model=args.model, examples=args.examples)
    train, test, cutoff = person_split(person, args.role, DEFAULT_CONTEXT_TURNS, args.test_fraction)
    if not test:
        raise CliError("Not enough replies for a test set. Import more of the chat or raise --test-fraction.")
    rng = random.Random(args.seed)
    rounds = rng.sample(test, min(args.rounds, len(test)))
    sim = _simulator(vault, person, rt, args.retrieval, before=cutoff, refresh="turn")
    lab = person.speaker_labels(labels(person.language()))
    print(f"blind test: {len(rounds)} rounds. Each round shows a conversation and two replies of "
          f"'{lab[person.role_key(args.role)]}': one real, one generated by {rt.chat_model}.")
    correct = answered = 0
    for n, ex in enumerate(rounds, 1):
        try:
            generated, _ = sim.reply(_context_transcript(person, ex), args.role, now=ex.reply.start)
        except OllamaError as exc:
            print(f"error: {exc}")
            break
        real = [bubble_text(b) for b in ex.reply.bubbles]
        print(f"\n--- round {n}/{len(rounds)}")
        for t in ex.context:
            for b in t.bubbles:
                print(f"  {lab[person.key_of(t.sender)]}: {bubble_text(b)}")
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
    if person.is_group and args.role == "them":
        record["member"] = person.member_number(person.member)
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

    date_order_help = ("WhatsApp: how the phone writes dates, dmy (31/1/26) or mdy (1/31/26); needed only when "
                       "the file fits both")
    p = sub.add_parser("sniff", help="detect the format of an export file and show what it contains (nothing is saved)")
    p.add_argument("file")
    p.add_argument("--date-order", choices=list(DATE_ORDERS), help=date_order_help)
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
    p.add_argument("--group", action="store_true",
                   help="save a group chat (more than two people); its id comes from --person or the file's header")
    p.add_argument("--date-order", choices=list(DATE_ORDERS), help=date_order_help)
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("persons", parents=[common], help="list saved people")
    p.set_defaults(func=cmd_persons)

    p = sub.add_parser("members", parents=[common],
                       help="list the member numbers and names of a saved chat (for --as in group chats)")
    p.add_argument("person")
    p.set_defaults(func=cmd_members)

    p = sub.add_parser("stats", parents=[common], help="show numbers about a saved person's chat")
    p.add_argument("person")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("remove", parents=[common], help="delete a saved person (cannot be undone)")
    p.add_argument("person")
    p.add_argument("--yes", action="store_true", help="confirm the deletion")
    p.set_defaults(func=cmd_remove)

    p = sub.add_parser("note", parents=[common],
                       help="show or set your note about a saved chat (who they are, how you know them); added to the prompts")
    p.add_argument("person")
    p.add_argument("text", nargs="?", help="the new note (in quotes); without it the note is shown")
    p.add_argument("--clear", action="store_true", help="remove the note")
    p.set_defaults(func=cmd_note)

    p = sub.add_parser("where", parents=[common], help="print the vault folder")
    p.set_defaults(func=cmd_where)

    member = argparse.ArgumentParser(add_help=False)
    member.add_argument("--as", dest="member", metavar="MEMBER",
                        help="group chats: the member to simulate, by name or number (chatsim members PERSON)")

    split = argparse.ArgumentParser(add_help=False)
    split.add_argument("--context-turns", type=int, default=DEFAULT_CONTEXT_TURNS,
                       help=f"turns before the reply used as context (default {DEFAULT_CONTEXT_TURNS})")
    split.add_argument("--test-fraction", type=float, default=DEFAULT_TEST_FRACTION,
                       help=f"newest share of the replies kept for testing (default {DEFAULT_TEST_FRACTION})")

    p = sub.add_parser("export-finetune", parents=[common, split, member],
                       help="write a chat-format JSONL dataset for fine-tuning (into the vault)")
    p.add_argument("person")
    p.add_argument("--role", choices=ROLES, default="them",
                   help="who replies: them = simulate the person (default), me = suggest your reply")
    p.add_argument("--split", choices=["train", "test", "all"], default="train", help="which part (default train)")
    p.add_argument("--out", help="output file (default: <vault>/persons/<id>/datasets/<role>-<split>.jsonl; "
                                 "a group member's: them-member<N>-<split>.jsonl)")
    p.set_defaults(func=cmd_export_finetune)

    p = sub.add_parser("eval-style", parents=[common, split, member],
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

    p = sub.add_parser("uninstall", parents=[common],
                       help="remove what setup installed: models, .venv; asks before every change")
    p.add_argument("--check", action="store_true", help="only list what would be removed; change nothing")
    p.add_argument("--yes", action="store_true", help="answer yes to every question")
    p.add_argument("--ollama", action="store_true", help="also uninstall Ollama itself (other programs may use it)")
    p.add_argument("--data", action="store_true", help="also delete the saved people and this PC's settings")
    p.set_defaults(func=cmd_uninstall)

    model = argparse.ArgumentParser(add_help=False)
    model.add_argument("--model", help="chat model tag for this run (default: settings, else the hardware tier)")
    model.add_argument("--examples", type=int, help="example replies per answer (default: settings, else the tier)")
    model.add_argument("--retrieval", choices=RETRIEVAL_MODES, default="auto",
                       help="how examples are found: auto (embedding index if usable, else word overlap), "
                            "embedding, lexical, none")

    p = sub.add_parser("chat", parents=[common, model, member], help="chat with a simulation of a saved person")
    p.add_argument("person")
    p.add_argument("--mode", choices=ROLES, default="them",
                   help="them = the program answers as the person (default); me = it suggests your reply")
    p.add_argument("--timing", action="store_true", help="show the speed after each reply")
    p.set_defaults(func=cmd_chat)

    p = sub.add_parser("gui", parents=[common, model],
                       help="open the chatsim window (also: double-click chatsim.bat); shows chat text")
    p.add_argument("file", nargs="?", help="a chat export to open in the import dialog (a file dropped onto "
                                           "chatsim.bat comes here)")
    p.set_defaults(func=cmd_gui)

    p = sub.add_parser("ui", parents=[common, model], help="open the chat page in your browser (local only)")
    p.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free port)")
    p.add_argument("--no-browser", action="store_true", help="only print the address")
    p.set_defaults(func=cmd_ui)

    p = sub.add_parser("ask", parents=[common],
                       help="ask a question about a saved chat; the answer comes from the chat's own messages (shows chat text)")
    p.add_argument("person")
    p.add_argument("question", nargs="?", help="the question; without it, questions are read one per line")
    p.add_argument("--model", help="chat model tag for this run (default: settings, else the hardware tier)")
    p.add_argument("--search", choices=SEARCH_MODES, default="auto",
                   help="auto (by meaning with the example index when it is usable, else shared words), embedding, lexical")
    p.add_argument("--parts", type=int, default=PARTS, help=f"parts of the chat given to the model (default {PARTS})")
    p.add_argument("--show", action="store_true", help="also print the parts of the chat that the answer comes from")
    p.add_argument("--timing", action="store_true", help="show the speed after each answer")
    p.set_defaults(func=cmd_ask)

    p = sub.add_parser("index", parents=[common], help="build or update the embedding index of a saved person")
    p.add_argument("person")
    p.add_argument("--role", choices=list(ROLES) + ["both"], default="both", help="whose replies to index (default both)")
    p.add_argument("--as", dest="member", metavar="MEMBER",
                   help="group chats: only this member's replies (name or number); default all members")
    p.add_argument("--rebuild", action="store_true", help="start over")
    p.set_defaults(func=cmd_index)

    p = sub.add_parser("eval-generate", parents=[common, model, split, member],
                       help="generate replies for held-out conversations (input for eval-style)")
    p.add_argument("person")
    p.add_argument("--role", choices=ROLES, default="them", help="whose replies to generate (default them)")
    p.add_argument("--limit", type=int, default=50, help="how many test conversations (default 50)")
    p.set_defaults(func=cmd_eval_generate)

    p = sub.add_parser("blind-test", parents=[common, model, member],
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
