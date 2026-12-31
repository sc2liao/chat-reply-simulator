"""Style metrics for replies (P2). Numbers only: nothing here returns message text.

A reply is a list of bubbles (decision D10). The metrics describe *how* someone writes, not what:
length, bubbles per reply, emoji, punctuation at the end, commas, laughing, and the share of
Traditional vs Simplified Chinese characters. `eval-style` compares candidate replies (from a
model) with the person's real held-out replies, next to a baseline of random real replies.
"""
from __future__ import annotations

import math
import re
import statistics
from typing import Dict, List, Sequence

from .models import PLACEHOLDER_TAGS, REDACTION_TOKENS

EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B50\u2B55\u231A\u231B\u23E9-\u23FA\uFE0F]")
LAUGH_RE = re.compile(r"哈哈|呵呵|嘻嘻|笑死|XD|xd|lol|LOL")

# Characters written differently in Traditional and Simplified Chinese, as pairs at the same position.
# Only pairs whose Simplified form is not normally used in Taiwanese Traditional text (so 台, 里, 后,
# 只, 干, 面, 猫, 脚, 强 and similar are left out). Used to measure the script and to repair a reply
# that drifted into Simplified (simplified_to_traditional).
_TRAD = (
    "這個們來說會對時沒為還嗎點開過學東樣電話見覺問題從讓錢買賣車門頭實現發種經長關機間無與當應該樂愛歡謝請處認識"
    "氣業寫讀聽誰號錯難歲飯館線網視腦鐘書筆紙員醫藥體動運場熱涼風雞魚鳥馬燈紅綠藍黃顏帶給結夢夠備舊歷島邊達選遠進"
    "錄鍵鐵銀張隨陽雖雙靜預領頁順顧飛餓驗鬧麗龍壓廣廳戰戲擇擔換搖數斷條橋檢殺決況淨減測濕灣烏煩爭爾獨獎環產畫異"
    "療盡盤眾確禮稱穩窮節簡紀約級細終組絕統練總續罵義習聯聲職興舉華萬葉術裝規親觀計訂討記設許評試詳誤調談論講證"
    "議護讚負財貨貴費資趕輕輸辦農適遲遺郵鄉釋鋼鍋閉閱隊階雜離靈響頂項顯飲養驚麥齊囉麼誒嘍價"
)
_SIMP = (
    "这个们来说会对时没为还吗点开过学东样电话见觉问题从让钱买卖车门头实现发种经长关机间无与当应该乐爱欢谢请处认识"
    "气业写读听谁号错难岁饭馆线网视脑钟书笔纸员医药体动运场热凉风鸡鱼鸟马灯红绿蓝黄颜带给结梦够备旧历岛边达选远进"
    "录键铁银张随阳虽双静预领页顺顾飞饿验闹丽龙压广厅战戏择担换摇数断条桥检杀决况净减测湿湾乌烦争尔独奖环产画异"
    "疗尽盘众确礼称稳穷节简纪约级细终组绝统练总续骂义习联声职兴举华万叶术装规亲观计订讨记设许评试详误调谈论讲证"
    "议护赞负财货贵费资赶轻输办农适迟遗邮乡释钢锅闭阅队阶杂离灵响顶项显饮养惊麦齐啰么诶喽价"
)
TRADITIONAL_CHARS = frozenset(_TRAD)
SIMPLIFIED_CHARS = frozenset(_SIMP)
_S2T = str.maketrans(_SIMP, _TRAD)


def script_counts(text: str) -> Dict[str, int]:
    """How many characters of `text` are Traditional-only and Simplified-only (from the pair list)."""
    trad = sum(1 for ch in text if ch in TRADITIONAL_CHARS)
    simp = sum(1 for ch in text if ch in SIMPLIFIED_CHARS)
    return {"traditional": trad, "simplified": simp}


def traditional_share(texts: Sequence[str]) -> float:
    """Share of Traditional among the script-specific characters (1.0 when there are none)."""
    trad = simp = 0
    for t in texts:
        c = script_counts(t)
        trad += c["traditional"]
        simp += c["simplified"]
    return trad / (trad + simp) if trad + simp else 1.0


