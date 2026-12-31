import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
from chatsim.clean import assign_seq, redact_messages
from chatsim.importers.line_pc import LinePcImporter
from chatsim.models import Message
from chatsim.store import StoreError, Vault, slugify, validate_person_id
from samples import ME, OTHER, SAMPLE_LINE_PC


def sample():
    result = LinePcImporter().parse(SAMPLE_LINE_PC)
    msgs, _ = redact_messages(result.messages)
    return result.participants, assign_seq(msgs)


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.vault = Vault(Path(self.tmp.name) / "vault")
        self.participants, self.msgs = sample()

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, msgs, **over):
        kwargs = dict(
            display_name=OTHER, me_name=ME, participants=self.participants, source_format="line_pc", messages=msgs
        )
        kwargs.update(over)
        return self.vault.add_import("xiaohua", **kwargs)

    def test_save_and_reload(self):
        res = self.add(self.msgs)
        self.assertEqual((res["added"], res["duplicates"], res["total"]), (11, 0, 11))
        self.assertEqual(self.vault.load_messages("xiaohua"), self.msgs)
        meta = self.vault.load_meta("xiaohua")
        self.assertEqual(meta["counts"]["total"], 11)
        self.assertEqual(meta["counts"]["text"], 8)
        self.assertEqual((meta["first_ts"], meta["last_ts"]), ("2026-01-05T09:00", "2026-01-06T20:40"))
        self.assertEqual([p["id"] for p in self.vault.list_persons()], ["xiaohua"])

    def test_importing_the_same_messages_twice_adds_nothing(self):
        self.add(self.msgs, import_info={"sha256": "abc"})
        res = self.add(self.msgs, import_info={"sha256": "abc"})
        self.assertEqual((res["added"], res["duplicates"], res["total"]), (0, 11, 11))
        self.assertTrue(res["already_imported"])
        self.assertEqual(len(self.vault.load_meta("xiaohua")["imports"]), 2)

    def test_overlapping_exports_are_merged_in_time_order(self):
        self.add(self.msgs[:6])
        res = self.add(self.msgs[3:])
        self.assertEqual((res["added"], res["duplicates"], res["total"]), (5, 3, 11))
        self.assertEqual(self.vault.load_messages("xiaohua"), self.msgs)

    def test_a_later_export_extends_the_chat(self):
        self.add(self.msgs[:4])
        newer = [Message("2026-02-01T10:00", ME, "新的訊息")]
        res = self.add(newer)
        self.assertEqual(res["total"], 5)
        self.assertEqual(self.vault.load_messages("xiaohua")[-1].text, "新的訊息")

    def test_wrong_me_name_is_refused(self):
        self.add(self.msgs)
        with self.assertRaises(StoreError):
            self.add(self.msgs, me_name=OTHER)

    def test_different_participants_are_refused(self):
        self.add(self.msgs)
        with self.assertRaises(StoreError):
            self.add(self.msgs, participants=[ME, "someone else"])

    def test_mixing_redaction_profiles_is_refused(self):
        self.add(self.msgs, redaction_profile="standard-v1")
        self.assertEqual(self.vault.load_meta("xiaohua")["redaction_profile"], "standard-v1")
        res = self.add(self.msgs, redaction_profile="standard-v1")      # same profile: fine
        self.assertEqual(res["added"], 0)
        with self.assertRaises(StoreError):
            self.add(self.msgs, redaction_profile="off")
        with self.assertRaises(StoreError):
            self.add(self.msgs, redaction_profile="standard-v2")

    def test_mixing_parser_versions_is_refused(self):
        self.add(self.msgs, parser="line_pc-v2")
        self.assertEqual(self.vault.load_meta("xiaohua")["parser"], "line_pc-v2")
        res = self.add(self.msgs, parser="line_pc-v2")      # same parser: fine
        self.assertEqual(res["added"], 0)
        with self.assertRaises(StoreError):
            self.add(self.msgs, parser="line_pc-v3")
        self.assertEqual(self.vault.load_meta("xiaohua")["parser"], "line_pc-v2")

    def test_person_saved_without_a_parser_version_is_refused(self):
        self.add(self.msgs)                                  # like a person saved by an older chatsim
        with self.assertRaises(StoreError) as ctx:
            self.add(self.msgs, parser="line_pc-v2")
        self.assertIn("older chatsim", str(ctx.exception))

    def test_plan_import_for_a_new_person(self):
        plan = self.vault.plan_import("xiaohua", me_name=ME, participants=self.participants, messages=self.msgs)
        self.assertEqual((plan["exists"], plan["would_add"], plan["duplicates"]), (False, 11, 0))
        self.assertFalse(self.vault.root.exists())                 # nothing written

    def test_plan_import_counts_messages_in_the_saved_period(self):
        self.add(self.msgs[:6])
        plan = self.vault.plan_import("xiaohua", me_name=ME, participants=self.participants, messages=self.msgs)
        self.assertEqual((plan["exists"], plan["would_add"], plan["duplicates"]), (True, 5, 6))
        self.assertEqual((plan["saved_total"], plan["saved_first"]), (6, "2026-01-05T09:00"))
        self.assertEqual((plan["in_saved_period"], plan["duplicates_in_saved_period"]), (6, 6))
        other_chat = [Message(m.ts, m.sender, "別的聊天" + m.text, m.kind, m.seq) for m in self.msgs]
        plan = self.vault.plan_import("xiaohua", me_name=ME, participants=self.participants, messages=other_chat)
        self.assertEqual((plan["in_saved_period"], plan["duplicates_in_saved_period"]), (6, 0))

    def test_plan_import_runs_the_same_checks(self):
        self.add(self.msgs, parser="line_pc-v3")
        with self.assertRaises(StoreError):
            self.vault.plan_import("xiaohua", me_name=OTHER, participants=self.participants, messages=self.msgs)
        with self.assertRaises(StoreError):
            self.vault.plan_import("xiaohua", me_name=ME, participants=self.participants, messages=self.msgs,
                                   parser="line_pc-v2")

    def test_unicode_line_separators_survive(self):
        tricky = [
            Message("2026-01-05T09:00", ME, "a\u2028b\u2029c\x85d"),
            Message("2026-01-05T09:01", OTHER, 'quote " and \\ and \r\n and \t'),
            Message("2026-01-05T09:02", ME, "表情 😀 ok"),
        ]
        self.add(tricky)
        self.assertEqual(self.vault.load_messages("xiaohua"), tricky)

    def test_no_temporary_files_are_left_behind(self):
        self.add(self.msgs)
        leftovers = list((self.vault.persons_dir / "xiaohua").glob("*.tmp"))
        self.assertEqual(leftovers, [])

    def test_remove_person(self):
        self.add(self.msgs)
        self.vault.remove_person("xiaohua")
        self.assertEqual(self.vault.list_persons(), [])
        with self.assertRaises(StoreError):
            self.vault.remove_person("xiaohua")

    def test_unknown_person(self):
        with self.assertRaises(StoreError):
            self.vault.load_meta("nobody")


class IdTests(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(slugify("小華"), "小華")
        self.assertEqual(slugify("Mary  Ann"), "mary-ann")
        self.assertEqual(slugify("  A/B:C  "), "abc")
        self.assertEqual(slugify("CON"), "con-1")
        self.assertLessEqual(len(slugify("x" * 200)), 64)

    def test_slugify_rejects_names_with_nothing_usable(self):
        for bad in ("", "   ", "!!!", "///"):
            with self.assertRaises(StoreError):
                slugify(bad)

    def test_validate_person_id(self):
        for good in ("小華", "mary-ann", "a_b", "x1"):
            self.assertEqual(validate_person_id(good), good)
        for bad in ("", "../x", "a b", "a/b", "a\\b", ".", "..", "nul", "x" * 65, "abc\n"):
            with self.assertRaises(StoreError):
                validate_person_id(bad)


if __name__ == "__main__":
    unittest.main()
