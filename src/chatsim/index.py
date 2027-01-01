"""Per-person embedding index (P4-1, P4-2): <vault>/persons/<id>/index.sqlite.

Each exchange's context (the last `query_turns` turns before the reply, rendered by
retrieve.render_dialog) is embedded once with the embedding model and stored as a unit-length
float32 vector, keyed by a hash of the exchange. `build` embeds only exchanges that are not in the
index yet and removes vanished ones; a different embedding model, vector size, label set or
query_turns makes it start over (vectors of different models cannot be compared). Each batch is saved
when it is done, newest replies first, so a build that is stopped goes on where it stopped (D39). While a build
has work left, the meta key `pending` holds how many items are still to embed; it is removed when the build is done,
so `unfinished()` tells a paused or stopped build (D45). `stop` pauses a build after the current batch.
Search is brute-force cosine similarity in pure Python (no numpy, decision D9).
The index holds no message text, only ids, roles, reply times and vectors; it is still private
(it is derived from the chat) and stays in the vault like everything else.

The `role` column holds the speaker key of the one who replies (dataset.Person.role_key): "me" or "them" in a
chat of two, "me" or "m<N>" (member N) in a group chat (D37), so one group index serves every member and holds
no names. A group's index also records prompts.GROUP_SPEAKERS, the way its members are labelled.
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import operator
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from .dataset import Person, turn_text
from .llm import OllamaClient, OllamaError
from .models import Exchange
from .prompts import GROUP_SPEAKERS
from .retrieve import render_dialog, turn_dialog

FORMAT = "1"
FILE_NAME = "index.sqlite"
_dot = getattr(math, "sumprod", None) or (lambda a, b: sum(map(operator.mul, a, b)))


def query_vector(vec: Sequence[float]) -> List[float]:
    """A question's unit vector as Python floats: compared with thousands of stored vectors, it is then turned into
    floats once instead of once per comparison (about 15% faster with math.sumprod; the scores are the same)."""
    return normalize(vec).tolist()


def exchange_id(role: str, text: str, ex: Exchange) -> str:
    raw = "\x1f".join([role, text, turn_text(ex.reply), ex.reply.start])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def normalize(vec: Sequence[float]) -> array.array:
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return array.array("f", (v / norm for v in vec))


def context_text(ex: Exchange, person: Person, labels: Dict[str, str], query_turns: int) -> str:
    """`labels`: every speaker key of the chat (Person.speaker_labels)."""
    return render_dialog(turn_dialog(ex.context[-query_turns:], person), labels)


class EmbeddingIndex:
    def __init__(self, path: Path):
        self.path = Path(path)

    def exists(self) -> bool:
        return self.path.is_file()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.path))
        con.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        con.execute(
            "CREATE TABLE IF NOT EXISTS items (id TEXT PRIMARY KEY, role TEXT NOT NULL, "
            "reply_ts TEXT NOT NULL, vector BLOB NOT NULL)"
        )
        return con

    def meta(self) -> Dict[str, str]:
        if not self.exists():
            return {}
        with closing(self._connect()) as con:
            return dict(con.execute("SELECT key, value FROM meta").fetchall())

    def info(self) -> Dict[str, object]:
        """Model, vector size, settings and item counts per role (for `doctor` and `index`)."""
        if not self.exists():
            return {}
        with closing(self._connect()) as con:
            meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
            counts = dict(con.execute("SELECT role, COUNT(*) FROM items GROUP BY role").fetchall())
        return {"model": meta.get("model"), "dim": int(meta.get("dim") or 0),
                "query_turns": int(meta.get("query_turns") or 0), "items": counts}

    def unfinished(self) -> Optional[Dict[str, int]]:
        """{"done", "total"} (items) when a build stopped before its end (paused, window closed, PC turned off), else None."""
        if not self.exists():
            return None
        with closing(self._connect()) as con:
            row = con.execute("SELECT value FROM meta WHERE key = 'pending'").fetchone()
            if not row or not int(row[0] or 0):
                return None
            done = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        return {"done": int(done), "total": int(done) + int(row[0])}

    def build(
        self,
        person: Person,
        client: OllamaClient,
        model: str,
        roles: Sequence[str],
        labels: Dict[str, str],
        query_turns: int = 2,
        context_turns: int = 4,
        batch_size: int = 32,
        rebuild: bool = False,
        progress: Optional[Callable[[int, int], None]] = None,
        keep_alive: Union[str, int] = "5m",
        options: Optional[Dict[str, Any]] = None,
        stop: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, int]:
        """Bring the index up to date for `roles`: "me", "them" (in a group: the chosen member) or "members"
        (in a group: every member; in a chat of two the same as "them"). Only the roles given are touched.
        `labels`: prompts.labels of the chat's language. `stop()` returning true pauses the build after the current
        batch (the work is kept; the next build goes on). Returns {"added", "kept", "removed", "rebuilt", "stopped",
        "left"}: "added" counts the items saved by this call, "left" the items still to embed."""
        settings = {"format": FORMAT, "model": model, "query_turns": str(query_turns),
                    "labels": json.dumps(labels, ensure_ascii=False, sort_keys=True)}
        if person.is_group:
            settings["speakers"] = GROUP_SPEAKERS          # member names are not stored, only how they are used
        speaker_labels = person.speaker_labels(labels)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as con:
            meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
            stale_settings = any(meta.get(k) != v for k, v in settings.items())
            rebuilt = int(bool(rebuild or (meta and stale_settings)))
            if rebuild or stale_settings:
                con.execute("DELETE FROM items")
                con.execute("DELETE FROM meta")
                con.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", settings.items())
                meta = dict(settings)
            dim = int(meta.get("dim") or 0)

            todo: List[Tuple[str, str, str, str]] = []      # (id, role, reply_ts, text)
            kept = removed = 0
            targets: List[Tuple[str, Person, str]] = []      # (key in the index, the chat as seen by it, role)
            for role in roles:
                if role == "members" and person.is_group:
                    targets += [(f"m{i}", replace(person, member=name), "them") for i, name in enumerate(person.members, 1)]
                else:
                    role = "them" if role == "members" else role
                    targets.append((person.role_key(role), person, role))
            for key, who, role in targets:
                wanted = {}
                for ex in who.exchanges(role, context_turns):
                    text = context_text(ex, person, speaker_labels, query_turns)
                    wanted[exchange_id(key, text, ex)] = (ex.reply.start, text)
                have = {r[0] for r in con.execute("SELECT id FROM items WHERE role = ?", (key,))}
                gone = have - wanted.keys()
                con.executemany("DELETE FROM items WHERE id = ?", [(i,) for i in gone])
                removed += len(gone)
                kept += len(have & wanted.keys())
                todo.extend((i, key, ts, text) for i, (ts, text) in wanted.items() if i not in have)
            con.commit()

            # Every batch is saved as soon as it is embedded, so a build that stops (window closed, Ctrl+C, Ollama
            # gone) keeps its work and the next one goes on from there (D39). Newest replies first, and the replies
            # of the simulated side before the owner's ("me"): a part-built index already helps the core mode.
            todo.sort(key=lambda row: row[2], reverse=True)
            todo.sort(key=lambda row: row[1] == "me")
            rows_of: Dict[str, List[Tuple[str, str, str]]] = {}      # text -> rows that use it (texts can repeat)
            for i, key, ts, text in todo:
                rows_of.setdefault(text, []).append((i, key, ts))
            texts = list(rows_of)
            left = len(todo)
            self._set_pending(con, left)
            con.commit()
            stopped = 0
            for start in range(0, len(texts), batch_size):
                if stop is not None and stop():
                    stopped = 1
                    break
                batch = texts[start:start + batch_size]
                rows: List[Tuple[str, str, str, bytes]] = []
                for text, vec in zip(batch, client.embed(model, batch, keep_alive=keep_alive, options=options)):
                    if dim and len(vec) != dim:
                        raise OllamaError(f"The embedding size changed ({len(vec)} instead of {dim}); run index --rebuild.")
                    if not dim:
                        dim = len(vec)
                        con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('dim', ?)", (str(dim),))
                    blob = normalize(vec).tobytes()
                    rows.extend((i, key, ts, blob) for i, key, ts in rows_of[text])
                con.executemany("INSERT OR REPLACE INTO items (id, role, reply_ts, vector) VALUES (?, ?, ?, ?)", rows)
                left -= len(rows)
                self._set_pending(con, left)
                con.commit()
                if progress:
                    progress(min(start + batch_size, len(texts)), len(texts))
        return {"added": len(todo) - left, "kept": kept, "removed": removed, "rebuilt": rebuilt,
                "stopped": stopped, "left": left}

    @staticmethod
    def _set_pending(con: sqlite3.Connection, left: int) -> None:
        if left > 0:
            con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('pending', ?)", (str(left),))
        else:
            con.execute("DELETE FROM meta WHERE key = 'pending'")

    def vectors(self, ids: Sequence[str], role: Optional[str] = None) -> Dict[str, array.array]:
        """Stored vectors for the given ids (missing ids are left out); `role` reads only that speaker's rows."""
        out: Dict[str, array.array] = {}
        if not self.exists() or not ids:
            return out
        wanted = set(ids)
        query, args = ("SELECT id, vector FROM items WHERE role = ?", (role,)) if role else ("SELECT id, vector FROM items", ())
        with closing(self._connect()) as con:
            for i, blob in con.execute(query, args):
                if i in wanted:
                    out[i] = array.array("f", blob)
        return out


