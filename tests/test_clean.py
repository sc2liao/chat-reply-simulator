import unittest

import _path  # noqa: F401
from chatsim.clean import (
    REDACTION_VERSION,
    assign_seq,
    iter_exchanges,
    merge_bursts,
    redact,
    redact_messages,
    redaction_profile,
    sessionize,
)
from chatsim.importers.line_pc import LinePcImporter
from chatsim.models import Message
from samples import ME, OTHER, SAMPLE_LINE_PC


def m(hhmm, sender, text="x", kind="text", day="2026-01-05"):
    return Message(ts=f"{day}T{hhmm}", sender=sender, text=text, kind=kind)


class RedactTests(unittest.TestCase):
    def test_link_stops_at_cjk_punctuation_and_phone_is_masked(self):
        out, c = redact("看這個https://example.com/a?b=1，然後打 0912-345-678")
        self.assertEqual(out, "看這個<URL>，然後打 <NUMBER>")
        self.assertEqual((c["url"], c["number"]), (1, 1))

    def test_link_keeps_trailing_sentence_punctuation(self):
        out, _ = redact("see https://example.com/page.")
        self.assertEqual(out, "see <URL>.")

    def test_bare_domains_with_a_path(self):
        out, _ = redact("go to youtu.be/abc123 now")
        self.assertEqual(out, "go to <URL> now")

    def test_email(self):
        out, c = redact("寫信到 a.b@example.org 謝謝")
        self.assertEqual(out, "寫信到 <EMAIL> 謝謝")
        self.assertEqual(c["email"], 1)

    def test_taiwan_id(self):
        out, c = redact("證號 A123456789 別外傳")
        self.assertEqual(out, "證號 <ID> 別外傳")
        self.assertEqual(c["id"], 1)

    def test_dates_are_kept(self):
        for text in ("2026.12.30 見", "2026/12/30 見", "2026-12-30 見"):
            self.assertEqual(redact(text)[0], text)

    def test_date_followed_by_a_time_is_kept(self):
        self.assertEqual(redact("2026.12.30 10:30 見")[0], "2026.12.30 10:30 見")

    def test_short_numbers_are_kept_without_sensitive_words(self):
        self.assertEqual(redact("我有 1234567 個")[0], "我有 1234567 個")
        self.assertEqual(redact("shopping 2026")[0], "shopping 2026")

    def test_sensitive_words_mask_shorter_numbers(self):
        self.assertEqual(redact("轉帳到 1234567 這個帳號")[0], "轉帳到 <NUMBER> 這個帳號")
        self.assertEqual(redact("my PIN is 4821")[0], "my PIN is <NUMBER>")

    def test_long_runs_with_separators(self):
        self.assertEqual(redact("卡 1234 5678 9012")[0], "卡 <NUMBER>")
        self.assertEqual(redact("+886 912 345 678")[0], "+<NUMBER>")

    def test_plain_text_is_untouched(self):
        for text in ("早安", "ok", "今天 12:30 吃飯", "e.g. this"):
            self.assertEqual(redact(text)[0], text)

    def test_redact_messages_only_touches_text_messages(self):
        msgs = [
            Message("2026-01-05T09:00", "A", "https://example.com"),
            Message("2026-01-05T09:01", "A", "Photos", kind="photo"),
        ]
        out, totals = redact_messages(msgs)
        self.assertEqual(out[0].text, "<URL>")
        self.assertEqual(out[1].text, "Photos")
        self.assertEqual((totals["url"], totals["messages_changed"]), (1, 1))

    def test_mode_off_changes_nothing(self):
        msgs = [Message("2026-01-05T09:00", "A", "https://example.com")]
        out, totals = redact_messages(msgs, "off")
        self.assertEqual(out, msgs)
        self.assertEqual(totals["messages_changed"], 0)

    def test_unknown_mode_is_an_error(self):
        with self.assertRaises(ValueError):
            redact_messages([], "strong")
        with self.assertRaises(ValueError):
            redaction_profile("strong")

    def test_profile_names(self):
        self.assertEqual(redaction_profile("standard"), f"standard-v{REDACTION_VERSION}")
        self.assertEqual(redaction_profile("off"), "off")


