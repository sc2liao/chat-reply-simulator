"""WhatsApp text importer (P8-3), on invented data only."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401  (adds ../src to sys.path)
from chatsim.cli import main
from chatsim.importers import IMPORTERS, ImporterError, detect
from chatsim.importers.whatsapp_txt import WhatsAppTxtImporter, choose_order
from chatsim.importing import prepare_import, read_export, save_import, sniff_file
from chatsim.store import Vault
from samples import (ME, MULTILINE_TEXT, OTHER, SAMPLE_LINE_PC, SAMPLE_LINE_PHONE, SAMPLE_TELEGRAM,
                     SAMPLE_WHATSAPP_AMBIGUOUS, SAMPLE_WHATSAPP_ANDROID, SAMPLE_WHATSAPP_GROUP, SAMPLE_WHATSAPP_IOS,
                     SAMPLE_WHATSAPP_IOS_GROUP, SAMPLE_WHATSAPP_US, synthetic_line_pc)

SAMPLES = (SAMPLE_WHATSAPP_ANDROID, SAMPLE_WHATSAPP_US, SAMPLE_WHATSAPP_IOS, SAMPLE_WHATSAPP_AMBIGUOUS,
           SAMPLE_WHATSAPP_GROUP, SAMPLE_WHATSAPP_IOS_GROUP)


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


def parse(text, **kw):
    return WhatsAppTxtImporter().parse(text, **kw)


class SniffTests(unittest.TestCase):
    def test_every_layout_is_recognised_and_picked(self):
        for text in SAMPLES:
            self.assertGreaterEqual(WhatsAppTxtImporter().sniff(text), 0.9)
            self.assertEqual(detect(text).name, "whatsapp_txt")

    def test_other_formats_are_not_taken(self):
        imp = WhatsAppTxtImporter()
        for text in (SAMPLE_LINE_PC, SAMPLE_LINE_PHONE, synthetic_line_pc(), SAMPLE_TELEGRAM, "hello\nworld\n"):
            self.assertEqual(imp.sniff(text), 0.0)

    def test_the_other_importers_do_not_take_whatsapp(self):
        for name, importer in IMPORTERS.items():
            if name != "whatsapp_txt":
                for text in SAMPLES:
                    self.assertEqual(importer.sniff(text), 0.0, name)


class AndroidTests(unittest.TestCase):
    def setUp(self):
        self.result = parse(SAMPLE_WHATSAPP_ANDROID)
        self.msgs = self.result.messages

    def test_participants_kinds_and_times(self):
        self.assertEqual(self.result.participants, [ME, OTHER])
        self.assertIsNone(self.result.partner)                   # Android writes no chat name
        self.assertEqual([m.kind for m in self.msgs],
                         ["text", "file", "text", "text", "text", "file", "photo", "text", "text", "text"])
        self.assertEqual((self.msgs[0].ts, self.msgs[5].ts), ("2026-01-13T21:00", "2026-01-14T08:30"))
        self.assertEqual((self.result.date_order, self.result.uncertain_date_order), ("dmy", False))

    def test_several_lines_and_the_edited_mark(self):
        self.assertEqual(self.msgs[3].text, MULTILINE_TEXT)
        self.assertEqual(self.msgs[4].text, "改過的訊息")

    def test_an_attached_photo_and_its_caption(self):
        self.assertEqual([(m.kind, m.text) for m in self.msgs[6:8]],
                         [("photo", "IMG-20260114-WA0001.jpg (file attached)"), ("text", "早餐")])

    def test_notices_and_deleted_messages_are_skipped_and_counted(self):
        self.assertEqual(self.result.events, {"deleted": 1, "encryption": 1})
        self.assertNotIn("This message was deleted", [m.text for m in self.msgs])

    def test_bom_and_crlf_give_the_same_messages(self):
        r = parse("\ufeff" + SAMPLE_WHATSAPP_ANDROID.replace("\n", "\r\n"))
        self.assertEqual([m.to_dict() for m in r.messages], [m.to_dict() for m in self.msgs])

    def test_lines_before_the_first_message_are_counted(self):
        r = parse("\n".join(["雜訊"] * 6) + "\n" + SAMPLE_WHATSAPP_ANDROID)
        self.assertTrue(any("6 lines could not be placed" in w for w in r.warnings))


class OtherLayoutTests(unittest.TestCase):
    def test_twelve_hour_time_month_first_with_narrow_spaces(self):
        r = parse(SAMPLE_WHATSAPP_US)
        self.assertEqual(r.date_order, "mdy")
        self.assertEqual([m.ts for m in r.messages],
                         ["2026-01-13T21:00", "2026-01-13T21:01", "2026-01-14T00:05", "2026-01-14T12:30"])

    def test_iphone_layout(self):
        r = parse(SAMPLE_WHATSAPP_IOS)
        self.assertEqual(r.participants, [ME, OTHER])
        self.assertEqual(r.partner, OTHER)                     # the encryption notice is under the chat's name
        self.assertEqual([m.kind for m in r.messages], ["text", "photo", "sticker", "file", "call", "text", "text"])
        self.assertEqual(r.messages[5].text, "好喔")
        self.assertEqual(r.messages[6].ts, "2026-01-17T09:00")
        self.assertEqual(r.events, {"deleted": 1, "encryption": 1})
        self.assertFalse(any("\u200e" in m.text for m in r.messages))

    def test_android_group_notices_never_become_members(self):
        r = parse(SAMPLE_WHATSAPP_GROUP)
        self.assertEqual(r.participants, [ME, OTHER, "阿美", "大雄"])
        self.assertEqual(r.events, {"notice": 3})              # created, added, a subject with ": " inside quotes

    def test_iphone_group_notices_under_the_groups_name(self):
        r = parse(SAMPLE_WHATSAPP_IOS_GROUP)
        self.assertEqual(r.participants, [ME, OTHER, "阿美", "大雄"])
        self.assertEqual(r.partner, "週末小組")
        self.assertEqual(r.events, {"encryption": 1, "notice": 2})

    def test_a_year_written_first(self):
        r = parse(f"2026-01-05, 21:00 - {ME}: 早\n2026-01-05, 21:01 - {OTHER}: 早安\n")
        self.assertEqual((r.date_order, r.messages[1].ts), ("ymd", "2026-01-05T21:01"))

    def test_typed_text_that_resembles_a_placeholder_stays_text(self):
        r = parse(f"13/1/26, 9:00 - {ME}: the video omitted the ending\n13/1/26, 9:01 - {OTHER}: voice call?\n")
        self.assertEqual([m.kind for m in r.messages], ["text", "text"])


class DateOrderTests(unittest.TestCase):
    def test_the_file_decides_when_one_number_is_above_twelve(self):
        self.assertEqual(choose_order([("13", "1", "26")]), ("dmy", True))
        self.assertEqual(choose_order([("1", "13", "26")]), ("mdy", True))

    def test_the_order_in_which_dates_go_forward_decides(self):
        # 12 January then 1 February goes forward; 1 December then 2 January goes back.
        self.assertEqual(choose_order([("12", "1", "26"), ("1", "2", "26")]), ("dmy", True))

    def test_both_orders_fit_so_the_owner_must_say(self):
        r = parse(SAMPLE_WHATSAPP_AMBIGUOUS)
        self.assertTrue(r.uncertain_date_order)
        self.assertEqual(parse(SAMPLE_WHATSAPP_AMBIGUOUS, date_order="dmy").messages[0].ts, "2026-02-01T10:00")
        r = parse(SAMPLE_WHATSAPP_AMBIGUOUS, date_order="mdy")
        self.assertFalse(r.uncertain_date_order)
        self.assertEqual((r.messages[0].ts, r.messages[2].ts), ("2026-01-02T10:00", "2026-03-02T18:00"))

    def test_an_order_that_cannot_read_the_file_is_refused(self):
        with self.assertRaises(ImporterError) as ctx:
            parse(SAMPLE_WHATSAPP_ANDROID, date_order="mdy")
        self.assertIn("cannot be read as month/day/year", str(ctx.exception))
        with self.assertRaises(ImporterError):
            parse(SAMPLE_WHATSAPP_ANDROID, date_order="ydm")

    def test_dates_going_back_give_a_warning(self):
        text = f"12/1/26, 10:00 - {ME}: 早\n1/2/26, 10:00 - {OTHER}: 早安\n"
        self.assertEqual(parse(text).warnings, [])
        self.assertTrue(any("goes back 1 time" in w for w in parse(text, date_order="mdy").warnings))


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = Vault(self.root / "vault")
        self.unclear = self.root / "WhatsApp Chat with Hua.txt"
        self.unclear.write_text(SAMPLE_WHATSAPP_AMBIGUOUS, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_an_unclear_date_order_stops_the_import_until_given(self):
        with self.assertRaises(ImporterError) as ctx:
            prepare_import(self.vault, self.unclear, ME)
        self.assertIn("--date-order dmy", str(ctx.exception))
        plan = prepare_import(self.vault, self.unclear, ME, date_order="mdy")
        save_import(self.vault, plan)
        self.assertEqual(self.vault.load_messages(plan.pid)[0].ts, "2026-01-02T10:00")
        self.assertEqual(self.vault.load_meta(plan.pid)["imports"][-1]["date_order"], "mdy")
        self.assertEqual(self.vault.load_meta(plan.pid)["parser"], "whatsapp_txt-v1")

    def test_sniff_reports_the_date_order(self):
        s = sniff_file(self.unclear)
        self.assertTrue(s.uncertain_date_order)
        s = sniff_file(self.unclear, date_order="dmy")
        self.assertEqual((s.date_order, s.uncertain_date_order), ("dmy", False))

    def test_a_group_needs_an_id_on_android_and_takes_the_name_on_an_iphone(self):
        android, iphone = self.root / "android.txt", self.root / "iphone.txt"
        android.write_text(SAMPLE_WHATSAPP_GROUP, encoding="utf-8")
        iphone.write_text(SAMPLE_WHATSAPP_IOS_GROUP, encoding="utf-8")
        with self.assertRaises(ImporterError):
            prepare_import(self.vault, android, ME, group=True)
        self.assertEqual(prepare_import(self.vault, android, ME, group=True, person="weekend").members, 3)
        self.assertEqual(prepare_import(self.vault, iphone, ME, group=True).pid, "週末小組")

    def test_a_zip_file_gets_a_clear_message(self):
        zipped = self.root / "chat.zip"
        zipped.write_bytes(b"PK\x03\x04" + b"\x00" * 30)
        with self.assertRaises(ImporterError) as ctx:
            read_export(zipped)
        self.assertIn("Unzip it first", str(ctx.exception))

    def test_cli_date_order_and_no_message_text(self):
        code, out, err = run("sniff", self.unclear)
        self.assertEqual(code, 0, err)
        self.assertIn("dates: they fit both", out)
        code, out2, err2 = run("import", self.unclear, "--me", ME, "--vault", self.root / "v")
        self.assertNotEqual(code, 0)
        self.assertIn("--date-order", err2)
        code, out3, err3 = run("import", self.unclear, "--me", ME, "--date-order", "mdy", "--vault", self.root / "v")
        self.assertEqual(code, 0, err3)
        self.assertIn("dates: month/day/year", out3)
        code, out4, _ = run("sniff", self.unclear, "--date-order", "dmy")
        self.assertIn("dates: day/month/year (as given with --date-order)", out4)
        for text in ("早安", "下班了", "辛苦了"):
            self.assertNotIn(text, out + out2 + err2 + out3 + err3 + out4)


if __name__ == "__main__":
    unittest.main()
