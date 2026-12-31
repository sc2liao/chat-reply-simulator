import unittest

import _path  # noqa: F401  (adds ../src to sys.path)
from chatsim.importers import ImporterError, detect
from chatsim.importers.line_pc import LinePcImporter
from samples import MULTILINE_TEXT, ME, OTHER, SAMPLE_LINE_PC, SAMPLE_LINE_PC_EVENTS


class SniffTests(unittest.TestCase):
    def setUp(self):
        self.imp = LinePcImporter()

    def test_recognises_sample(self):
        self.assertGreaterEqual(self.imp.sniff(SAMPLE_LINE_PC), 0.5)

    def test_rejects_plain_text(self):
        self.assertEqual(self.imp.sniff("hello\nworld\n"), 0.0)

    def test_rejects_tab_separated_mobile_style(self):
        text = "2026.01.05 Monday\n09:00\t小明\t早安\n09:01\t小華\t早\n"
        self.assertEqual(self.imp.sniff(text), 0.0)

    def test_dates_without_their_weekday_are_not_day_lines(self):
        text = "2026.01.05\n09:00 小明 早\n2026.01.06 台北\n09:01 小華 早安\n"
        self.assertEqual(self.imp.sniff(text), 0.0)

    def test_detect(self):
        self.assertEqual(detect(SAMPLE_LINE_PC).name, "line_pc")
        with self.assertRaises(ImporterError):
            detect("nothing to see here")


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.result = LinePcImporter().parse(SAMPLE_LINE_PC)
        self.msgs = self.result.messages

    def test_participants_in_order_of_first_appearance(self):
        self.assertEqual(self.result.participants, [ME, OTHER])

    def test_counts(self):
        self.assertEqual(len(self.msgs), 11)
        self.assertEqual(self.result.system_events, 1)
        self.assertEqual(self.result.warnings, [])

    def test_timestamps(self):
        self.assertEqual(self.msgs[0].ts, "2026-01-05T09:00")
        self.assertEqual(self.msgs[-1].ts, "2026-01-06T20:40")

    def test_multiline_message_is_kept_whole(self):
        self.assertEqual(self.msgs[3].sender, ME)
        self.assertEqual(self.msgs[3].text, MULTILINE_TEXT)

    def test_placeholder_kinds(self):
        kinds = [m.kind for m in self.msgs]
        self.assertEqual(kinds.count("sticker"), 1)
        self.assertEqual(kinds.count("photo"), 1)
        self.assertEqual(kinds.count("call"), 1)
        self.assertEqual(kinds.count("text"), 8)

    def test_raw_parse_does_not_redact(self):
        self.assertIn("https://example.com/a?b=1", self.msgs[5].text)
        self.assertIn("0912-345-678", self.msgs[5].text)

    def test_unsent_line_is_not_a_participant_or_message(self):
        self.assertNotIn("Message", self.result.participants)
        self.assertFalse(any("unsent" in m.text for m in self.msgs))

    def test_crlf_and_lf_give_the_same_result(self):
        lf = LinePcImporter().parse(SAMPLE_LINE_PC.replace("\r\n", "\n"))
        self.assertEqual(lf.messages, self.msgs)

    def test_bom_is_ignored(self):
        bom = LinePcImporter().parse("\ufeff" + SAMPLE_LINE_PC)
        self.assertEqual(bom.messages, self.msgs)

    def test_explicit_names(self):
        res = LinePcImporter().parse(SAMPLE_LINE_PC, names=[ME, OTHER])
        self.assertEqual(res.messages, self.msgs)


class EdgeCaseTests(unittest.TestCase):
    def test_name_with_space_warns_and_can_be_fixed(self):
        lines = ["2026.01.05 Monday"]
        for i, word in enumerate(("hi", "ok", "sure", "yes", "no", "fine")):
            lines.append(f"09:0{i} Mary Ann hello {i}")
            lines.append(f"09:0{i} Bob {word} {i}")
        text = "\n".join(lines) + "\n"
        auto = LinePcImporter().parse(text)
        self.assertEqual(auto.participants, ["Mary", "Bob"])
        self.assertTrue(any("'Mary'" in w for w in auto.warnings))
        self.assertEqual(auto.uncertain_names, ["Mary"])
        fixed = LinePcImporter().parse(text, names=["Mary Ann", "Bob"])
        self.assertEqual(fixed.participants, ["Mary Ann", "Bob"])
        self.assertEqual(fixed.messages[0].text, "hello 0")
        self.assertEqual(fixed.uncertain_names, [])

    def test_same_first_word_every_time_is_also_flagged(self):
        # Accepted false alarm: someone who starts every message with the same word looks like
        # a cut name. Passing the names (--names) removes the doubt.
        lines = ["2026.01.05 Monday"]
        for i in range(6):
            lines += [f"09:0{i} {ME} 好 {i}", f"09:0{i} {OTHER} 早{i}"]
        text = "\n".join(lines) + "\n"
        self.assertEqual(LinePcImporter().parse(text).uncertain_names, [ME])
        self.assertEqual(LinePcImporter().parse(text, names=[ME, OTHER]).uncertain_names, [])

    def test_time_like_line_inside_a_message_is_kept_with_a_warning(self):
        text = "2026.01.05 Monday\n09:00 小明 約幾點\n10:30 在車站\n09:01 小華 好\n"
        res = LinePcImporter().parse(text, names=[ME, OTHER])
        self.assertEqual(res.messages[0].text, "約幾點\n10:30 在車站")
        self.assertEqual(len(res.messages), 2)
        self.assertEqual(len(res.warnings), 1)

    def test_lines_before_the_first_date_are_ignored(self):
        header = "".join(f"header line {i}\n" for i in range(7))
        res = LinePcImporter().parse(header + "2026.01.05 Monday\n09:00 小明 早\n09:01 小華 早安\n")
        self.assertEqual(len(res.messages), 2)
        self.assertTrue(any("ignored" in w for w in res.warnings))

    def test_empty_body_is_marked_empty(self):
        res = LinePcImporter().parse("2026.01.05 Monday\n09:00 小明 \n09:01 小華 hi\n")
        self.assertEqual(res.messages[0].kind, "empty")
        self.assertEqual(res.messages[0].text, "")

    def test_big_group_needs_explicit_names(self):
        lines = ["2026.01.05 Monday"] + [f"09:00 P{i} hi" for i in range(12) for _ in range(3)]
        with self.assertRaises(ImporterError):
            LinePcImporter().parse("\n".join(lines))

    def test_file_without_messages(self):
        with self.assertRaises(ImporterError):
            LinePcImporter().parse("2026.01.05 Monday\n")

    def test_invalid_date_and_time_lines_are_plain_text(self):
        text = "2026.01.05 Monday\n09:00 小明 看\n2026.13.45\n25:99 不是時間\n09:01 小華 好\n"
        res = LinePcImporter().parse(text, names=[ME, OTHER])
        self.assertEqual(res.messages[0].text, "看\n2026.13.45\n25:99 不是時間")


