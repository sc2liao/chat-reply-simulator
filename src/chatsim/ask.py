"""Ask the chat (P8-5, D42): answer the owner's questions from a saved chat.

The question is compared with every two turns in a row of the chat. The best matches are widened to the
conversation around them (a few turns before and after, inside one session), and the chat model answers from
those parts only and says on which date the answer appears (DESIGN section 20).

Search by meaning needs no index of its own: the example index (index.py) already holds a vector for the two
turns before each reply, of every side, so the same vectors serve here. A part with a vector scores by meaning
plus a little for shared words (exact names and places); without a usable index, shared words alone decide
(retrieve.LexicalSearch). Nothing is saved: the parts and the answer are shown to the owner only (chat text, rule 1).
"""
from __future__ import annotations

import array
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .dataset import Person
from .index import _dot, context_text, exchange_id, query_vector
from .llm import ChatResult, OllamaError, strip_think
from .models import Turn
from .prompts import ask_nothing, ask_part_header, ask_question, ask_system, colon, labels
from .retrieve import LexicalSearch, render_dialog, turn_dialog
from .runtime import QUERY_TURNS, Runtime, SetupError, index_for
from .store import Vault

PARTS = 3                 # parts of the chat given to the model
BEFORE, AFTER = 4, 4      # turns around a match
WORDS_WEIGHT = 0.3        # how much shared words add to the score by meaning
WEAK = 0.35               # by shared words alone: a part needs at least this share of the best score
ANSWER_TOKENS = 400
ANSWER_TEMPERATURE = 0.3
SEARCH_MODES = ("auto", "embedding", "lexical")
# Question words say what is asked, not what to look for: the search by shared words leaves them out, so "我們什麼時候
# 去台南？" looks for 去台南, not for every question with 什麼 in the chat. (Search by meaning gets the whole question.)
QUESTION_WORDS_ZH = ("什麼時候", "為什麼", "什麼", "怎麼樣", "怎麼", "哪一天", "哪裡", "哪天", "哪個", "多少", "是不是",
                     "有沒有", "我們", "你們", "他們", "誰", "嗎", "呢")
QUESTION_WORDS_EN = re.compile(r"\b(?:what|when|where|who|whom|which|why|how|did|do|does|we|you|i|the|a|an|to|of|is|"
                               r"are|was|were)\b", re.I)

Spot = Tuple[int, int]    # (session number, turn number): the second of two turns in a row


@dataclass
class Part:
    """Turns start..end-1 of one session: a piece of the chat around a match."""
    session: int
    start: int
    end: int
    score: float
    turns: List[Turn]

    @property
    def first(self) -> str:
        return self.turns[0].start

    @property
    def last(self) -> str:
        return self.turns[-1].end


@dataclass
class Answer:
    question: str
    text: str
    parts: List[Part]
    search: str                       # "embedding" or "lexical"
    note: str                         # how the chat was searched (no chat text)
    texts: List[str] = field(default_factory=list)    # the parts as given to the model (part_text)
    result: Optional[ChatResult] = None


def name_labels(person: Person) -> Dict[str, str]:
    """Speaker labels by key with the real names, for the owner's eyes and the model ("me" is the owner)."""
    base = {"me": person.me}
    if not person.is_group:
        base["them"] = person.other
    return person.speaker_labels(base)


def search_words(question: str) -> str:
    """The question without its question words (a space keeps the words around them apart); the whole question
    when nothing else is left."""
    text = question
    for word in QUESTION_WORDS_ZH:
        text = text.replace(word, " ")
    text = QUESTION_WORDS_EN.sub(" ", text)
    return text if text.strip(" ?？!！.。,，") else question


def _spots(sessions: Sequence[Sequence[Turn]]) -> Tuple[List[Spot], List[str]]:
    spots: List[Spot] = []
    texts: List[str] = []
    for s, turns in enumerate(sessions):
        for i in range(len(turns)):
            spots.append((s, i))
            texts.append("\n".join(t.text for t in turns[max(0, i - 1):i + 1]))
    return spots, texts


def _index_vectors(vault: Vault, person: Person, info: Dict[str, object]) -> Dict[Spot, array.array]:
    """Vectors of the example index by the spot they stand for: an exchange's context ends one turn before its reply."""
    sessions = person.sessions()
    where = {id(t): (s, i) for s, turns in enumerate(sessions) for i, t in enumerate(turns)}
    query_turns = int(info.get("query_turns") or QUERY_TURNS)
    lab = person.speaker_labels(labels(person.language()))
    index = index_for(vault, person)
    out: Dict[Spot, array.array] = {}
    for key in info.get("items", {}):                          # type: ignore[union-attr]
        if key == "me":
            who, role = person, "me"
        elif key == "them" and not person.is_group:
            who, role = person, "them"
        elif person.is_group and key[1:].isdigit() and 1 <= int(key[1:]) <= len(person.members):
            who, role = person.choose(key[1:]), "them"
        else:
            continue
        ids: Dict[str, Spot] = {}
        for ex in who.exchanges(role):
            spot = where.get(id(ex.context[-1]))
            if spot is not None:
                ids[exchange_id(key, context_text(ex, person, lab, query_turns), ex)] = spot
        for uid, vec in index.vectors(list(ids), key).items():
            out[ids[uid]] = vec
    return out


