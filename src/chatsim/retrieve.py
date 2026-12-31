"""Choosing example exchanges for the prompt (route A, P3/P4).

Each candidate exchange is scored by how similar its context is to the live conversation, then
the best ones are picked with a little preference for recent ones and without repeating the same
reply. Two scorers share one interface (`scores(query_text) -> list of floats`):

* LexicalSearch: TF-IDF over character pairs (Chinese) and words (other scripts). Needs no model,
  so it works on every PC from the first import (the P3 baseline and the fallback).
* index.EmbeddingSearch (P4): cosine similarity of embedding vectors from the person's index.

Texts are rendered the same way for indexing and for queries (render_dialog), see DESIGN section 6.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Callable, Dict, List, Optional, Protocol, Sequence, Tuple

from .dataset import Person, bubble_text, turn_text
from .models import Exchange, Turn

Dialog = List[Tuple[str, List[str]]]        # [(speaker key "me"/"them"/"m<N>", [bubbles]), ...] (Person.key_of)

_WORD_RE = re.compile(r"[A-Za-z0-9']+")
_CJK_RUN_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]+")


def turn_dialog(turns: Sequence[Turn], person: Person) -> Dialog:
    return [(person.key_of(t.sender), [bubble_text(b) for b in t.bubbles]) for t in turns]


def render_dialog(dialog: Dialog, labels: Dict[str, str], sep: str = "：") -> str:
    """One line per bubble: "<label><sep><bubble>". The same rendering is used for the index and the query.
    `labels` holds every speaker key of the dialog (Person.speaker_labels)."""
    return "\n".join(f"{labels[role]}{sep}{b}" for role, bubbles in dialog for b in bubbles if b)


def tokens(text: str) -> List[str]:
    """Character pairs of Chinese runs (a lone character counts as itself) plus lower-case words."""
    out = [w.lower() for w in _WORD_RE.findall(text)]
    for run in _CJK_RUN_RE.findall(text):
        out.extend(run if len(run) == 1 else [run[i:i + 2] for i in range(len(run) - 1)])
    return out


class Scorer(Protocol):
    def scores(self, query: str) -> List[float]:
        ...


class LexicalSearch:
    """TF-IDF cosine similarity between a query and fixed documents."""

    def __init__(self, documents: Sequence[str]):
        counts = [Counter(tokens(d)) for d in documents]
        df: Counter = Counter()
        for c in counts:
            df.update(c.keys())
        n = len(documents)
        self.idf = {t: math.log((1 + n) / (1 + d)) + 1.0 for t, d in df.items()}
        self.docs = [self._weigh(c) for c in counts]

    def _weigh(self, counts: Counter) -> Dict[str, float]:
        vec = {t: (1 + math.log(c)) * self.idf.get(t, 0.0) for t, c in counts.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {t: v / norm for t, v in vec.items()}

    def scores(self, query: str) -> List[float]:
        q = self._weigh(Counter(tokens(query)))
        return [sum(w * doc.get(t, 0.0) for t, w in q.items()) for doc in self.docs]


def select(
    exchanges: Sequence[Exchange],
    scores: Sequence[float],
    k: int,
    recency_weight: float = 0.05,
) -> List[Exchange]:
    """The k best exchanges by score (+ a small bonus for newer ones), no reply text twice.

    `exchanges` must be in time order. Returned with the most similar LAST, nearest to the live conversation.
    With no overlap at all (every score 0) this simply picks the most recent exchanges.
    """
    n = len(exchanges)
    if not n or k <= 0:
        return []
    bonus = [recency_weight * i / max(n - 1, 1) for i in range(n)]
    order = sorted(range(n), key=lambda i: scores[i] + bonus[i], reverse=True)
    chosen: List[int] = []
    seen_replies, seen_contexts = set(), set()
    for i in order:
        reply = turn_text(exchanges[i].reply)
        context = "\n".join(turn_text(t) for t in exchanges[i].context)
        if reply in seen_replies or context in seen_contexts:
            continue
        chosen.append(i)
        seen_replies.add(reply)
        seen_contexts.add(context)
        if len(chosen) == k:
            break
    chosen.sort(key=lambda i: scores[i] + bonus[i])
    return [exchanges[i] for i in chosen]


class ExamplePicker:
    """Example exchanges for one role from a saved person (optionally only those before `before`)."""

    def __init__(
        self,
        person: Person,
        exchanges: Sequence[Exchange],
        labels: Dict[str, str],
        query_turns: int = 2,
        scorer_factory: Optional[Callable[[List[Exchange], List[str]], Scorer]] = None,
        before: Optional[str] = None,
        name: str = "lexical",
    ):
        self.person = person
        self.labels = person.speaker_labels(labels)       # a group adds its members' names
        self.query_turns = query_turns
        self.name = name
        self.exchanges = [e for e in exchanges if before is None or e.reply.start < before]
        self.texts = [self.context_text(e) for e in self.exchanges]
        factory = scorer_factory or (lambda _ex, texts: LexicalSearch(texts))
        self.scorer = factory(self.exchanges, self.texts)

    def context_text(self, ex: Exchange) -> str:
        return render_dialog(turn_dialog(ex.context[-self.query_turns:], self.person), self.labels)

    def query_text(self, dialog: Dialog) -> str:
        return render_dialog(dialog[-self.query_turns:], self.labels)

    def pick(self, dialog: Dialog, k: int) -> List[Exchange]:
        if not self.exchanges or k <= 0:
            return []
        return select(self.exchanges, self.scorer.scores(self.query_text(dialog)), k)
