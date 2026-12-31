"""Per-person embedding index (P4-1, P4-2): <vault>/persons/<id>/index.sqlite.

Each exchange's context (the last `query_turns` turns before the reply, rendered by
retrieve.render_dialog) is embedded once with the embedding model and stored as a unit-length
float32 vector, keyed by a hash of the exchange. `build` embeds only exchanges that are not in the
index yet and removes vanished ones; a different embedding model, vector size, label set or
query_turns makes it start over (vectors of different models cannot be compared).
Search is brute-force cosine similarity in pure Python (no numpy, decision D9).
The index holds no message text, only ids, roles, reply times and vectors; it is still private
(it is derived from the chat) and stays in the vault like everything else.
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import operator
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from .dataset import Person, build_exchanges, turn_text
from .llm import OllamaClient, OllamaError
from .models import Exchange
from .retrieve import render_dialog, turn_dialog

FORMAT = "1"
FILE_NAME = "index.sqlite"
_dot = getattr(math, "sumprod", None) or (lambda a, b: sum(map(operator.mul, a, b)))


def exchange_id(role: str, text: str, ex: Exchange) -> str:
    raw = "\x1f".join([role, text, turn_text(ex.reply), ex.reply.start])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def normalize(vec: Sequence[float]) -> array.array:
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return array.array("f", (v / norm for v in vec))


def context_text(ex: Exchange, person: Person, labels: Dict[str, str], query_turns: int) -> str:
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
    ) -> Dict[str, int]:
        """Bring the index up to date for `roles`. Returns {"added", "kept", "removed", "rebuilt"}."""
        settings = {"format": FORMAT, "model": model, "query_turns": str(query_turns),
                    "labels": json.dumps(labels, ensure_ascii=False, sort_keys=True)}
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
            for role in roles:
                exchanges = build_exchanges(person.messages, person.me, person.other, person.name_of(role),
                                            context_turns=context_turns)
                wanted = {}
                for ex in exchanges:
                    text = context_text(ex, person, labels, query_turns)
                    wanted[exchange_id(role, text, ex)] = (ex.reply.start, text)
                have = {r[0] for r in con.execute("SELECT id FROM items WHERE role = ?", (role,))}
                gone = have - wanted.keys()
                con.executemany("DELETE FROM items WHERE id = ?", [(i,) for i in gone])
                removed += len(gone)
                kept += len(have & wanted.keys())
                todo.extend((i, role, ts, text) for i, (ts, text) in wanted.items() if i not in have)

            texts = sorted({t for _, _, _, t in todo})
            vectors: Dict[str, bytes] = {}
            for start in range(0, len(texts), batch_size):
                batch = texts[start:start + batch_size]
                for text, vec in zip(batch, client.embed(model, batch, keep_alive=keep_alive, options=options)):
                    if dim and len(vec) != dim:
                        raise OllamaError(f"The embedding size changed ({len(vec)} instead of {dim}); run index --rebuild.")
                    if not dim:
                        dim = len(vec)
                        con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('dim', ?)", (str(dim),))
                    vectors[text] = normalize(vec).tobytes()
                if progress:
                    progress(min(start + batch_size, len(texts)), len(texts))
            con.executemany(
                "INSERT OR REPLACE INTO items (id, role, reply_ts, vector) VALUES (?, ?, ?, ?)",
                [(i, role, ts, vectors[text]) for i, role, ts, text in todo],
            )
            con.commit()
        return {"added": len(todo), "kept": kept, "removed": removed, "rebuilt": rebuilt}

    def vectors(self, ids: Sequence[str]) -> Dict[str, array.array]:
        """Stored vectors for the given ids (missing ids are left out)."""
        out: Dict[str, array.array] = {}
        if not self.exists() or not ids:
            return out
        wanted = set(ids)
        with closing(self._connect()) as con:
            for i, blob in con.execute("SELECT id, vector FROM items"):
                if i in wanted:
                    out[i] = array.array("f", blob)
        return out


class EmbeddingSearch:
    """Scorer for retrieve.ExamplePicker: cosine similarity between the query and each exchange's context."""

    def __init__(self, index: EmbeddingIndex, client: OllamaClient, model: str, role: str,
                 exchanges: Sequence[Exchange], texts: Sequence[str],
                 keep_alive: Union[str, int] = "10m", options: Optional[Dict[str, Any]] = None):
        self.client = client
        self.model = model
        self.keep_alive = keep_alive
        self.options = options
        ids = [exchange_id(role, t, ex) for ex, t in zip(exchanges, texts)]
        stored = index.vectors(ids)
        self.vectors: List[Optional[array.array]] = [stored.get(i) for i in ids]
        self.missing = sum(1 for v in self.vectors if v is None)

    def scores(self, query: str) -> List[float]:
        q = normalize(self.client.embed(self.model, [query], keep_alive=self.keep_alive, options=self.options)[0])
        return [_dot(q, v) if v is not None and len(v) == len(q) else -1.0 for v in self.vectors]