def _choose(sessions: Sequence[Sequence[Turn]], spots: Sequence[Spot], scores: Sequence[float], k: int,
            floor: float) -> List[Part]:
    """The k best spots above `floor`, each widened to its conversation; parts never overlap. In time order."""
    chosen: List[Part] = []
    for i in sorted(range(len(spots)), key=lambda j: scores[j], reverse=True):
        if scores[i] <= floor or len(chosen) == k:
            break
        s, c = spots[i]
        start, end = max(0, c - BEFORE), min(len(sessions[s]), c + AFTER + 1)
        if any(p.session == s and start < p.end and p.start < end for p in chosen):
            continue
        chosen.append(Part(s, start, end, scores[i], list(sessions[s][start:end])))
    chosen.sort(key=lambda p: (p.session, p.start))
    return chosen


def find_parts(vault: Vault, person: Person, question: str, rt: Runtime, k: int = PARTS,
               search: str = "auto") -> Tuple[List[Part], str, str]:
    """(parts, "embedding" or "lexical", a note without chat text)."""
    if search not in SEARCH_MODES:
        raise SetupError(f"search must be one of {SEARCH_MODES}")
    sessions = person.sessions()
    spots, texts = _spots(sessions)
    if not spots:
        return [], "lexical", "the chat has no messages"
    words = LexicalSearch(texts).scores(search_words(question))
    why = ""
    if search != "lexical":
        info = index_for(vault, person).info()
        if not info:
            why = "no embedding index yet (chatsim index PERSON builds one)"
        elif info.get("model") != rt.embedding_model:
            why = f"the index was built with {info.get('model')}, not {rt.embedding_model} (chatsim index PERSON --rebuild)"
        else:
            try:
                installed = rt.client.has_model(rt.embedding_model)
            except OllamaError:
                installed = False
            if not installed:
                why = f"{rt.embedding_model} is not installed (ollama pull {rt.embedding_model})"
            else:
                vectors = _index_vectors(vault, person, info)
                q = query_vector(rt.client.embed(rt.embedding_model, [question], keep_alive=rt.keep_alive,
                                                 options=rt.ollama_options())[0])
                scores = []
                for spot, w in zip(spots, words):
                    v = vectors.get(spot)
                    meaning = _dot(q, v) if v is not None and len(v) == len(q) else 0.0
                    scores.append(meaning + WORDS_WEIGHT * w)
                note = f"searched by meaning (the example index: {len(vectors)} of {len(spots)} places) and shared words"
                return _choose(sessions, spots, scores, k, floor=float("-inf")), "embedding", note
        if search == "embedding":
            raise SetupError(f"Cannot search by meaning: {why}")
    note = "searched by shared words" + (f"; {why}" if why else "")
    # Shared words alone also match common words ("what", "when"): far weaker matches than the best only make the
    # prompt longer (slow without a GPU) and give the model more to misread.
    floor = max(0.0, WEAK * max(words) - 1e-9)
    return _choose(sessions, spots, words, k, floor=floor), "lexical", note


def part_text(person: Person, part: Part, n: int) -> str:
    """A part as the model and the owner see it: a header with the dates, then one line per bubble."""
    language = person.language()
    body = render_dialog(turn_dialog(part.turns, person), name_labels(person), sep=colon(language))
    return ask_part_header(language, n, part.first, part.last) + "\n" + body


def build_messages(person: Person, question: str, texts: Sequence[str]) -> List[Dict[str, str]]:
    """The system prompt, then one user message: the parts (part_text) and the question."""
    language = person.language()
    if person.is_group:
        system = ask_system(language, person.me, group=str(person.meta.get("display_name") or person.pid))
    else:
        system = ask_system(language, person.me, other=person.other)
    return [{"role": "system", "content": system},
            {"role": "user", "content": "\n\n".join(texts) + "\n\n" + ask_question(language, question)}]


def ask(vault: Vault, person: Person, question: str, rt: Runtime, model: Optional[str] = None, k: int = PARTS,
        search: str = "auto", on_text: Optional[Callable[[str], None]] = None) -> Answer:
    """Find the parts of the chat about `question` and let the chat model answer from them.
    `on_text` receives the answer piece by piece while it is written."""
    question = question.strip()
    if not question:
        raise SetupError("Type a question first.")
    parts, how, note = find_parts(vault, person, question, rt, k=k, search=search)
    if not parts:
        return Answer(question, ask_nothing(person.language()), [], how, note)
    texts = [part_text(person, p, n) for n, p in enumerate(parts, 1)]
    options = dict(rt.ollama_options())
    options.update({"temperature": ANSWER_TEMPERATURE, "num_predict": ANSWER_TOKENS})
    result = rt.client.chat(model or rt.chat_model, build_messages(person, question, texts), options=options,
                            keep_alive=rt.keep_alive, on_text=on_text)
    return Answer(question, strip_think(result.text).strip(), parts, how, note, texts, result)
