"""Datasets built from a saved person's messages (P2): exchanges, the time split, chat-format records.

Roles (see prompts.ROLES): "them" = the saved person replies (simulate them), "me" = the owner replies
(suggest my reply). In a chat record the one who replies is the `assistant` and the other side the `user`.
Nothing here prints or logs message text; the CLI reports counts only.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from .clean import iter_exchanges, merge_bursts, sessionize
from .models import Exchange, Message, Turn
from .prompts import check_role, detect_language, system_prompt

DEFAULT_CONTEXT_TURNS = 4
DEFAULT_TEST_FRACTION = 0.1


@dataclass
class Person:
    """A saved person loaded from the vault: metadata, messages and the two names."""

    pid: str
    meta: Dict[str, Any]
    messages: List[Message]

    @property
    def me(self) -> str:
        return self.meta["me_name"]

    @property
    def other(self) -> str:
        return next(p for p in self.meta["participants"] if p != self.me)

    def name_of(self, role: str) -> str:
        """Sender name of a role: "them" -> the saved person, "me" -> the owner."""
        return self.other if check_role(role) == "them" else self.me

    def role_of(self, sender: str) -> str:
        return "me" if sender == self.me else "them"

    def language(self) -> str:
        """prompts.LANG_ZH_HANT or LANG_OTHER, from the text messages of both sides."""
        return detect_language([m.text for m in self.messages if m.kind == "text"])


def load_person(vault, pid: str) -> Person:
    return Person(pid=pid, meta=vault.load_meta(pid), messages=vault.load_messages(pid))


def build_exchanges(
    messages: Sequence[Message],
    me: str,
    other: str,
    responder: str,
    context_turns: int = DEFAULT_CONTEXT_TURNS,
    replies_only: bool = True,
) -> List[Exchange]:
    """All (context -> reply) pairs where `responder` (one of `me`, `other`) answers, in time order."""
    if responder not in (me, other):
        raise ValueError("responder must be one of the two participants")
    sessions = sessionize(merge_bursts(messages))
    return list(iter_exchanges(sessions, responder, context_turns=context_turns, replies_only=replies_only))


def split_cutoff(exchanges: Sequence[Exchange], test_fraction: float = DEFAULT_TEST_FRACTION) -> Optional[str]:
    """Timestamp where the test period starts: about the newest `test_fraction` of the replies (None: no test set)."""
    if not 0 <= test_fraction < 1:
        raise ValueError("test_fraction must be at least 0 and below 1")
    starts = sorted(e.reply.start for e in exchanges)
    n_test = int(round(len(starts) * test_fraction))
    if n_test == 0:
        return None
    return starts[len(starts) - n_test]


def time_split(
    exchanges: Sequence[Exchange], test_fraction: float = DEFAULT_TEST_FRACTION
) -> Tuple[List[Exchange], List[Exchange]]:
    """Split by the reply's time: the newest part is the test set, the rest the training set.

    Every test reply starts later than every training reply: replies that start in the same
    minute as the cutoff all go to the test set. Deterministic (no randomness).
    """
    ordered = sorted(exchanges, key=lambda e: e.reply.start)   # stable for equal starts
    cutoff = split_cutoff(ordered, test_fraction)
    if cutoff is None:
        return list(ordered), []
    train = [e for e in ordered if e.reply.start < cutoff]
    test = [e for e in ordered if e.reply.start >= cutoff]
    return train, test


def bubble_text(bubble: str) -> str:
    """One bubble on one line: its own line breaks become spaces (decision D10)."""
    return " ".join(part.strip() for part in bubble.splitlines() if part.strip())


def turn_text(turn: Turn) -> str:
    """A turn as text: one bubble per line (decision D10)."""
    return "\n".join(t for t in (bubble_text(b) for b in turn.bubbles) if t)


def to_chat(exchange: Exchange, responder: str, system: str) -> Dict[str, Any]:
    """One exchange as a chat record: system, the context as user/assistant messages, the reply as the last assistant.

    Consecutive turns of the same side are joined into one message, and context that starts with the
    responder is dropped, so the messages alternate user/assistant and start with the user (most
    fine-tuning tools and chat templates expect that).
    """
    msgs: List[Dict[str, str]] = [{"role": "system", "content": system}]
    for turn in exchange.context:
        role = "assistant" if turn.sender == responder else "user"
        text = turn_text(turn)
        if not text:
            continue
        if msgs[-1]["role"] == role:
            msgs[-1]["content"] += "\n" + text
        else:
            msgs.append({"role": role, "content": text})
    while len(msgs) > 1 and msgs[1]["role"] == "assistant":
        del msgs[1]
    msgs.append({"role": "assistant", "content": turn_text(exchange.reply)})
    return {"messages": msgs}


def iter_chats(exchanges: Iterable[Exchange], responder: str, role: str, language: str) -> Iterator[Dict[str, Any]]:
    system = system_prompt(role, language)
    for ex in exchanges:
        yield to_chat(ex, responder, system)


def person_split(
    person: Person,
    role: str,
    context_turns: int = DEFAULT_CONTEXT_TURNS,
    test_fraction: float = DEFAULT_TEST_FRACTION,
) -> Tuple[List[Exchange], List[Exchange], Optional[str]]:
    """(train, test, cutoff) for one role of a saved person."""
    exchanges = build_exchanges(
        person.messages, person.me, person.other, person.name_of(role), context_turns=context_turns
    )
    train, test = time_split(exchanges, test_fraction)
    return train, test, (test[0].reply.start if test else None)