def simplified_to_traditional(text: str) -> str:
    """Replace the Simplified characters of the pair list with their Traditional form (nothing else changes)."""
    return text.translate(_S2T)


def _typed(bubble: str) -> str:
    """A bubble without redaction tokens; placeholder bubbles such as [sticker] count as no typed text."""
    if bubble in PLACEHOLDER_TAGS.values():
        return ""
    for token in REDACTION_TOKENS:
        bubble = bubble.replace(token, "")
    return bubble.strip()


_ENDINGS = {          # checked in this order: "..." must be an ellipsis before "." is a period
    "question": ("?", "？"),
    "exclaim": ("!", "！"),
    "ellipsis": ("…", "..."),
    "tilde": ("~", "～"),
    "period": ("。", "."),
}

# (name, kind): "size" metrics are compared relatively, "share" metrics (0..1) absolutely.
DISTANCE_METRICS = (
    ("chars_median", "size"),
    ("chars_p90", "size"),
    ("bubbles_mean", "size"),
    ("multi_bubble_share", "share"),
    ("emoji_share", "share"),
    ("sticker_share", "share"),
    ("ends_question_share", "share"),
    ("ends_exclaim_share", "share"),
    ("ends_period_share", "share"),
    ("ends_tilde_share", "share"),
    ("ends_ellipsis_share", "share"),
    ("ends_plain_share", "share"),
    ("comma_share", "share"),
    ("laugh_share", "share"),
    ("traditional_share", "share"),
)


def style_metrics(replies: Sequence[Sequence[str]]) -> Dict[str, float]:
    """Metrics over replies; each reply is a list of bubbles."""
    n = len(replies)

    def share(flags: List[bool]) -> float:
        return round(sum(flags) / n, 3) if n else 0.0

    lengths: List[int] = []
    endings: Dict[str, List[bool]] = {k: [] for k in list(_ENDINGS) + ["plain"]}
    emoji, sticker, comma, laugh, multi = [], [], [], [], []
    typed_all: List[str] = []
    for bubbles in replies:
        typed = [t for t in (_typed(b) for b in bubbles) if t]
        joined = "".join(typed)
        typed_all.extend(typed)
        lengths.append(len(joined))
        multi.append(len(bubbles) > 1)
        emoji.append(bool(EMOJI_RE.search(joined)))
        sticker.append(PLACEHOLDER_TAGS["sticker"] in bubbles)
        comma.append("，" in joined or "," in joined)
        laugh.append(bool(LAUGH_RE.search(joined)))
        last = typed[-1] if typed else ""
        hit = None
        for name, marks in _ENDINGS.items():
            if last.endswith(marks):
                hit = name
                break
        for name in endings:
            endings[name].append(hit == name if name != "plain" else (bool(last) and hit is None))

    srt = sorted(lengths)
    out: Dict[str, float] = {
        "replies": n,
        "chars_mean": round(sum(srt) / n, 1) if n else 0.0,
        "chars_median": float(statistics.median(srt)) if n else 0.0,
        "chars_p90": float(srt[max(0, math.ceil(0.9 * n) - 1)]) if n else 0.0,   # nearest rank
        "bubbles_mean": round(sum(len(b) for b in replies) / n, 2) if n else 0.0,
        "multi_bubble_share": share(multi),
        "emoji_share": share(emoji),
        "sticker_share": share(sticker),
    }
    for name, flags in endings.items():
        out[f"ends_{name}_share"] = share(flags)
    out["comma_share"] = share(comma)
    out["laugh_share"] = share(laugh)
    out["traditional_share"] = round(traditional_share(typed_all), 3)
    return out


def style_distance(candidate: Dict[str, float], real: Dict[str, float]) -> float:
    """Mean difference over DISTANCE_METRICS (0 = same style). Sizes: relative difference; shares: absolute."""
    diffs = []
    for name, kind in DISTANCE_METRICS:
        c, r = float(candidate.get(name, 0.0)), float(real.get(name, 0.0))
        diffs.append(abs(c - r) / max(r, 1.0) if kind == "size" else abs(c - r))
    return round(sum(diffs) / len(diffs), 3)
