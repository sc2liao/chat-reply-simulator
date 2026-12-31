"""Chat statistics. Numbers only: nothing here returns or prints message text.

Senders are reported by role: "me" (the vault owner) and "them" (the saved person).
"""
from __future__ import annotations

import re
import statistics
from collections import Counter
from typing import Any, Dict, List, Sequence

from .clean import iter_exchanges, merge_bursts, sessionize
from .models import KIND_EMPTY, KIND_TEXT, Message, ts_minutes

EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B50\u2B55\u231A\u231B\u23E9-\u23FA\uFE0F]")


def _length_stats(values: List[int]) -> Dict[str, float]:
    if not values:
        return {"mean": 0.0, "median": 0.0, "p90": 0.0}
    vs = sorted(values)
    return {
        "mean": round(sum(vs) / len(vs), 1),
        "median": float(statistics.median(vs)),
        "p90": float(vs[int(0.9 * (len(vs) - 1))]),
    }


def compute_stats(messages: Sequence[Message], me: str, other: str) -> Dict[str, Any]:
    msgs = sorted(messages, key=lambda m: m.ts)
    roles = {me: "me", other: "them"}
    by_sender = Counter(roles.get(m.sender, "other") for m in msgs)
    kinds = Counter(m.kind for m in msgs)

    lengths: Dict[str, List[int]] = {"me": [], "them": []}
    emoji: Dict[str, int] = {"me": 0, "them": 0}
    for m in msgs:
        role = roles.get(m.sender)
        if role and m.kind == KIND_TEXT:
            lengths[role].append(len(m.text))
            if EMOJI_RE.search(m.text):
                emoji[role] += 1

    turns = merge_bursts(msgs)
    sessions = sessionize(turns)
    used = sum(1 for m in msgs if m.kind != KIND_EMPTY)

    delays: Dict[str, List[int]] = {"me": [], "them": []}
    for session in sessions:
        for prev, cur in zip(session, session[1:]):
            if prev.sender != cur.sender and cur.sender in roles:
                delays[roles[cur.sender]].append(ts_minutes(cur.start) - ts_minutes(prev.end))

    def median(vals: List[int]) -> float:
        return float(statistics.median(vals)) if vals else 0.0

    per_month = Counter(m.ts[:7] for m in msgs)
    return {
        "messages": len(msgs),
        "by_sender": {"me": by_sender["me"], "them": by_sender["them"]},
        "kinds": dict(sorted(kinds.items())),
        "first": msgs[0].ts if msgs else None,
        "last": msgs[-1].ts if msgs else None,
        "active_days": len({m.ts[:10] for m in msgs}),
        "per_month": dict(sorted(per_month.items())),
        "text_chars": {"me": _length_stats(lengths["me"]), "them": _length_stats(lengths["them"])},
        "emoji_messages": emoji,
        "turns": len(turns),
        "avg_messages_per_turn": round(used / len(turns), 2) if turns else 0.0,
        "sessions": len(sessions),
        "exchanges": {
            "me": sum(1 for _ in iter_exchanges(sessions, me)),
            "them": sum(1 for _ in iter_exchanges(sessions, other)),
        },
        "median_reply_delay_min": {"me": median(delays["me"]), "them": median(delays["them"])},
        "same_minute_repeats": sum(1 for m in msgs if m.seq > 0),
    }


def format_stats(s: Dict[str, Any]) -> str:
    def pair(d: Dict[str, Any], fmt: str = "{}") -> str:
        return f"me {fmt.format(d['me'])} | them {fmt.format(d['them'])}"

    kinds = ", ".join(f"{k} {v}" for k, v in s["kinds"].items()) or "-"
    first = (s["first"] or "-")[:10]
    last = (s["last"] or "-")[:10]
    tc = s["text_chars"]
    lines = [
        f"messages: {s['messages']}  ({kinds})",
        f"by sender: {pair(s['by_sender'])}",
        f"range: {first} .. {last}  ({s['active_days']} active days)",
        "per month: " + ", ".join(f"{k} {v}" for k, v in s["per_month"].items()),
        "text length (characters): "
        + " | ".join(f"{who} mean {tc[who]['mean']} median {tc[who]['median']:g} p90 {tc[who]['p90']:g}" for who in ("me", "them")),
        f"messages containing emoji: {pair(s['emoji_messages'])}",
        f"turns: {s['turns']}  (average {s['avg_messages_per_turn']} messages per turn)",
        f"sessions: {s['sessions']}",
        f"exchanges (a reply with context): {pair(s['exchanges'])}",
        f"median reply delay (minutes): {pair(s['median_reply_delay_min'], '{:g}')}",
        f"same-minute repeats: {s['same_minute_repeats']}",
    ]
    return "\n".join(lines)