class DayLineTests(unittest.TestCase):
    """A day line is a date plus the English weekday of that date; other dates are message text."""

    def test_date_lines_inside_a_message_stay_text_and_keep_the_day(self):
        text = (
            "2026.01.05 Monday\n"
            "09:00 小明 行程\n"
            "2026.12.30 台北\n"          # Chinese has no spaces: "date + one word"
            "2026.12.31\n"               # a bare date
            "09:05 小華 好\n"
            "2026.01.06 Tuesday\n"
            "10:00 小明 早\n"
        )
        res = LinePcImporter().parse(text, names=[ME, OTHER])
        self.assertEqual([m.text for m in res.messages], ["行程\n2026.12.30 台北\n2026.12.31", "好", "早"])
        self.assertEqual([m.ts for m in res.messages], ["2026-01-05T09:00", "2026-01-05T09:05", "2026-01-06T10:00"])
        self.assertEqual(len(res.warnings), 1)
        self.assertIn("2 line(s)", res.warnings[0])

    def test_a_wrong_weekday_is_message_text(self):
        text = "2026.01.05 Monday\n09:00 小明 看\n2026.01.07 Monday\n09:05 小華 好\n"   # the 7th is a Wednesday
        res = LinePcImporter().parse(text, names=[ME, OTHER])
        self.assertEqual(res.messages[0].text, "看\n2026.01.07 Monday")
        self.assertEqual(res.messages[1].ts, "2026-01-05T09:05")

    def test_short_weekday_names_in_any_case(self):
        text = "2026.01.05 mon\n09:00 小明 早\n2026.01.06 TUE\n09:01 小華 早安\n"
        res = LinePcImporter().parse(text, names=[ME, OTHER])
        self.assertEqual([m.ts for m in res.messages], ["2026-01-05T09:00", "2026-01-06T09:01"])
        self.assertEqual(res.warnings, [])


class EventLineTests(unittest.TestCase):
    """LINE notices under a name are skipped and counted; call durations and file names get their own kind."""

    def setUp(self):
        self.res = LinePcImporter().parse(SAMPLE_LINE_PC_EVENTS)

    def test_notices_are_counted_by_type_and_not_stored(self):
        self.assertEqual(self.res.events, {"announcement": 1, "gift": 1, "transfer": 1, "unsent": 2})
        self.assertEqual(self.res.system_events, 5)
        texts = " ".join(m.text for m in self.res.messages)
        for fragment in ("unsent", "Gifted", "announcement", "NT$"):
            self.assertNotIn(fragment, texts)
        self.assertEqual(self.res.participants, [ME, OTHER])
        self.assertEqual(self.res.uncertain_names, [])

    def test_call_durations_and_files(self):
        kinds = [(m.text, m.kind) for m in self.res.messages]
        self.assertEqual(
            kinds,
            [
                ("在嗎", "text"),
                ("03:25", "call"),
                ("1:02:03", "call"),
                ("報告 v2.pdf", "file"),
                ("10:30 見", "text"),          # a time with words is typed text
                ("我等下轉帳給你", "text"),      # typed, not a payment notice
                ("好", "text"),
            ],
        )

    def test_file_names_need_a_known_extension_and_no_slash(self):
        text = "2026.02.02 Monday\n10:00 小明 a/b.pdf\n10:01 小華 notes.PDF\n10:02 小明 v1.2\n"
        res = LinePcImporter().parse(text, names=[ME, OTHER])
        self.assertEqual([m.kind for m in res.messages], ["text", "file", "text"])

    def test_events_count_in_the_sample_too(self):
        res = LinePcImporter().parse(SAMPLE_LINE_PC)
        self.assertEqual(res.events, {"unsent": 1})


if __name__ == "__main__":
    unittest.main()
