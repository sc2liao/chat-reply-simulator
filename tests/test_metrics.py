import unittest

import _path  # noqa: F401
from chatsim import metrics
from chatsim.metrics import (
    script_counts,
    simplified_to_traditional,
    style_distance,
    style_metrics,
    traditional_share,
)


class ScriptTests(unittest.TestCase):
    def test_pair_list_is_consistent(self):
        self.assertEqual(len(metrics._TRAD), len(metrics._SIMP))
        self.assertEqual(len(set(metrics._TRAD)), len(metrics._TRAD), "duplicate Traditional character")
        self.assertEqual(len(set(metrics._SIMP)), len(metrics._SIMP), "duplicate Simplified character")
        self.assertFalse(metrics.TRADITIONAL_CHARS & metrics.SIMPLIFIED_CHARS)
        for ch in "台里后只干面猫脚强":          # also used in Taiwanese Traditional text: must not count as Simplified
            self.assertNotIn(ch, metrics.SIMPLIFIED_CHARS)

    def test_counts_and_share(self):
        self.assertEqual(script_counts("這個好"), {"traditional": 2, "simplified": 0})
        self.assertEqual(script_counts("这个好"), {"traditional": 0, "simplified": 2})
        self.assertEqual(traditional_share(["這個", "这"]), 2 / 3)
        self.assertEqual(traditional_share(["ok", "好"]), 1.0)           # nothing script-specific

    def test_simplified_to_traditional(self):
        self.assertEqual(simplified_to_traditional("这个时候没问题吗"), "這個時候沒問題嗎")
        self.assertEqual(simplified_to_traditional("台北 ok 好"), "台北 ok 好")


class StyleTests(unittest.TestCase):
    def test_basic_metrics(self):
        replies = [["好啊～"], ["哈哈哈", "[sticker]"], ["真的嗎？"], ["好..."], ["<URL>", "看這個。"], ["😂"]]
        m = style_metrics(replies)
        self.assertEqual(m["replies"], 6)
        self.assertEqual(m["bubbles_mean"], round(8 / 6, 2))
        self.assertEqual(m["multi_bubble_share"], round(2 / 6, 3))
        self.assertEqual(m["sticker_share"], round(1 / 6, 3))
        self.assertEqual(m["emoji_share"], round(1 / 6, 3))
        self.assertEqual(m["laugh_share"], round(1 / 6, 3))
        self.assertEqual(m["ends_tilde_share"], round(1 / 6, 3))
        self.assertEqual(m["ends_question_share"], round(1 / 6, 3))
        self.assertEqual(m["ends_ellipsis_share"], round(1 / 6, 3))    # "..." is not a full stop
        self.assertEqual(m["ends_period_share"], round(1 / 6, 3))
        self.assertEqual(m["chars_median"], 3.5)                          # "<URL>" and "[sticker]" are not typed
        self.assertEqual(m["traditional_share"], 1.0)

    def test_empty_input(self):
        m = style_metrics([])
        self.assertEqual((m["replies"], m["chars_mean"], m["emoji_share"]), (0, 0.0, 0.0))

    def test_distance(self):
        a = style_metrics([["好啊～"], ["哈哈哈"]])
        self.assertEqual(style_distance(a, a), 0.0)
        b = style_metrics([["這樣的話我們明天早上再一起討論看看好嗎？"], ["沒問題，我會準備好資料。"]])
        self.assertGreater(style_distance(b, a), 0.1)


if __name__ == "__main__":
    unittest.main()
