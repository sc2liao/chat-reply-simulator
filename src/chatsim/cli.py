"""Command-line interface.

Rule: output contains counts and ids, never message text.
"""
from __future__ import annotations

import argparse
import codecs
import hashlib
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import __version__
from .clean import REDACT_MODES, assign_seq, redact_messages, redaction_profile
from .importers import IMPORTERS, ImporterError, detect, parser_id
from .models import KIND_EMPTY
from .stats import compute_stats, format_stats
from .store import StoreError, Vault, slugify


def _setup_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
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


# ------------------------------------------------------------------ parser
def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--vault", help="vault folder (default: $CHATSIM_HOME, else the per-user data folder)")

    parser = argparse.ArgumentParser(
        prog="chatsim",
        description="Chat-reply simulator - Phase 1: import chat exports and keep them as saved people.",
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
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    _setup_stdio()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ImporterError, StoreError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
