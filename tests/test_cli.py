import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
from chatsim.cli import main
from chatsim.importers import IMPORTERS, parser_id
from chatsim.store import Vault
from samples import ME, ME_LINES, OTHER, SAMPLE_LINE_PC, SAMPLE_LINE_PC_EVENTS, THEM_LINES, synthetic_line_pc


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.export = self.dir / "chat.txt"
        self.export.write_bytes(SAMPLE_LINE_PC.encode("utf-8"))
        self.vault = self.dir / "vault"

    def tearDown(self):
        self.tmp.cleanup()

    def do_import(self, *extra):
        return run("import", self.export, "--me", ME, "--vault", self.vault, *extra)

    def test_sniff(self):
        code, out, _ = run("sniff", self.export)
        self.assertEqual(code, 0)
        self.assertIn("detected: line_pc", out)
        self.assertIn("messages: 11", out)

    def test_sniff_unknown_file(self):
        other = self.dir / "other.txt"
        other.write_text("just some text\n", encoding="utf-8")
        code, out, _ = run("sniff", other)
        self.assertEqual(code, 1)
        self.assertIn("detected: none", out)

    def test_import_persons_stats(self):
        code, out, err = self.do_import()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("kept: 11", out)
        self.assertIn("person id: " + OTHER, out)
        self.assertIn("1 links", out)
        self.assertIn("1 number runs", out)

        code, out, _ = run("persons", "--vault", self.vault)
        self.assertEqual(code, 0)
        self.assertIn(OTHER, out)
        self.assertIn("messages 11", out)

        code, out, _ = run("stats", OTHER, "--vault", self.vault, "--json")
        self.assertEqual(code, 0)
        s = json.loads(out)
        self.assertEqual(s["messages"], 11)
        self.assertEqual(s["by_sender"], {"me": 5, "them": 6})
        self.assertEqual(s["kinds"], {"call": 1, "photo": 1, "sticker": 1, "text": 8})
        self.assertEqual((s["turns"], s["sessions"]), (9, 2))
        self.assertEqual(s["exchanges"], {"me": 2, "them": 2})
        self.assertEqual(s["same_minute_repeats"], 1)

        code, out, _ = run("stats", OTHER, "--vault", self.vault)
        self.assertEqual(code, 0)
        self.assertIn("messages: 11", out)

    def test_redaction_is_applied_before_saving(self):
        self.do_import()
        texts = [m.text for m in Vault(self.vault).load_messages(OTHER)]
        self.assertIn("看這個<URL>，然後打 <NUMBER>", texts)
        self.assertFalse(any("example.com" in t or "0912" in t for t in texts))

    def test_redact_off_keeps_original_text(self):
        code, out, _ = self.do_import("--redact", "off")
        self.assertEqual(code, 0)
        self.assertIn("redaction: OFF", out)
        texts = [m.text for m in Vault(self.vault).load_messages(OTHER)]
        self.assertTrue(any("example.com" in t for t in texts))

    def test_importing_twice_adds_nothing_new(self):
        self.do_import()
        code, out, _ = self.do_import()
        self.assertEqual(code, 0)
        self.assertIn("saved: 0 new, 11 already saved; 11 messages in total", out)
        self.assertIn("imported before", out)

    def test_changing_redaction_for_a_saved_person_is_refused(self):
        self.do_import()
        code, _, err = self.do_import("--redact", "off")
        self.assertEqual(code, 2)
        self.assertIn("redaction", err)
        code, out, _ = run("stats", OTHER, "--vault", self.vault, "--json")
        self.assertEqual(json.loads(out)["messages"], 11)       # nothing was added

    def test_dry_run_saves_nothing(self):
        code, out, _ = self.do_import("--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("dry run", out)
        self.assertFalse(self.vault.exists())

    def test_wrong_me_name_is_an_error(self):
        code, _, err = run("import", self.export, "--me", "nobody", "--vault", self.vault)
        self.assertEqual(code, 2)
        self.assertIn("error:", err)
        self.assertFalse(self.vault.exists())

    def test_missing_file_is_an_error(self):
        code, _, err = run("import", self.dir / "missing.txt", "--me", ME, "--vault", self.vault)
        self.assertEqual(code, 2)
        self.assertIn("error:", err)

    def test_non_utf8_file_is_an_error(self):
        bad = self.dir / "bad.txt"
        bad.write_bytes(b"abc \x80\x81\xfa not utf8")
        code, _, err = run("import", bad, "--me", ME, "--vault", self.vault)
        self.assertEqual(code, 2)
        self.assertIn("UTF-8", err)

    def test_utf16_file_with_bom_is_read(self):
        utf16 = self.dir / "chat16.txt"
        utf16.write_bytes(SAMPLE_LINE_PC.encode("utf-16"))   # Python adds a BOM
        code, out, _ = run("import", utf16, "--me", ME, "--vault", self.vault)
        self.assertEqual(code, 0)
        self.assertIn("kept: 11", out)

    def test_utf8_file_with_bom_is_read(self):
        bom = self.dir / "chatbom.txt"
        bom.write_bytes(SAMPLE_LINE_PC.encode("utf-8-sig"))
        code, out, _ = run("import", bom, "--me", ME, "--vault", self.vault)
        self.assertEqual(code, 0)
        self.assertIn("kept: 11", out)

    def test_name_with_a_space_stops_the_import_until_names_are_given(self):
        lines = ["2026.01.05 Monday"]
        for i in range(6):
            lines += [f"09:{i:02d} {ME} 問題{i}", f"09:{i:02d} Mary Ann 回答{i}"]
        export = self.dir / "space.txt"
        export.write_text("\n".join(lines) + "\n", encoding="utf-8")

        code, out, _ = run("sniff", export)                 # sniff still reports, with a warning
        self.assertEqual(code, 0)
        self.assertIn("warning:", out)

        code, _, err = run("import", export, "--me", ME, "--vault", self.vault)
        self.assertEqual(code, 2)
        self.assertIn("--names", err)
        self.assertFalse(self.vault.exists())

        code, out, _ = run("import", export, "--me", ME, "--names", f"{ME},Mary Ann", "--vault", self.vault)
        self.assertEqual(code, 0)
        self.assertIn("person id: mary-ann", out)
        theirs = [m.text for m in Vault(self.vault).load_messages("mary-ann") if m.sender == "Mary Ann"]
        self.assertEqual(len(theirs), 6)
        self.assertFalse(any(t.startswith("Ann") for t in theirs))

    def test_import_says_whether_the_person_is_new(self):
        code, out, _ = self.do_import()
        self.assertEqual(code, 0)
        self.assertIn(f"person id: {OTHER} (new person)", out)
        code, out, _ = self.do_import()
        self.assertIn(f"person id: {OTHER} (adds to the saved person: 11 messages, 2026-01-05 .. 2026-01-06; "
                      "0 new, 11 already saved)", out)

    def another_chat_with_the_same_names(self):
        """Same two display names, same days, different messages: another contact called 小華."""
        text = (
            "2026.01.05 Monday\n"
            "09:30 小明 午安\n"
            "09:31 小華 吃了嗎\n"
            "12:00 小明 Stickers\n"
            "2026.01.06 Tuesday\n"
            "10:00 小華 好\n"
            "10:05 小明 嗯嗯\n"
        )
        other = self.dir / "other_chat.txt"
        other.write_text(text, encoding="utf-8")
        return other

    def test_a_different_chat_with_the_same_name_is_stopped(self):
        self.do_import()
        other = self.another_chat_with_the_same_names()
        code, _, err = run("import", other, "--me", ME, "--vault", self.vault)
        self.assertEqual(code, 2)
        self.assertIn("different chat", err)
        self.assertIn("--person", err)
        code, out, _ = run("stats", OTHER, "--vault", self.vault, "--json")
        self.assertEqual(json.loads(out)["messages"], 11)                 # nothing was added
        code, _, err = run("import", other, "--me", ME, "--vault", self.vault, "--dry-run")
        self.assertEqual(code, 2)                                           # a dry run stops the same way
        code, out, _ = run("import", other, "--me", ME, "--vault", self.vault, "--person", "another")
        self.assertEqual(code, 0)
        self.assertIn("person id: another (new person)", out)

    def test_merge_overrides_the_different_chat_check(self):
        self.do_import()
        other = self.another_chat_with_the_same_names()
        code, out, _ = run("import", other, "--me", ME, "--vault", self.vault, "--merge")
        self.assertEqual(code, 0)
        self.assertIn("saved: ", out)

    def test_dry_run_reports_a_refused_import(self):
        self.do_import()
        code, _, err = self.do_import("--redact", "off", "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("redaction", err)

    def test_sniff_and_import_count_line_notices(self):
        export = self.dir / "events.txt"
        export.write_text(SAMPLE_LINE_PC_EVENTS, encoding="utf-8")
        code, out, _ = run("sniff", export)
        self.assertEqual(code, 0)
        self.assertIn("system lines skipped: 5 (announcement 1, gift 1, transfer 1, unsent 2)", out)
        self.assertIn("call 2", out)
        self.assertIn("file 1", out)
        code, out, _ = run("import", export, "--me", ME, "--vault", self.vault)
        self.assertEqual(code, 0)
        meta = Vault(self.vault).load_meta(OTHER)
        self.assertEqual(meta["imports"][0]["events"], {"announcement": 1, "gift": 1, "transfer": 1, "unsent": 2})
        self.assertEqual(meta["counts"]["call"], 2)

    def test_parser_version_is_saved(self):
        self.do_import()
        meta = Vault(self.vault).load_meta(OTHER)
        expected = parser_id(IMPORTERS["line_pc"])
        self.assertEqual(meta["parser"], expected)
        self.assertEqual(meta["imports"][0]["parser"], expected)

    def test_person_id_override(self):
        code, out, _ = self.do_import("--person", "Best Friend")
        self.assertEqual(code, 0)
        self.assertIn("person id: best-friend", out)

    def test_remove_needs_confirmation(self):
        self.do_import()
        code, _, err = run("remove", OTHER, "--vault", self.vault)
        self.assertEqual(code, 2)
        self.assertIn("--yes", err)
        code, out, _ = run("remove", OTHER, "--vault", self.vault, "--yes")
        self.assertEqual(code, 0)
        code, out, _ = run("persons", "--vault", self.vault)
        self.assertIn("No saved people", out)

    def test_where(self):
        code, out, _ = run("where", "--vault", self.vault)
        self.assertEqual((code, out.strip()), (0, str(self.vault)))

    def test_output_never_contains_message_text(self):
        _, out1, _ = self.do_import()
        _, out2, _ = run("stats", OTHER, "--vault", self.vault)
        _, out3, _ = run("sniff", self.export)
        combined = out1 + out2 + out3
        for fragment in ("早安", "今天要幹嘛", "好喔", "第一行", "example.com"):
            self.assertNotIn(fragment, combined)

    def import_synthetic(self):
        export = self.dir / "synthetic.txt"
        export.write_text(synthetic_line_pc(), encoding="utf-8")
        code, out, err = run("import", export, "--me", ME, "--vault", self.vault)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def assert_no_chat_text(self, text):
        for line in ME_LINES + THEM_LINES:
            self.assertNotIn(line, text)

    def test_export_finetune_writes_into_the_vault(self):
        self.import_synthetic()
        code, out, err = run("export-finetune", OTHER, "--vault", self.vault)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("wrote ", out)
        self.assert_no_chat_text(out)
        path = Vault(self.vault).person_path(OTHER, "datasets", "them-train.jsonl")
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertGreater(len(lines), 10)
        chat = json.loads(lines[0])["messages"]
        self.assertEqual(chat[0]["role"], "system")
        self.assertEqual(chat[-1]["role"], "assistant")
        meta = json.loads(path.with_name("them-train.meta.json").read_text(encoding="utf-8"))
        self.assertEqual((meta["role"], meta["split"], meta["counts"]["written"]), ("them", "train", len(lines)))
        self.assertEqual(meta["language"], "zh-Hant")

        code, out, _ = run("export-finetune", OTHER, "--vault", self.vault, "--role", "me", "--split", "test")
        self.assertEqual(code, 0)
        self.assertTrue(Vault(self.vault).person_path(OTHER, "datasets", "me-test.jsonl").is_file())

    def test_export_refuses_a_git_working_tree(self):
        self.import_synthetic()
        repo = self.dir / "somerepo"
        (repo / ".git").mkdir(parents=True)
        code, _, err = run("export-finetune", OTHER, "--vault", self.vault, "--out", repo / "data" / "x.jsonl")
        self.assertEqual(code, 2)
        self.assertIn("git working tree", err)
        self.assertFalse((repo / "data").exists())
        outside = self.dir / "elsewhere" / "x.jsonl"
        code, _, _ = run("export-finetune", OTHER, "--vault", self.vault, "--out", outside)
        self.assertEqual(code, 0)
        self.assertTrue(outside.is_file())

    def test_eval_style(self):
        self.import_synthetic()
        run("export-finetune", OTHER, "--vault", self.vault, "--split", "test")
        real = Vault(self.vault).person_path(OTHER, "datasets", "them-test.jsonl")
        code, out, err = run("eval-style", OTHER, "--vault", self.vault, "--candidates", real, "--json")
        self.assertEqual((code, err), (0, ""))
        report = json.loads(out)
        self.assertEqual(report["distance_to_real"]["candidates"], 0.0)   # the real replies themselves
        self.assertIn("random real", report["distance_to_real"])

        cand = self.dir / "cand.jsonl"
        cand.write_text('{"reply": "這是一個很長很長而且完全不像對方會說的回覆內容。"}\n', encoding="utf-8")
        code, out, _ = run("eval-style", OTHER, "--vault", self.vault, "--candidates", cand)
        self.assertEqual(code, 0)
        self.assertIn("style distance", out)
        self.assert_no_chat_text(out)
        self.assertNotIn("完全不像", out)

    def test_eval_style_rejects_a_bad_candidates_file(self):
        self.import_synthetic()
        bad = self.dir / "bad.jsonl"
        bad.write_text('{"text": "no reply key"}\n', encoding="utf-8")
        code, _, err = run("eval-style", OTHER, "--vault", self.vault, "--candidates", bad)
        self.assertEqual(code, 2)
        self.assertIn('"reply"', err)

    def test_usage_error_exits(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                main([])


if __name__ == "__main__":
    unittest.main()
