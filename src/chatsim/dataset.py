"""Datasets built from a saved person's messages (P2): exchanges, the time split, chat-format records.

Roles (see prompts.ROLES): "them" = the saved person replies (simulate them), "me" = the owner replies
(suggest my reply). In a chat record the one who replies is the `assistant` and the other side the `user`.
Nothing here prints or logs message text; the CLI reports counts only.

Group chats (P8-4, D37): a saved chat with `"kind": "group"` in person.json. Its members are the participants
except the owner, numbered from 1 in the saved order (member numbers name them in files, stats and logs). Role
"them" is the member chosen with Person.choose (`--as` on the command line); the context of a reply may hold
turns of any member, and the prompts label those turns with the members' names.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from .clean import iter_exchanges, merge_bursts, sessionize
from .models import Exchange, Message, Turn
from .prompts import check_role, colon, context_lines, detect_language, labels, someone, system_prompt
from .store import KIND_GROUP     # person.json "kind" of a group chat; a chat of two has no "kind"

DEFAULT_CONTEXT_TURNS = 4
DEFAULT_TEST_FRACTION = 0.1
_MEMBER_KEY_RE = re.compile(r"m(\d+)")


class MemberError(ValueError):
    """A group chat needs a member to simulate, or the given member is unknown. Safe to show (names, no text)."""


@dataclass
class Person:
    """A saved chat loaded from the vault: metadata, messages, and in a group chat the member simulated as "them"."""

    pid: str
    meta: Dict[str, Any]
    messages: List[Message]
    member: Optional[str] = None                     # group chats: the member's name (see choose)
    _language: Optional[str] = field(default=None, repr=False, compare=False)
    # Worked-out values that depend only on the messages (sessions); copies made by choose() share it.
    _cache: Dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def me(self) -> str:
        return self.meta["me_name"]

    @property
    def note(self) -> str:
        """The owner's note about this chat (person.json "note", D40); '' if none. Private, like the messages."""
        return str(self.meta.get("note") or "").strip()

    @property
    def is_group(self) -> bool:
        return self.meta.get("kind") == KIND_GROUP

    @property
    def members(self) -> List[str]:
        """Everyone except the owner, in the saved order. Member numbers count from 1 in this order."""
        return [p for p in self.meta.get("participants", []) if p != self.me]

    @property
    def other(self) -> str:
        """The one simulated in role "them": the other person, or the chosen member of a group."""
        if self.member is not None:
            return self.member
        if self.is_group:
            raise MemberError(self.member_help("Choose the member to simulate"))
        return self.members[0]

    def member_number(self, name: str) -> int:
        """1, 2, ... for a member; 0 for a name that is not a member."""
        try:
            return self.members.index(name) + 1
        except ValueError:
            return 0

    def member_help(self, start: str) -> str:
        """`start`, then how to choose a member and the list of members (names: for the owner's eyes only)."""
        listed = ", ".join(f"{i} {n}" for i, n in enumerate(self.members, 1))
        return (f"{start}: '{self.pid}' is a group chat. Give the member's name or number "
                f"(--as NAME or --as NUMBER; in the window, the member box). Members: {listed or 'none'}.")

    def choose(self, member: Optional[str]) -> "Person":
        """This chat with `member` (a name, or a member number) simulated in role "them". None: nobody chosen."""
        if member is None or not str(member).strip():
            return replace(self, member=None)
        value = str(member).strip()
        members = self.members
        if value in members:
            name = value
        elif value.isdigit() and 1 <= int(value) <= len(members):
            name = members[int(value) - 1]
        else:
            raise MemberError(self.member_help(f"'{value}' is not a member") if self.is_group else
                              f"'{value}' is not the other person of '{self.pid}' (--as is for group chats).")
        return replace(self, member=name if self.is_group else None)

    def most_active_member(self) -> Optional[str]:
        """The member with the most messages (ties: the first in the saved order)."""
        counts: Dict[str, int] = {}
        for m in self.messages:
            counts[m.sender] = counts.get(m.sender, 0) + 1
        members = self.members
        return max(members, key=lambda n: (counts.get(n, 0), -members.index(n))) if members else None

    def name_of(self, role: str) -> str:
        """Sender name of a role: "them" -> the saved person (or the chosen member), "me" -> the owner."""
        return self.other if check_role(role) == "them" else self.me

    def role_of(self, sender: str) -> str:
        """"me" for the owner, "them" for anyone else (a chat of two; see key_of for groups)."""
        return "me" if sender == self.me else "them"

    def key_of(self, sender: str) -> str:
        """Speaker key in prompts and the index: "me"; "them" in a chat of two; "m<N>" for member N of a group."""
        if sender == self.me:
            return "me"
        if not self.is_group:
            return "them"
        return f"m{self.member_number(sender)}"

    def role_key(self, role: str) -> str:
        """Speaker key of the one who writes in `role` (in a group, role "them" needs a chosen member)."""
        return "me" if check_role(role) == "me" else self.key_of(self.other)

    def live_role(self, sender: str) -> str:
        """A sender as a live-conversation role: "me", "them" (the simulated one) or "m<N>" (another group member)."""
        if sender == self.me:
            return "me"
        if not self.is_group or (self.member is not None and sender == self.member):
            return "them"
        return self.key_of(sender)

    def live_key(self, role: str) -> str:
        """The speaker key of a live-conversation role (see live_role)."""
        return self.role_key("them") if role == "them" else role

    def speaker_labels(self, base: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        """Labels by speaker key: `base` (prompts.labels; default: this chat's language) plus, in a group,
        each member's name under "m<N>" and a word for an unknown sender under "m0"."""
        lab = dict(base if base is not None else labels(self.language()))
        if self.is_group:
            for i, name in enumerate(self.members, 1):
                lab[f"m{i}"] = name
            lab["m0"] = someone(self.language())
        return lab

    def speaker(self, role: str) -> Optional[str]:
        """For the group prompts: the label of the one who writes in `role`; None in a chat of two."""
        if not self.is_group:
            return None
        return self.speaker_labels()[self.role_key(role)]

    def sessions(self) -> List[List[Turn]]:
        """The chat as sessions of turns (bursts merged). Worked out once and shared with the copies made by
        choose(): building an index of a group asks for the exchanges of every member."""
        hit = self._cache.get("sessions")
        if hit is None or hit[0] != len(self.messages):
            hit = (len(self.messages), sessionize(merge_bursts(self.messages)))
            self._cache["sessions"] = hit
        return hit[1]

    def exchanges(self, role: str, context_turns: int = DEFAULT_CONTEXT_TURNS, replies_only: bool = True) -> List[Exchange]:
        """All (context -> reply) pairs in which `role` replies, in time order (the context may hold any member)."""
        return list(iter_exchanges(self.sessions(), self.name_of(role), context_turns=context_turns,
                                   replies_only=replies_only))

    def language(self) -> str:
        """prompts.LANG_ZH_HANT or LANG_OTHER, from the text messages of every side (worked out once)."""
        if self._language is None:
            self._language = detect_language([m.text for m in self.messages if m.kind == "text"])
        return self._language


def is_member_key(key: str) -> bool:
    return bool(_MEMBER_KEY_RE.fullmatch(key))


def load_person(vault, pid: str, member: Optional[str] = None) -> Person:
    """A saved chat; `member` (a name or a number) chooses whom to simulate in a group chat."""
    person = Person(pid=pid, meta=vault.load_meta(pid), messages=vault.load_messages(pid))
    return person.choose(member) if member is not None else person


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


def to_chat(exchange: Exchange, responder: str, system: str,
            label_of: Optional[Callable[[str], str]] = None) -> Dict[str, Any]:
    """One exchange as a chat record: system, the context as user/assistant messages, the reply as the last assistant.

    Consecutive turns of the same side are joined into one message, and context that starts with the
    responder is dropped, so the messages alternate user/assistant and start with the user (most
    fine-tuning tools and chat templates expect that). `label_of` (group chats): sender -> the text put
    before each of their lines in a user message ("小華："), so the model sees who wrote what.
    """
    msgs: List[Dict[str, str]] = [{"role": "system", "content": system}]
    for turn in exchange.context:
        role = "assistant" if turn.sender == responder else "user"
        text = turn_text(turn)
        if not text:
            continue
        if label_of is not None and role == "user":
            prefix = label_of(turn.sender)
            text = "\n".join(prefix + line for line in text.split("\n"))
        if msgs[-1]["role"] == role:
            msgs[-1]["content"] += "\n" + text
        else:
            msgs.append({"role": role, "content": text})
    while len(msgs) > 1 and msgs[1]["role"] == "assistant":
        del msgs[1]
    msgs.append({"role": "assistant", "content": turn_text(exchange.reply)})
    return {"messages": msgs}


def line_labeller(person: Person, language: Optional[str] = None) -> Optional[Callable[[str], str]]:
    """Group chats: sender -> "<name>：" put before their lines in user messages. None in a chat of two."""
    if not person.is_group:
        return None
    language = language or person.language()
    lab, sep = person.speaker_labels(labels(language)), colon(language)
    return lambda sender: lab[person.key_of(sender)] + sep


def iter_chats(exchanges: Iterable[Exchange], responder: str, role: str, language: str,
               person: Optional[Person] = None, time_in_prompt: bool = False) -> Iterator[Dict[str, Any]]:
    """Chat records for fine-tuning. Pass `person` for a group chat (its prompt and the names before the lines) and
    for its note; `time_in_prompt` adds each reply's date and time. Both as the runtime adds them (D40)."""
    speaker = person.speaker(role) if person is not None else None
    system = system_prompt(role, language, speaker)
    note = person.note if person is not None else ""
    label_of = line_labeller(person, language) if person is not None else None
    for ex in exchanges:
        extra = context_lines(language, ex.reply.start if time_in_prompt else None, note)
        yield to_chat(ex, responder, system + "\n" + extra if extra else system, label_of)


def person_split(
    person: Person,
    role: str,
    context_turns: int = DEFAULT_CONTEXT_TURNS,
    test_fraction: float = DEFAULT_TEST_FRACTION,
) -> Tuple[List[Exchange], List[Exchange], Optional[str]]:
    """(train, test, cutoff) for one role of a saved person (in a group, role "them" needs a chosen member)."""
    exchanges = person.exchanges(role, context_turns)
    train, test = time_split(exchanges, test_fraction)
    return train, test, (test[0].reply.start if test else None)
