"""Telegram Desktop JSON importer (P8-3), on invented data only."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401  (adds ../src to sys.path)
from chatsim.cli import main
from chatsim.importers import IMPORTERS, ImporterError, detect
from chatsim.importers.telegram_json import TelegramJsonImporter
from chatsim.importing import prepare_import, save_import, sniff_file
from chatsim.store import StoreError, Vault
from samples import (ME, MULTILINE_TEXT, OTHER, SAMPLE_LINE_PC, SAMPLE_LINE_PHONE, SAMPLE_TELEGRAM, SAMPLE_TELEGRAM_ACCOUNT,
                     SAMPLE_TELEGRAM_GROUP, SAMPLE_WHATSAPP_ANDROID)


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


def chat(messages, name=OTHER):
    return json.dumps({"name": name, "type": "personal_chat", "id": 1, "messages": messages}, ensure_ascii=False)


class SniffTests(unittest.TestCase):
    def test_recognised_and_picked(self):
        self.assertGreaterEqual(TelegramJsonImporter().sniff(SAMPLE_TELEGRAM), 0.9)
        self.assertEqual(detect(SAMPLE_TELEGRAM).name, "telegram_json")

    def test_other_formats_are_not_taken(self):
        imp = TelegramJsonImporter()
        for text in (SAMPLE_LINE_PC, SAMPLE_LINE_PHONE, SAMPLE_WHATSAPP_ANDROID, "hello\n", "[1, 2, 3]",
                     '{"name": "x", "items": []}'):
            self.assertEqual(imp.sniff(text), 0.0)

    def test_the_other_importers_do_not_take_telegram(self):
        for name, importer in IMPORTERS.items():
            if name != "telegram_json":
                self.assertEqual(importer.sniff(SAMPLE_TELEGRAM), 0.0, name)


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.result = TelegramJsonImporter().parse(SAMPLE_TELEGRAM)
        self.msgs = self.result.messages

    def test_participants_and_the_chats_name(self):
        self.assertEqual(self.result.participants, [ME, OTHER])
        self.assertEqual(self.result.partner, OTHER)
        self.assertEqual(self.result.format, "telegram_json")
        self.assertIsNone(self.result.date_order)

    def test_kinds_and_times_cut_to_the_minute(self):
        self.assertEqual([m.kind for m in self.msgs],
                         ["text", "text", "photo", "text", "sticker", "file", "video", "call", "text", "text", "text",
                          "file", "empty", "text"])
        self.assertEqual(self.msgs[0].ts, "2026-01-05T09:00")
        self.assertEqual(self.msgs[1].ts, "2026-01-05T09:01")

    def test_text_pieces_are_joined(self):
        self.assertEqual(self.msgs[1].text, "看這個 https://example.com/a")
        self.assertEqual(self.msgs[13].text, "好喔")

    def test_a_caption_is_its_own_text_message_after_the_photo(self):
        self.assertEqual([(m.kind, m.text, m.sender) for m in self.msgs[2:4]],
                         [("photo", "", OTHER), ("text", "海邊", OTHER)])

    def test_a_stickers_emoji_is_not_stored_as_text(self):
        self.assertEqual((self.msgs[4].kind, self.msgs[4].text), ("sticker", ""))
        self.assertNotIn("😂", [m.text for m in self.msgs])

    def test_a_call_belongs_to_the_caller(self):
        self.assertEqual((self.msgs[7].kind, self.msgs[7].sender), ("call", ME))

    def test_forwarded_and_service_lines_are_skipped_and_counted(self):
        self.assertEqual(self.result.events, {"forwarded": 1, "pin_message": 1})
        self.assertEqual(self.result.system_events, 2)
        self.assertNotIn("轉傳的文字", [m.text for m in self.msgs])

    def test_several_lines_and_the_edited_text(self):
        self.assertEqual(self.msgs[8].text, MULTILINE_TEXT)

    def test_a_group_keeps_everyone_who_wrote(self):
        r = TelegramJsonImporter().parse(SAMPLE_TELEGRAM_GROUP)
        self.assertEqual(r.participants, [ME, OTHER, "阿美", "大雄"])
        self.assertEqual(r.partner, "週末小組")
        self.assertEqual(r.events, {"invite_members": 1})

    def test_two_accounts_with_one_name_give_a_warning_without_text(self):
        r = TelegramJsonImporter().parse(chat([
            {"type": "message", "date": "2026-01-05T09:00:00", "from": ME, "from_id": "user1", "text": "在嗎"},
            {"type": "message", "date": "2026-01-05T09:01:00", "from": OTHER, "from_id": "user2", "text": "在"},
            {"type": "message", "date": "2026-01-05T09:02:00", "from": OTHER, "from_id": "user3", "text": "我也在"},
        ]))
        self.assertEqual(len(r.warnings), 1)
        self.assertIn("more than one Telegram account", r.warnings[0])
        self.assertNotIn("我也在", r.warnings[0])

    def test_a_missing_sender_and_a_missing_date(self):
        r = TelegramJsonImporter().parse(chat([
            {"type": "message", "date": "2026-01-05T09:00:00", "from": None, "text": "舊帳號"},
            {"type": "message", "from": ME, "text": "沒有日期"},
            {"type": "message", "date": "2026-01-05T09:02:00", "from": ME, "text": "好"},
        ]))
        self.assertEqual(r.participants, ["Deleted Account", ME])
        self.assertTrue(any("without a readable date" in w for w in r.warnings))

    def test_a_whole_account_export_is_refused_with_advice(self):
        with self.assertRaises(ImporterError) as ctx:
            TelegramJsonImporter().parse(SAMPLE_TELEGRAM_ACCOUNT)
        self.assertIn("whole Telegram account", str(ctx.exception))
        self.assertIn("Export chat history", str(ctx.exception))
        self.assertGreaterEqual(TelegramJsonImporter().sniff('{"about": "x", "personal_information": {"a": 1}}'), 0.9)

    def test_broken_or_foreign_json_is_refused(self):
        imp = TelegramJsonImporter()
        for text in ('{"messages": [', "[1, 2]", '{"name": "x"}', chat([])):
            with self.assertRaises(ImporterError):
                imp.parse(text)


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = Vault(self.root / "vault")
        self.export = self.root / "result.json"
        self.export.write_text(SAMPLE_TELEGRAM, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_sniff_suggests_me_from_the_chats_name(self):
        s = sniff_file(self.export)
        self.assertEqual((s.format, s.partner, s.suggested_me), ("telegram_json", OTHER, ME))

    def test_import_redacts_numbers_repeats_and_drops_empty(self):
        plan = prepare_import(self.vault, self.export, ME)
        self.assertEqual((plan.pid, plan.parser, plan.dropped_empty), (OTHER, "telegram_json-v1", 1))
        self.assertEqual(plan.messages[1].text, "看這個 <URL>")
        oks = [m for m in plan.messages if m.text == "ok"]
        self.assertEqual([m.seq for m in oks], [0, 1])                   # same sender, text and minute
        res = save_import(self.vault, plan)
        self.assertEqual(res["added"], 13)
        meta = self.vault.load_meta(OTHER)
        self.assertEqual((meta["parser"], meta["source_format"]), ("telegram_json-v1", "telegram_json"))
        self.assertEqual(save_import(self.vault, prepare_import(self.vault, self.export, ME))["added"], 0)

    def test_a_group_takes_its_id_from_the_chats_name(self):
        group = self.root / "group.json"
        group.write_text(SAMPLE_TELEGRAM_GROUP, encoding="utf-8")
        plan = prepare_import(self.vault, group, ME, group=True)
        self.assertEqual((plan.pid, plan.members, plan.is_group), ("週末小組", 3, True))

    def test_not_merged_into_a_person_from_a_line_export(self):
        line = self.root / "line.txt"
        line.write_bytes(SAMPLE_LINE_PC.encode("utf-8"))
        save_import(self.vault, prepare_import(self.vault, line, ME, person="hua"))
        with self.assertRaises(StoreError) as ctx:
            prepare_import(self.vault, self.export, ME, person="hua")
        self.assertIn("one kind of export", str(ctx.exception))

    def test_cli_prints_counts_and_names_never_message_text(self):
        code, out, err = run("sniff", self.export)
        self.assertEqual(code, 0, err)
        self.assertIn("detected: telegram_json", out)
        self.assertIn(f'use --me "{ME}"', out)
        self.assertIn("system lines skipped: 2 (forwarded 1, pin_message 1)", out)
        code, out2, err = run("import", self.export, "--me", ME, "--dry-run", "--vault", self.root / "v2")
        self.assertEqual(code, 0, err)
        self.assertIn("format: telegram_json", out2)
        self.assertIn("dry run: nothing was saved", out2)
        for text in ("早安", "海邊", "第一行", "轉傳的文字", "example.com"):
            self.assertNotIn(text, out + out2 + err)
        self.assertNotIn("dates:", out + out2)                     # only WhatsApp has a date order


if __name__ == "__main__":
    unittest.main()
