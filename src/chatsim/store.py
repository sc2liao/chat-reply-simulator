"""The vault: private per-person storage that lives OUTSIDE the git repository.

Layout:
    <vault>/persons/<id>/person.json      metadata (names, counts, import log; "kind": "group" for a group chat)
    <vault>/persons/<id>/messages.jsonl   one JSON message per line (redacted text)

Later phases add more files next to these (index, adapters, ...), see docs/DESIGN.md.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

from .models import Message

SCHEMA_VERSION = 1
KIND_PERSON = "person"       # a chat of two (person.json has no "kind")
KIND_GROUP = "group"         # a group chat (D37): "kind": "group"
NOTE_MAX = 500               # characters of the owner's note (D40): every prompt carries it (slow without a GPU)
_RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}
_ID_RE = re.compile(r"[\w\-]{1,64}")   # used with fullmatch: "$" would also accept a final "\n"


class StoreError(Exception):
    """A problem with the vault. The message is safe to show to the user."""


def default_vault_path() -> Path:
    """$CHATSIM_HOME, else %LOCALAPPDATA%\\chatsim (Windows) or ~/.local/share/chatsim (Linux)."""
    env = os.environ.get("CHATSIM_HOME")
    if env:
        return Path(env)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "chatsim"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "chatsim"


def slugify(raw: str) -> str:
    """Make a safe folder id from a display name (letters of any language, digits, - and _)."""
    s = unicodedata.normalize("NFKC", raw or "").strip().lower()
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"[^\w\-]", "", s)
    s = re.sub(r"-{2,}", "-", s).strip("-_")
    s = s[:64].strip("-_")
    if not s:
        raise StoreError("Cannot make a person id from that name; pass --person with letters or digits.")
    if s in _RESERVED:
        s += "-1"
    return s


def validate_person_id(pid: str) -> str:
    if not isinstance(pid, str) or not _ID_RE.fullmatch(pid) or pid.lower() in _RESERVED:
        raise StoreError(f"Invalid person id {pid!r}: use letters, digits, '-' or '_' (max 64 characters).")
    return pid


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)   # no-op on Windows; keeps other users out on Linux
    except OSError:
        pass


def _atomic_write(path: Path, data: str) -> None:
    """Write via a temporary file + rename so a crash never leaves a half-written file."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write_text_file(path: Path, data: str) -> None:
    """Create the parent folders (owner-only where supported) and write `data` atomically, UTF-8 with \\n."""
    _private_dir(path.parent)
    _atomic_write(path, data)


def _parser_family(parser: str) -> str:
    """The importer's name of a parser id: "line_pc-v3" -> "line_pc" (see importers.parser_id)."""
    return parser.rsplit("-v", 1)[0]


def inside_git_worktree(path: Path) -> bool:
    """True if `path` lies inside a git working tree (a folder above it has .git). Private files must not go there."""
    p = Path(path).resolve()
    return any((parent / ".git").exists() for parent in [p, *p.parents])


