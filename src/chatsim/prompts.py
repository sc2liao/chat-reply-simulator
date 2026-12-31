"""Prompt texts shared by the datasets (P2) and the runtime (P3/P4).

A fine-tuned model must see at chat time the same system prompt it was trained with, so both the
fine-tune export and the chat runtime take their system prompt from here.

Roles: "them" = the program writes as the saved person (core mode, D1); "me" = it suggests the
owner's own reply. Speaker labels inside example transcripts: SPEAKER_LABELS.

Group chats (P8-4, D37) have their own system prompts: `speaker` names the one who writes (a member's name
for role "them", the owner's label for role "me"), and the lines of the others carry their names.

After the system prompt come context_lines (D40): the date and time of the reply and the owner's note about the chat.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Dict, List, Optional, Sequence

from .metrics import script_counts

ROLES = ("them", "me")
LANG_ZH_HANT = "zh-Hant"     # Traditional Chinese (Taiwan)
LANG_OTHER = "other"         # anything else: "reply in the language of the conversation"

SPEAKER_LABELS: Dict[str, Dict[str, str]] = {
    LANG_ZH_HANT: {"me": "我", "them": "對方"},
    LANG_OTHER: {"me": "Me", "them": "Them"},
}

_SYSTEM: Dict[str, Dict[str, str]] = {
    LANG_ZH_HANT: {
        "them": (
            "你在 LINE 上扮演「對方」，和「我」聊天。照對方平常的樣子回覆：同樣的語氣、用詞、長短和標點習慣。"
            "只寫對方會傳出的訊息，不要解釋，也不要加名字或引號。訊息通常很短；可以分成 1 到 3 則，每則一行。"
            "用繁體中文（台灣用語）。"
        ),
        "me": (
            "你在 LINE 上扮演「我」，回覆「對方」。照我平常的樣子回覆：同樣的語氣、用詞、長短和標點習慣。"
            "只寫我會傳出的訊息，不要解釋，也不要加名字或引號。訊息通常很短；可以分成 1 到 3 則，每則一行。"
            "用繁體中文（台灣用語）。"
        ),
    },
    LANG_OTHER: {
        "them": (
            'You are chatting on LINE as "Them", talking with "Me". Reply exactly the way Them usually writes: '
            "the same tone, words, length and punctuation habits. Write only the messages Them would send: "
            "no explanations, no names, no quotes. Messages are usually short; send 1 to 3 messages, one per line. "
            "Reply in the language and script of the conversation."
        ),
        "me": (
            'You are chatting on LINE as "Me", replying to "Them". Reply exactly the way Me usually writes: '
            "the same tone, words, length and punctuation habits. Write only the messages Me would send: "
            "no explanations, no names, no quotes. Messages are usually short; send 1 to 3 messages, one per line. "
            "Reply in the language and script of the conversation."
        ),
    },
}

# Group chats (D37): {name} is the member being simulated (or the owner's label in role "me").
_GROUP_SYSTEM: Dict[str, Dict[str, str]] = {
    LANG_ZH_HANT: {
        "them": (
            "你在 LINE 群組裡扮演「{name}」，和「我」及其他成員聊天。對話裡別人寫的每一行前面都標了說話的人，例如「我：」。"
            "照{name}平常的樣子回覆：同樣的語氣、用詞、長短和標點習慣。"
            "只寫{name}會傳出的訊息，不要解釋，也不要加名字、標籤或引號。訊息通常很短；可以分成 1 到 3 則，每則一行。"
            "用繁體中文（台灣用語）。"
        ),
        "me": (
            "你在 LINE 群組裡扮演「我」，和其他成員聊天。對話裡別人寫的每一行前面都標了說話的人的名字。"
            "照我平常的樣子回覆：同樣的語氣、用詞、長短和標點習慣。"
            "只寫我會傳出的訊息，不要解釋，也不要加名字、標籤或引號。訊息通常很短；可以分成 1 到 3 則，每則一行。"
            "用繁體中文（台灣用語）。"
        ),
    },
    LANG_OTHER: {
        "them": (
            'You are chatting in a LINE group as "{name}", with "Me" and the other members. In the conversation, '
            'each line written by someone else starts with the writer\'s name, for example "Me:". '
            "Reply exactly the way {name} usually writes: the same tone, words, length and punctuation habits. "
            "Write only the messages {name} would send: no explanations, no names, no labels, no quotes. "
            "Messages are usually short; send 1 to 3 messages, one per line. "
            "Reply in the language and script of the conversation."
        ),
        "me": (
            'You are chatting in a LINE group as "Me", with the other members. In the conversation, '
            "each line written by someone else starts with the writer's name. "
            "Reply exactly the way Me usually writes: the same tone, words, length and punctuation habits. "
            "Write only the messages Me would send: no explanations, no names, no labels, no quotes. "
            "Messages are usually short; send 1 to 3 messages, one per line. "
            "Reply in the language and script of the conversation."
        ),
    },
}

# A sender a group's saved member list does not know (should not happen: imports keep every sender).
SOMEONE = {LANG_ZH_HANT: "其他人", LANG_OTHER: "Someone"}

# How group members are labelled in prompts and in the index; stored in a group's index (index.py), so a
# change of this scheme rebuilds group indexes and leaves the indexes of chats between two people alone.
GROUP_SPEAKERS = "names-v1"

# context_lines (D40): the date and time of the reply, and the owner's note about the chat.
_WEEKDAYS = {
    LANG_ZH_HANT: ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"),
    LANG_OTHER: ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}
_NOW = {LANG_ZH_HANT: "現在是 {date}（{weekday}）{time}。", LANG_OTHER: "It is now {weekday}, {date}, {time}."}
_NOTE = {LANG_ZH_HANT: "關於這段對話的背景：{note}", LANG_OTHER: "Background to this chat: {note}"}

# Ask the chat (P8-5, D42): the owner's questions about a saved chat, answered from parts of it.
_ASK_SYSTEM = {
    LANG_ZH_HANT: ("你幫使用者查聊天記錄。下面是{chat}裡的幾段對話，每段前面有日期和時間。只根據這些對話回答問題，"
                   "用繁體中文簡短回答，並說出答案出自哪一天的對話。這些對話裡找不到答案時，就說找不到，不要猜。"),
    LANG_OTHER: ("You help the user look things up in a chat history. Below are a few parts of {chat}, each with its date "
                 "and time. Answer the question only from these parts, briefly, in the language of the question, and say "
                 "on which date the answer appears. If the parts do not contain the answer, say so instead of guessing."),
}
_ASK_CHAT = {
    LANG_ZH_HANT: ("使用者（{me}）和{other}的聊天", "使用者（{me}）所在的群組「{group}」"),
    LANG_OTHER: ("the chat between the user ({me}) and {other}", 'the group chat "{group}" of the user ({me})'),
}
_ASK_PART = {LANG_ZH_HANT: "[{n}] {start} 到 {end}", LANG_OTHER: "[{n}] {start} to {end}"}
_ASK_WHEN = {LANG_ZH_HANT: "{date}（{weekday}）{time}", LANG_OTHER: "{weekday}, {date}, {time}"}
_ASK_QUESTION = {LANG_ZH_HANT: "問題：{q}", LANG_OTHER: "Question: {q}"}
_ASK_NOTHING = {LANG_ZH_HANT: "聊天記錄裡找不到和這個問題有關的對話。",
                LANG_OTHER: "Nothing in the chat seems to be about this question."}

_EXAMPLES_INTRO = {
    LANG_ZH_HANT: "以下是過去真實對話的例子（「{them}」的回覆是要模仿的對象）：",
    LANG_OTHER: 'Examples from past real conversations (imitate the replies of "{them}"):',
}


def check_role(role: str) -> str:
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    return role


def detect_language(texts: Sequence[str]) -> str:
    """LANG_ZH_HANT if the texts are mostly Chinese written in Traditional characters, else LANG_OTHER."""
    cjk = other = 0
    trad = simp = 0
    for t in texts:
        for ch in t:
            if "\u4e00" <= ch <= "\u9fff":
                cjk += 1
            elif ch.isalpha():
                other += 1
        c = script_counts(t)
        trad += c["traditional"]
        simp += c["simplified"]
    if cjk and cjk >= other and trad >= simp:
        return LANG_ZH_HANT
    return LANG_OTHER


def system_prompt(role: str, language: str, speaker: Optional[str] = None) -> str:
    """The base system prompt (datasets use exactly this; the runtime may append examples).

    `speaker`: None in a chat of two; in a group chat the label of the one who writes (dataset.Person.speaker).
    """
    check_role(role)
    if speaker is None:
        return _SYSTEM.get(language, _SYSTEM[LANG_OTHER])[role]
    return _GROUP_SYSTEM.get(language, _GROUP_SYSTEM[LANG_OTHER])[role].format(name=speaker)


def labels(language: str) -> Dict[str, str]:
    """Speaker labels of a chat of two, by role ("me", "them"). Group members add their names (Person.speaker_labels)."""
    return dict(SPEAKER_LABELS.get(language, SPEAKER_LABELS[LANG_OTHER]))


def someone(language: str) -> str:
    return SOMEONE.get(language, SOMEONE[LANG_OTHER])


def colon(language: str) -> str:
    """The separator between a speaker label and the text: full-width in Chinese."""
    return "：" if language == LANG_ZH_HANT else ": "


def context_lines(language: str, now: Optional[str] = None, note: str = "") -> str:
    """The lines put after the system prompt and before the examples (D40): the date and time (`now` as
    "YYYY-MM-DDTHH:MM", like a message's ts) and the owner's note about the chat; '' when there is neither.
    The datasets put the same lines into their records (each with its reply's time), so a fine-tuned model
    sees at chat time what it was trained with (D22)."""
    lines: List[str] = []
    if now:
        when = datetime.strptime(now[:16], "%Y-%m-%dT%H:%M")
        weekday = _WEEKDAYS.get(language, _WEEKDAYS[LANG_OTHER])[when.weekday()]
        lines.append(_NOW.get(language, _NOW[LANG_OTHER]).format(
            date=when.strftime("%Y-%m-%d"), weekday=weekday, time=when.strftime("%H:%M")))
    note = (note or "").strip()
    if note:
        lines.append(_NOTE.get(language, _NOTE[LANG_OTHER]).format(note=note))
    return "\n".join(lines)


def weekday_name(language: str, ts: str) -> str:
    """The weekday of a "YYYY-MM-DD..." time in the chat's language ("星期四", "Thursday")."""
    day = date(int(ts[0:4]), int(ts[5:7]), int(ts[8:10]))
    return _WEEKDAYS.get(language, _WEEKDAYS[LANG_OTHER])[day.weekday()]


def ask_system(language: str, me: str, other: Optional[str] = None, group: Optional[str] = None) -> str:
    """System prompt of "ask the chat": `other` in a chat of two, `group` (its name) in a group chat."""
    pair, grouped = _ASK_CHAT.get(language, _ASK_CHAT[LANG_OTHER])
    chat = grouped.format(me=me, group=group) if group is not None else pair.format(me=me, other=other)
    return _ASK_SYSTEM.get(language, _ASK_SYSTEM[LANG_OTHER]).format(chat=chat)


def ask_part_header(language: str, n: int, first: str, last: str) -> str:
    """'[1] 2026-03-05（星期四）20:10 到 20:43': part n of the chat, from `first` to `last` (message times)."""
    def when(ts: str) -> str:
        return _ASK_WHEN.get(language, _ASK_WHEN[LANG_OTHER]).format(
            date=ts[:10], weekday=weekday_name(language, ts), time=ts[11:16])
    end = last[11:16] if last[:10] == first[:10] else when(last)
    return _ASK_PART.get(language, _ASK_PART[LANG_OTHER]).format(n=n, start=when(first), end=end)


def ask_question(language: str, question: str) -> str:
    return _ASK_QUESTION.get(language, _ASK_QUESTION[LANG_OTHER]).format(q=question.strip())


def ask_nothing(language: str) -> str:
    """The answer when no part of the chat shares anything with the question (the model is not asked)."""
    return _ASK_NOTHING.get(language, _ASK_NOTHING[LANG_OTHER])


def examples_intro(role: str, language: str, speaker: Optional[str] = None) -> str:
    """First line of the examples block. In role "me" the owner is the one being imitated; `speaker` as in system_prompt."""
    lab = labels(language)
    target = speaker or (lab["them"] if check_role(role) == "them" else lab["me"])
    return _EXAMPLES_INTRO.get(language, _EXAMPLES_INTRO[LANG_OTHER]).format(them=target)
