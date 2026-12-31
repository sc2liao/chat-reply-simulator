"""Prompt texts shared by the datasets (P2) and the runtime (P3/P4).

A fine-tuned model must see at chat time the same system prompt it was trained with, so both the
fine-tune export and the chat runtime take their system prompt from here.

Roles: "them" = the program writes as the saved person (core mode, D1); "me" = it suggests the
owner's own reply. Speaker labels inside example transcripts: SPEAKER_LABELS.
"""
from __future__ import annotations

from typing import Dict, Sequence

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


def system_prompt(role: str, language: str) -> str:
    """The base system prompt (datasets use exactly this; the runtime may append examples)."""
    check_role(role)
    return _SYSTEM.get(language, _SYSTEM[LANG_OTHER])[role]


def labels(language: str) -> Dict[str, str]:
    return SPEAKER_LABELS.get(language, SPEAKER_LABELS[LANG_OTHER])


def examples_intro(role: str, language: str) -> str:
    """First line of the examples block. In role "me" the owner is the one being imitated."""
    lab = labels(language)
    target = lab["them"] if check_role(role) == "them" else lab["me"]
    return _EXAMPLES_INTRO.get(language, _EXAMPLES_INTRO[LANG_OTHER]).format(them=target)
