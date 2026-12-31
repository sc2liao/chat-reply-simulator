"""Chat statistics. Numbers only: nothing here returns or prints message text.

Senders are reported by role: "me" (the vault owner) and "them" (the saved person); in a group chat
"me" and "member1", "member2", ... in the saved member order (D11, D37: numbers, never names).
"""
from __future__ import annotations

import statistics
from collections import Counter
from typing import Any, Dict, List, Sequence, Union

from .clean import iter_exchanges, merge_bursts, sessionize
from .metrics import EMOJI_RE
from .models import KIND_EMPTY, KIND_TEXT, Message, ts_minutes


def _length_stats(values: List[int]) -> Dict[str, float]:
    if not values:
        return {"mean": 0.0, "median": 0.0, "p90": 0.0}
    vs = sorted(values)
    return {
        "mean": round(sum(vs) / len(vs), 1),
        "median": float(statistics.median(vs)),
        "p90": float(vs[int(0.9 * (len(vs) - 1))]),
    }


def compute_stats(messages: Sequence[Message], me: str, other: Union[str, Sequence[str]]) -> Dict[str, Any]:
    """`other`: the other person's name, or in a group chat the list of members (reported as member1, ...)."""
    msgs = sorted(messages, key=lambda m: m.ts)
    if isinstance(other, str):
        roles = {me: "me", other: "them"}
    else:
        roles = {me: "me", **{name: f"member{i}" for i, name in enumerate(other, 1) if name != me}}
    keys = list(dict.fromkeys(roles.values()))
    counted = Counter(roles.get(m.sender, "other") for m in msgs)
    by_sender = {k: counted[k] for k in keys}
    kinds = Counter(m.kind for m in msgs)

    lengths: Dict[str, List[int]] = {k: [] for k in keys}
    emoji: Dict[str, int] = {k: 0 for k in keys}
    for m in msgs:
        role = roles.get(m.sender)
        if role and m.kind == KIND_TEXT:
            lengths[role].append(len(m.text))
            if EMOJI_RE.search(m.text):
                emoji[role] += 1

    turns = merge_bursts(msgs)
    sessions = sessionize(turns)
    used = sum(1 for m in msgs if m.kind != KIND_EMPTY)

    delays: Dict[str, List[int]] = {k: [] for k in keys}
    for session in sessions:
        for prev, cur in zip(session, session[1:]):
            if prev.sender != cur.sender and cur.sender in roles:
                delays[roles[cur.sender]].append(ts_minutes(cur.start) - ts_minutes(prev.end))

    def median(vals: List[int]) -> float:
        return float(statistics.median(vals)) if vals else 0.0

    per_month = Counter(m.ts[:7] for m in msgs)
    per_hour = Counter(m.ts[11:13] for m in msgs)
    out: Dict[str, Any] = {
        "messages": len(msgs),
        "by_sender": by_sender,
        "kinds": dict(sorted(kinds.items())),
        "first": msgs[0].ts if msgs else None,
        "last": msgs[-1].ts if msgs else None,
        "active_days": len({m.ts[:10] for m in msgs}),
        "per_month": dict(sorted(per_month.items())),
        "per_hour": dict(sorted(per_hour.items())),
        "text_chars": {k: _length_stats(lengths[k]) for k in keys},
        "emoji_messages": emoji,
        "turns": len(turns),
        "avg_messages_per_turn": round(used / len(turns), 2) if turns else 0.0,
        "sessions": len(sessions),
        "exchanges": {k: sum(1 for _ in iter_exchanges(sessions, name)) for name, k in roles.items()},
        "median_reply_delay_min": {k: median(delays[k]) for k in keys},
        "same_minute_repeats": sum(1 for m in msgs if m.seq > 0),
    }
    if not isinstance(other, str):
        out["members"] = len(keys) - 1
    return out


def format_stats(s: Dict[str, Any]) -> str:
    def pair(d: Dict[str, Any], fmt: str = "{}") -> str:
        return " | ".join(f"{k} {fmt.format(v)}" for k, v in d.items())

    kinds = ", ".join(f"{k} {v}" for k, v in s["kinds"].items()) or "-"
    first = (s["first"] or "-")[:10]
    last = (s["last"] or "-")[:10]
    tc = s["text_chars"]
    lines = [
        f"messages: {s['messages']}  ({kinds})",
        f"by sender: {pair(s['by_sender'])}",
        f"range: {first} .. {last}  ({s['active_days']} active days)",
        "per month: " + ", ".join(f"{k} {v}" for k, v in s["per_month"].items()),
        "busiest hours: " + (", ".join(f"{h}:00-{h}:59 {n}" for h, n in
                                       sorted(s.get("per_hour", {}).items(), key=lambda kv: (-kv[1], kv[0]))[:3]) or "-"),
        "text length (characters): "
        + " | ".join(f"{who} mean {tc[who]['mean']} median {tc[who]['median']:g} p90 {tc[who]['p90']:g}" for who in tc),
        f"messages containing emoji: {pair(s['emoji_messages'])}",
        f"turns: {s['turns']}  (average {s['avg_messages_per_turn']} messages per turn)",
        f"sessions: {s['sessions']}",
        f"exchanges (a reply with context): {pair(s['exchanges'])}",
        f"median reply delay (minutes): {pair(s['median_reply_delay_min'], '{:g}')}",
        f"same-minute repeats: {s['same_minute_repeats']}",
    ]
    if "members" in s:
        lines.insert(1, f"group chat: {s['members']} members besides you (member1, member2, ... in the saved order; "
                        "chatsim members PERSON shows their names)")
    return "\n".join(lines)