class SeqTests(unittest.TestCase):
    def test_repeats_in_the_same_minute_are_numbered(self):
        msgs = [m("09:00", "A", "ok"), m("09:00", "A", "ok"), m("09:00", "A", "no"), m("09:01", "A", "ok")]
        self.assertEqual([x.seq for x in assign_seq(msgs)], [0, 1, 0, 0])

    def test_different_links_become_distinct_after_redaction(self):
        msgs = [m("09:00", "A", "https://a.example.com"), m("09:00", "A", "https://b.example.com")]
        out, _ = redact_messages(msgs)
        self.assertEqual([x.seq for x in assign_seq(out)], [0, 1])
        self.assertEqual(len({x.key() for x in assign_seq(out)}), 2)


class TurnTests(unittest.TestCase):
    def test_bursts_merge_within_two_minutes_and_skip_empty(self):
        msgs = [m("10:00", "A"), m("10:01", "A"), m("10:04", "A"), m("10:05", "B"), m("10:06", "A"), m("10:07", "A", "", "empty")]
        turns = merge_bursts(msgs)
        self.assertEqual([(t.sender, len(t.parts)) for t in turns], [("A", 2), ("A", 1), ("B", 1), ("A", 1)])

    def test_turn_text_and_tags(self):
        turns = merge_bursts([m("10:00", "A", "hi"), m("10:00", "A", "Stickers", "sticker")])
        self.assertEqual(turns[0].bubbles, ["hi", "[sticker]"])
        self.assertTrue(turns[0].is_spoken)
        sticker_only = merge_bursts([m("10:00", "A", "Stickers", "sticker")])[0]
        self.assertFalse(sticker_only.is_spoken)

    def test_session_gap_is_six_hours(self):
        same = sessionize(merge_bursts([m("10:00", "A"), m("16:00", "B")]))
        split = sessionize(merge_bursts([m("10:00", "A"), m("16:01", "B")]))
        self.assertEqual(len(same), 1)
        self.assertEqual(len(split), 2)

    def test_session_gap_across_midnight(self):
        turns = merge_bursts([m("23:00", "A"), m("01:00", "B", day="2026-01-06")])
        self.assertEqual(len(sessionize(turns)), 1)


class ExchangeTests(unittest.TestCase):
    def test_reply_pairs_skip_self_follow_ups(self):
        msgs = [m("10:00", "A", "hi"), m("10:01", "B", "yo"), m("10:10", "B", "also"), m("10:20", "A", "ok")]
        sessions = sessionize(merge_bursts(msgs))
        b = list(iter_exchanges(sessions, "B"))
        self.assertEqual([e.reply.text for e in b], ["yo"])
        self.assertEqual([t.text for t in b[0].context], ["hi"])
        b_all = list(iter_exchanges(sessions, "B", replies_only=False))
        self.assertEqual([e.reply.text for e in b_all], ["yo", "also"])
        self.assertEqual([e.reply.text for e in iter_exchanges(sessions, "A")], ["ok"])

    def test_context_is_limited(self):
        msgs = [m(f"10:{i * 5:02d}", "A" if i % 2 == 0 else "B", f"t{i}") for i in range(8)]
        ex = list(iter_exchanges(sessionize(merge_bursts(msgs)), "B", context_turns=3))
        self.assertTrue(all(len(e.context) <= 3 for e in ex))
        self.assertEqual(len(ex[-1].context), 3)

    def test_sticker_only_turn_is_not_a_reply_target(self):
        msgs = [m("10:00", "A", "hi"), m("10:01", "B", "Stickers", "sticker")]
        self.assertEqual(list(iter_exchanges(sessionize(merge_bursts(msgs)), "B")), [])

    def test_sample_chat(self):
        msgs = assign_seq(redact_messages(LinePcImporter().parse(SAMPLE_LINE_PC).messages)[0])
        turns = merge_bursts(msgs)
        sessions = sessionize(turns)
        self.assertEqual((len(turns), len(sessions)), (9, 2))
        self.assertEqual(len(list(iter_exchanges(sessions, OTHER))), 2)
        self.assertEqual(len(list(iter_exchanges(sessions, ME))), 2)


if __name__ == "__main__":
    unittest.main()