class Vault:
    def __init__(self, root: Union[str, "os.PathLike[str]", None] = None):
        self.root = Path(root) if root else default_vault_path()

    # ---------------------------------------------------------------- paths
    @property
    def persons_dir(self) -> Path:
        return self.root / "persons"

    def person_dir(self, pid: str) -> Path:
        validate_person_id(pid)
        return self.persons_dir / pid

    def exists(self, pid: str) -> bool:
        return (self.person_dir(pid) / "person.json").is_file()

    def person_path(self, pid: str, *parts: str) -> Path:
        """A path inside a saved person's folder, e.g. person_path(pid, "datasets", "x.jsonl")."""
        if not self.exists(pid):
            raise StoreError(f"No saved person '{pid}'. Run `chatsim persons` to list them.")
        base = self.person_dir(pid)
        path = base.joinpath(*parts)
        if base.resolve() not in path.resolve().parents:
            raise StoreError("Refusing a path outside the person's folder.")
        return path

    def ensure_person_dir(self, pid: str) -> Path:
        """Create the vault, persons and person folders (owner-only where supported); returns the person folder."""
        pdir = self.person_dir(pid)
        for d in (self.root, self.persons_dir, pdir):
            _private_dir(d)
        return pdir

    def write_person_file(self, pid: str, parts: Sequence[str], data: str) -> Path:
        """Write a file inside a saved person's folder (folders created as needed); returns its path."""
        path = self.person_path(pid, *parts)
        write_text_file(path, data)
        return path

    # ---------------------------------------------------------------- reading
    def list_persons(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        if not self.persons_dir.is_dir():
            return out
        for d in sorted(self.persons_dir.iterdir()):
            meta = d / "person.json"
            if d.is_dir() and meta.is_file():
                try:
                    out.append(json.loads(meta.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    continue
        return out

    def load_meta(self, pid: str) -> Dict[str, Any]:
        path = self.person_dir(pid) / "person.json"
        if not path.is_file():
            raise StoreError(f"No saved person '{pid}'. Run `chatsim persons` to list them.")
        return json.loads(path.read_text(encoding="utf-8"))

    def load_messages(self, pid: str) -> List[Message]:
        path = self.person_dir(pid) / "messages.jsonl"
        if not path.is_file():
            raise StoreError(f"Saved person '{pid}' has no messages file.")
        out: List[Message] = []
        # newline="\n": split only on \n (JSON keeps U+2028 and friends raw inside strings).
        with open(path, "r", encoding="utf-8", newline="\n") as f:
            for line in f:
                line = line.rstrip("\n")
                if line:
                    out.append(Message.from_dict(json.loads(line)))
        return out

    # ---------------------------------------------------------------- writing
    @staticmethod
    def _check_compatible(
        pid: str,
        meta: Dict[str, Any],
        me_name: str,
        participants: Sequence[str],
        redaction_profile: Optional[str],
        parser: Optional[str],
        kind: str = KIND_PERSON,
    ) -> None:
        """Raise StoreError if an import with these settings must not be merged into saved person `pid`."""
        saved_kind = meta.get("kind", KIND_PERSON)
        if saved_kind != kind:
            raise StoreError(
                f"'{pid}' is saved as a {'group chat' if saved_kind == KIND_GROUP else 'chat between two people'}, "
                f"but this file is imported as a {'group chat' if kind == KIND_GROUP else 'chat between two people'}. "
                "Use a different --person id if this is another chat"
                + (", or add --group if this is the same group." if saved_kind == KIND_GROUP else ".")
            )
        if meta.get("me_name") != me_name:
            raise StoreError(
                f"Person '{pid}' was saved with you as '{meta.get('me_name')}', not '{me_name}'. "
                "Use the same --me name, or a different --person id."
            )
        # A group gains members over time (new members are added to the saved list); a chat of two must match.
        if kind != KIND_GROUP and sorted(meta.get("participants", [])) != sorted(participants):
            raise StoreError(
                f"The participants in this file differ from those saved for '{pid}'. "
                "Use a different --person id if this is another chat."
            )
        saved_profile = meta.get("redaction_profile")
        if redaction_profile and saved_profile and saved_profile != redaction_profile:
            raise StoreError(
                f"'{pid}' was saved with redaction '{saved_profile}', but this import uses '{redaction_profile}'. "
                "Mixing them would create duplicate messages. Remove the person and import all exports again "
                "(keep your original export files), or use the same settings as before."
            )
        saved_parser = meta.get("parser")
        if parser and saved_parser and _parser_family(saved_parser) != _parser_family(parser):
            raise StoreError(
                f"'{pid}' was saved from a '{_parser_family(saved_parser)}' export, but this file is a "
                f"'{_parser_family(parser)}' export. One person comes from one kind of export, because the apps write "
                "stickers, calls and notices differently and the same message would be stored twice (D36). "
                "Import this file as a new person with --person NEW_ID, compare the two with `chatsim stats`, "
                "and remove the old one if the new one is complete."
            )
        if parser and saved_parser != parser:
            raise StoreError(
                f"'{pid}' was saved with parser '{saved_parser or 'unknown (an older chatsim)'}', "
                f"but this import uses '{parser}'. The parser changed how messages are read, so mixing "
                "them could create duplicate messages. Remove the person and import all exports again "
                "(keep your original export files)."
            )

    def plan_import(
        self,
        pid: str,
        *,
        me_name: str,
        participants: Sequence[str],
        messages: Sequence[Message],
        redaction_profile: Optional[str] = None,
        parser: Optional[str] = None,
        kind: str = KIND_PERSON,
    ) -> Dict[str, Any]:
        """What `add_import` would do, without writing anything. Raises StoreError like add_import.

        Returns {"exists", "would_add", "duplicates", "saved_total", "saved_first", "saved_last",
        "in_saved_period", "duplicates_in_saved_period"}. The last two count the file's messages
        that fall inside the saved time range: an export of the same chat repeats the saved
        messages there, while a different chat with someone of the same name repeats none.
        """
        if not self.exists(pid):
            return {
                "exists": False, "would_add": len({m.key() for m in messages}), "duplicates": 0,
                "saved_total": 0, "saved_first": None, "saved_last": None,
                "in_saved_period": 0, "duplicates_in_saved_period": 0,
            }
        meta = self.load_meta(pid)
        self._check_compatible(pid, meta, me_name, participants, redaction_profile, parser, kind)
        existing = self.load_messages(pid)
        have = {m.key() for m in existing}
        first = existing[0].ts if existing else None
        last = existing[-1].ts if existing else None
        new_keys = set()
        in_period = dup_in_period = 0
        for m in messages:
            k = m.key()
            if k not in have:
                new_keys.add(k)
            if first is not None and first <= m.ts <= last:     # ISO timestamps compare as text
                in_period += 1
                if k in have:
                    dup_in_period += 1
        return {
            "exists": True, "would_add": len(new_keys), "duplicates": len(messages) - len(new_keys),
            "saved_total": len(existing), "saved_first": first, "saved_last": last,
            "in_saved_period": in_period, "duplicates_in_saved_period": dup_in_period,
        }

    def add_import(
        self,
        pid: str,
        *,
        display_name: str,
        me_name: str,
        participants: Sequence[str],
        source_format: str,
        messages: Sequence[Message],
        import_info: Optional[Dict[str, Any]] = None,
        redaction_profile: Optional[str] = None,
        parser: Optional[str] = None,
        kind: str = KIND_PERSON,
    ) -> Dict[str, Any]:
        """Merge `messages` into person `pid` (created if new). `kind` KIND_GROUP saves a group chat (D37):
        its participants may grow with later imports (new names are added at the end, so member numbers stay).

        Messages already stored (same ts/sender/text/seq) are skipped, so importing
        an overlapping or identical export is safe. That key comes from the parser
        and the redaction, so every import of one person must use the same
        `redaction_profile` (see clean.redaction_profile) and the same `parser`
        (see importers.parser_id); a mismatch is refused. A person saved without a
        parser (by chatsim before parser versions were recorded) is refused too.
        Returns {"added", "duplicates", "total", "already_imported", "meta"}.
        """
        pdir = self.person_dir(pid)
        meta_path = pdir / "person.json"
        existing: List[Message] = []
        meta: Dict[str, Any]
        if meta_path.is_file():
            meta = self.load_meta(pid)
            self._check_compatible(pid, meta, me_name, participants, redaction_profile, parser, kind)
            existing = self.load_messages(pid)
            if kind == KIND_GROUP:
                saved = list(meta.get("participants", []))
                meta["participants"] = saved + [p for p in participants if p not in saved]
        else:
            meta = {
                "schema_version": SCHEMA_VERSION,
                "id": pid,
                "display_name": display_name,
                "me_name": me_name,
                "participants": list(participants),
                "source_format": source_format,
                "created": _now(),
                "imports": [],
            }
            if kind == KIND_GROUP:
                meta["kind"] = KIND_GROUP

        have = {m.key() for m in existing}
        new: List[Message] = []
        for m in messages:
            k = m.key()
            if k not in have:
                have.add(k)
                new.append(m)
        merged = existing + new
        merged.sort(key=lambda m: m.ts)  # stable: keeps file order inside a minute

        if redaction_profile and not meta.get("redaction_profile"):
            meta["redaction_profile"] = redaction_profile
        if parser and not meta.get("parser"):
            meta["parser"] = parser   # only reached for a new person: a missing parser is refused above

        info = dict(import_info or {})
        sha = info.get("sha256")
        already = bool(sha) and any(i.get("sha256") == sha for i in meta.get("imports", []))
        info.update({"at": _now(), "added": len(new), "duplicates": len(messages) - len(new)})
        meta["imports"] = list(meta.get("imports", [])) + [info]

        counts = Counter(m.kind for m in merged)
        meta["counts"] = {"total": len(merged), **dict(sorted(counts.items()))}
        meta["first_ts"] = merged[0].ts if merged else None
        meta["last_ts"] = merged[-1].ts if merged else None
        meta["updated"] = _now()

        _private_dir(self.root)
        _private_dir(self.persons_dir)
        _private_dir(pdir)
        _atomic_write(pdir / "messages.jsonl", "".join(m.to_json() + "\n" for m in merged))
        _atomic_write(meta_path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
        return {
            "added": len(new),
            "duplicates": len(messages) - len(new),
            "total": len(merged),
            "already_imported": already,
            "meta": meta,
        }

    def set_note(self, pid: str, note: str) -> Dict[str, Any]:
        """Save the owner's note about a chat (person.json "note", D40); '' removes it. Returns the new metadata."""
        meta = self.load_meta(pid)
        note = (note or "").strip()
        if len(note) > NOTE_MAX:
            raise StoreError(f"The note is too long: {len(note)} characters, at most {NOTE_MAX}.")
        if note:
            meta["note"] = note
        else:
            meta.pop("note", None)
        meta["updated"] = _now()
        _atomic_write(self.person_dir(pid) / "person.json", json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
        return meta

    def remove_person(self, pid: str) -> None:
        pdir = self.person_dir(pid)
        if not pdir.is_dir():
            raise StoreError(f"No saved person '{pid}'.")
        if pdir.resolve().parent != self.persons_dir.resolve():
            raise StoreError("Refusing to delete a folder outside the vault.")
        shutil.rmtree(pdir)
