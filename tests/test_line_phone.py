import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401  (adds ../src to sys.path)
from chatsim.importers import ImporterError, detect
from chatsim.importers.line_pc import LinePcImporter
from chatsim.importers.line_phone import LinePhoneImporter
from chatsim.importing import prepare_import, save_import, sniff_file
from chatsim.store import StoreError, Vault
from samples import ME, MULTILINE_TEXT, OTHER, SAMPLE_LINE_PC, SAMPLE_LINE_PHONE, SAMPLE_LINE_PHONE_12H, synthetic_line_pc


class SniffTests(unittest.TestCase):
    def setUp(self):
        self.imp = LinePhoneImporter()

    def test_recognises_sample_with_header(self):
        self.assertGreaterEqual(self.imp.sniff(SAMPLE_LINE_PHONE), 0.9)

    def test_recognises_sample_without_header(self):
        body = SAMPLE_LINE_PHONE.split("\n", 3)[3]
        self.assertGreaterEqual(self.imp.sniff(body), 0.6)

    def test_rejects_plain_text_and_pc_exports(self):
        self.assertEqual(self.imp.sniff("hello\nworld\n"), 0.0)
        self.assertEqual(self.imp.sniff(SAMPLE_LINE_PC), 0.0)
        self.assertEqual(self.imp.sniff(synthetic_line_pc()), 0.0)

    def test_pc_importer_rejects_phone_exports(self):
        self.assertEqual(LinePcImporter().sniff(SAMPLE_LINE_PHONE), 0.0)

    def test_detect_picks_the_right_importer(self):
        self.assertEqual(detect(SAMPLE_LINE_PHONE).name, "line_phone")
        self.assertEqual(detect(SAMPLE_LINE_PC).name, "line_pc")


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.result = LinePhoneImporter().parse(SAMPLE_LINE_PHONE)
        self.msgs = self.result.messages

    def test_participants_and_partner(self):
        self.assertEqual(self.result.participants, [ME, OTHER])
        self.assertEqual(self.result.partner, OTHER)
        self.assertEqual(self.result.format, "line_phone")

    def test_messages_kinds_and_times(self):
        self.assertEqual(len(self.msgs), 12)
        self.assertEqual([m.kind for m in self.msgs],
                         ["text", "sticker", "text", "text", "video", "text", "photo", "call", "text", "text", "text", "text"])
        self.assertEqual(self.msgs[0].ts, "2026-01-05T09:00")
        self.assertEqual(self.msgs[9].ts, "2026-01-06T20:30")
        self.assertEqual((self.msgs[1].sender, self.msgs[1].text), (OTHER, "[貼圖]"))

    def test_several_lines_lose_their_quotes(self):
        self.assertEqual(self.msgs[3].text, MULTILINE_TEXT)

    def test_a_tab_inside_the_text_stays(self):
        self.assertEqual(self.msgs[5].text, "欄位\t裡有 tab")

    def test_one_line_quotes_stay(self):
        text = "2026/01/05（一）\n09:00\t小明\t\"引號\"\n09:01\t小華\t好\n"
        self.assertEqual(LinePhoneImporter().parse(text).messages[0].text, '"引號"')

    def test_a_date_with_the_wrong_weekday_is_message_text(self):
        self.assertEqual(self.msgs[10].text, "要記得\n2026/12/30（一）")
        self.assertEqual(self.msgs[11].ts, "2026-01-06T20:35")
        self.assertTrue(any("weekday does not match" in w for w in self.result.warnings))

    def test_notices_are_skipped_and_counted(self):
        self.assertEqual(self.result.events, {"notice": 1, "unsent": 1})
        self.assertEqual(self.result.system_events, 2)
        self.assertNotIn("小華已收回訊息", [m.text for m in self.msgs])

    def test_unknown_bracket_word_is_text_with_a_warning_without_text(self):
        self.assertEqual((self.msgs[8].kind, self.msgs[8].text), ("text", "[哭哭]"))
        self.assertTrue(any("square brackets" in w for w in self.result.warnings))
        for w in self.result.warnings:
            for m in self.msgs:
                if m.kind == "text":
                    self.assertNotIn(m.text, w)

    def test_twelve_hour_times_and_weekday_variants(self):
        r = LinePhoneImporter().parse(SAMPLE_LINE_PHONE_12H)
        self.assertEqual([m.ts for m in r.messages],
                         ["2026-01-04T00:05", "2026-01-05T09:30", "2026-01-05T12:10", "2026-01-05T21:05"])
        self.assertEqual(r.warnings, [])

    def test_bom_and_crlf_give_the_same_messages(self):
        variant = "\ufeff" + SAMPLE_LINE_PHONE.replace("\n", "\r\n")
        r = LinePhoneImporter().parse(variant)
        self.assertEqual([m.to_dict() for m in r.messages], [m.to_dict() for m in self.msgs])
        self.assertEqual(r.partner, OTHER)

    def test_lines_before_the_first_day_are_counted_but_not_the_header(self):
        self.assertFalse(any("could not be placed" in w for w in self.result.warnings))
        noisy = "\n".join(["雜訊"] * 6) + "\n" + SAMPLE_LINE_PHONE.split("\n", 3)[3]
        r = LinePhoneImporter().parse(noisy)
        self.assertTrue(any("6 lines could not be placed" in w for w in r.warnings))

    def test_a_file_without_messages_is_refused(self):
        with self.assertRaises(ImporterError):
            LinePhoneImporter().parse("[LINE] 與小華的聊天記錄\n儲存日期： 2026/02/01 10:00\n")


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = Vault(self.root / "vault")
        self.phone = self.root / "phone.txt"
        self.phone.write_bytes(SAMPLE_LINE_PHONE.encode("utf-8"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_sniff_suggests_me_from_the_header(self):
        s = sniff_file(self.phone)
        self.assertEqual(s.format, "line_phone")
        self.assertEqual(s.partner, OTHER)
        self.assertEqual(s.suggested_me, ME)

    def test_import_saves_the_person_with_the_phone_parser(self):
        plan = prepare_import(self.vault, self.phone, ME)
        result = save_import(self.vault, plan)
        meta = self.vault.load_meta(plan.pid)
        self.assertEqual(result["added"], 12)
        self.assertEqual(meta["parser"], "line_phone-v1")
        self.assertEqual(meta["source_format"], "line_phone")
        self.assertEqual(meta["counts"]["call"], 1)

    def test_a_phone_export_is_not_merged_into_a_person_from_a_pc_export(self):
        pc = self.root / "pc.txt"
        pc.write_bytes(SAMPLE_LINE_PC.encode("utf-8"))
        save_import(self.vault, prepare_import(self.vault, pc, ME, person="hua"))
        with self.assertRaises(StoreError) as ctx:
            prepare_import(self.vault, self.phone, ME, person="hua")
        self.assertIn("one kind of export", str(ctx.exception))
        self.assertIn("--person NEW_ID", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