class EmbeddingSearch:
    """Scorer for retrieve.ExamplePicker: cosine similarity between the query and each exchange's context."""

    def __init__(self, index: EmbeddingIndex, client: OllamaClient, model: str, role: str,
                 exchanges: Sequence[Exchange], texts: Sequence[str],
                 keep_alive: Union[str, int] = "10m", options: Optional[Dict[str, Any]] = None):
        """`role`: the speaker key of the one who replies (Person.role_key), as stored in the index."""
        self.client = client
        self.model = model
        self.keep_alive = keep_alive
        self.options = options
        ids = [exchange_id(role, t, ex) for ex, t in zip(exchanges, texts)]
        stored = index.vectors(ids, role)
        self.vectors: List[Optional[array.array]] = [stored.get(i) for i in ids]
        self.missing = sum(1 for v in self.vectors if v is None)

    def warm_up(self) -> None:
        """Load the embedding model now with a tiny request, so the first search does not wait for it (D38)."""
        self.client.embed(self.model, ["."], keep_alive=self.keep_alive, options=self.options)

    def scores(self, query: str) -> List[float]:
        q = query_vector(self.client.embed(self.model, [query], keep_alive=self.keep_alive, options=self.options)[0])
        return [_dot(q, v) if v is not None and len(v) == len(q) else -1.0 for v in self.vectors]
