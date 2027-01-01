"""Encrypted person packs (P6-1): carry a saved person to another PC (DESIGN section 9, decision D29).

A pack file is: MAGIC, a 4-byte header length, a JSON header (format, key settings, salt, nonce; nothing
private, not even the person id), then the AES-256-GCM encryption of a zip archive that holds
manifest.json, person.json, messages.jsonl and, if present, index.sqlite. The key is made from the owner's
passphrase with scrypt (n=2^17, r=8, p=1: about 128 MB of memory, so guessing passphrases is slow). The header
is authenticated too (associated data): any change to the file makes unpacking fail, and nothing is saved.

Needs the `cryptography` package, which `chatsim setup` installs into .venv; the rest of chatsim works without it.
The passphrase is only ever typed at a hidden prompt, never given on the command line (shell history).
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import struct
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import __version__
from .index import FILE_NAME as INDEX_FILE
from .index import EmbeddingIndex
from .models import Message
from .store import KIND_PERSON, StoreError, Vault, inside_git_worktree, validate_person_id, write_text_file

MAGIC = b"CHATSIM-PACK\n"
FORMAT = 1
KDF = {"name": "scrypt", "n": 2 ** 17, "r": 8, "p": 1}
MIN_PASSPHRASE = 10
REQUIRED = ("person.json", "messages.jsonl")
ALLOWED = REQUIRED + (INDEX_FILE,)
MAX_HEADER = 4096


class PackError(StoreError):
    """A problem with a pack. The message is safe to show: never the passphrase or chat content."""


def _crypto():
    try:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    except ImportError:
        raise PackError("Packs need the 'cryptography' package. Run setup (chatsim.bat setup on Windows) once: it installs "
                        "it into .venv, which run_chatsim.py and chatsim.bat then use by themselves.") from None
    return AESGCM, Scrypt, InvalidTag


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: Any) -> bytes:
    try:
        return base64.b64decode(str(text), validate=True)
    except ValueError:
        raise PackError("The pack file is damaged (its header cannot be read).") from None


def _key(passphrase: str, salt: bytes, kdf: Dict[str, Any]) -> bytes:
    _, Scrypt, _ = _crypto()
    if kdf.get("name") != "scrypt" or not all(isinstance(kdf.get(k), int) for k in ("n", "r", "p")):
        raise PackError("This pack uses unknown key settings (was it made by a newer chatsim?).")
    n, r, p = kdf["n"], kdf["r"], kdf["p"]
    if not (2 ** 14 <= n <= 2 ** 20 and n & (n - 1) == 0 and 1 <= r <= 16 and 1 <= p <= 4) or len(salt) < 16:
        raise PackError("The pack file is damaged (its key settings are out of range).")
    text = unicodedata.normalize("NFC", passphrase)     # the same passphrase typed on another PC gives the same key
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(text.encode("utf-8"))


def company_cloud_folder(path: Path) -> bool:
    """True for OneDrive for work or school and SharePoint folders (AGENTS.md, rule 2: never for packs or the vault)."""
    resolved = Path(path).resolve()
    text = str(resolved).lower()
    root = os.environ.get("OneDriveCommercial")
    if root and (text == root.lower() or text.startswith(root.lower().rstrip("\\/") + os.sep)):
        return True
    return any(part.lower().startswith("onedrive - ") or "sharepoint" in part.lower() for part in resolved.parts)


def check_location(path: Path) -> None:
    if inside_git_worktree(Path(path).resolve().parent):
        raise PackError("Refusing to write a pack inside a git folder: private data must never reach git. Choose another folder.")
    if company_cloud_folder(path):
        raise PackError("Refusing a company-managed cloud folder (OneDrive for work or school, SharePoint). "
                        "Use a USB drive or a personal storage you trust.")


def _write_bytes(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_pack(vault: Vault, pid: str, out: Path, passphrase: str, include_index: bool = True,
              force: bool = False) -> Dict[str, Any]:
    """Write person `pid` into an encrypted pack file. Returns counts for the report (no chat content)."""
    AESGCM, _, _ = _crypto()
    out = Path(out)
    check_location(out)
    if out.exists() and not force:
        raise PackError(f"{out} exists already. Choose another name, or add --force to replace it.")
    if len(passphrase) < MIN_PASSPHRASE:
        raise PackError(f"Use a passphrase of at least {MIN_PASSPHRASE} characters (a few words are easiest to remember).")
    meta = vault.load_meta(pid)
    pdir = vault.person_dir(pid)
    files = {name: (pdir / name).read_bytes() for name in REQUIRED}
    index_info: Dict[str, Any] = {}
    if include_index and (pdir / INDEX_FILE).is_file():
        files[INDEX_FILE] = (pdir / INDEX_FILE).read_bytes()
        index_info = EmbeddingIndex(pdir / INDEX_FILE).info()
    manifest = {
        "format": FORMAT, "chatsim": __version__, "created": _now(), "person": pid,
        "messages": (meta.get("counts") or {}).get("total"), "parser": meta.get("parser"),
        "redaction_profile": meta.get("redaction_profile"),
        "index": {"model": index_info.get("model"), "dim": index_info.get("dim")} if index_info else None,
        "sha256": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for name, data in files.items():
            z.writestr(name, data)
    salt, nonce = os.urandom(16), os.urandom(12)
    header = json.dumps({"format": FORMAT, "kdf": dict(KDF, salt=_b64(salt)), "cipher": "AES-256-GCM",
                         "nonce": _b64(nonce)}, sort_keys=True).encode("ascii")
    prefix = MAGIC + struct.pack(">I", len(header)) + header
    blob = prefix + AESGCM(_key(passphrase, salt, KDF)).encrypt(nonce, buf.getvalue(), prefix)
    out.parent.mkdir(parents=True, exist_ok=True)
    _write_bytes(out, blob)
    return {"person": pid, "messages": manifest["messages"], "index": bool(index_info), "bytes": len(blob)}


def read_pack(path: Path, passphrase: str) -> Tuple[Dict[str, Any], Dict[str, bytes]]:
    """Decrypt and check a pack: (manifest, {file name: bytes}). Raises PackError; writes nothing."""
    AESGCM, _, InvalidTag = _crypto()
    data = Path(path).read_bytes()
    if not data.startswith(MAGIC) or len(data) < len(MAGIC) + 4:
        raise PackError("This is not a chatsim pack file.")
    (hlen,) = struct.unpack(">I", data[len(MAGIC):len(MAGIC) + 4])
    end = len(MAGIC) + 4 + hlen
    if hlen > MAX_HEADER or end > len(data):
        raise PackError("The pack file is damaged (its header cannot be read).")
    try:
        header = json.loads(data[len(MAGIC) + 4:end].decode("ascii"))
        kdf, nonce_text = dict(header["kdf"]), header["nonce"]
    except (ValueError, KeyError, TypeError):
        raise PackError("The pack file is damaged (its header cannot be read).") from None
    if header.get("format") != FORMAT or header.get("cipher") != "AES-256-GCM":
        raise PackError("This pack was made by a newer chatsim. Update the code (git pull) and try again.")
    key = _key(passphrase, _unb64(kdf.pop("salt", "")), kdf)
    try:
        plain = AESGCM(key).decrypt(_unb64(nonce_text), data[end:], data[:end])
    except (InvalidTag, ValueError):
        raise PackError("Wrong passphrase, or the pack file was changed or damaged. Nothing was saved.") from None
    try:
        with zipfile.ZipFile(io.BytesIO(plain)) as z:
            manifest = json.loads(z.read("manifest.json").decode("utf-8"))
            names = [n for n in manifest.get("sha256", {}) if n in ALLOWED]
            files = {n: z.read(n) for n in names}
    except (zipfile.BadZipFile, KeyError, ValueError):
        raise PackError("The pack's contents are damaged.") from None
    for name in REQUIRED:
        if name not in files:
            raise PackError(f"The pack has no {name}.")
    for name, blob in files.items():
        if hashlib.sha256(blob).hexdigest() != manifest["sha256"][name]:
            raise PackError("The pack's contents are damaged (a checksum does not match).")
    return manifest, files


def unpack(vault: Vault, path: Path, passphrase: str, person: Optional[str] = None,
           embedding_model: Optional[str] = None) -> Dict[str, Any]:
    """Add the person in a pack to `vault`: a new person is copied, a saved one is merged by message key."""
    manifest, files = read_pack(path, passphrase)
    pid = validate_person_id(person or str(manifest.get("person", "")))
    try:
        meta = json.loads(files["person.json"].decode("utf-8"))
        lines = files["messages.jsonl"].decode("utf-8").split("\n")
        messages: List[Message] = [Message.from_dict(json.loads(line)) for line in lines if line]
    except (ValueError, KeyError, TypeError):
        raise PackError("The pack's contents are damaged.") from None
    sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if vault.exists(pid):
        res = vault.add_import(
            pid, display_name=meta.get("display_name", pid), me_name=meta.get("me_name", ""),
            participants=meta.get("participants", []), source_format=meta.get("source_format", ""),
            messages=messages, redaction_profile=meta.get("redaction_profile"), parser=meta.get("parser"),
            import_info={"format": "pack", "sha256": sha, "parser": meta.get("parser"), "parsed": len(messages)},
            kind=meta.get("kind", KIND_PERSON),
        )
        if meta.get("note") and not res["meta"].get("note"):          # the pack's note, if this PC has none (D40)
            vault.set_note(pid, str(meta["note"]))
        new, added, total = False, res["added"], res["total"]
    else:
        pdir = vault.ensure_person_dir(pid)
        meta = dict(meta, id=pid, updated=_now())
        meta["imports"] = list(meta.get("imports", [])) + [
            {"format": "pack", "sha256": sha, "parser": meta.get("parser"), "parsed": len(messages),
             "added": len(messages), "duplicates": 0, "at": _now()}]
        write_text_file(pdir / "messages.jsonl", "".join(m.to_json() + "\n" for m in messages))
        write_text_file(pdir / "person.json", json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
        new, added, total = True, len(messages), len(messages)
    index_note = "no index in the pack"
    if INDEX_FILE in files:
        target = vault.person_dir(pid) / INDEX_FILE
        model = (manifest.get("index") or {}).get("model")
        if target.exists():
            index_note = "kept this PC's index (chatsim index PERSON adds the new messages)"
        elif embedding_model and model != embedding_model:
            index_note = f"index not copied: it was built with {model}, this PC uses {embedding_model} (chatsim index PERSON builds one)"
        else:
            _write_bytes(target, files[INDEX_FILE])
            index_note = f"index copied ({model})" + ("" if new else "; chatsim index PERSON adds the messages only this PC had")
    return {"person": pid, "new": new, "added": added, "total": total, "index": index_note}
