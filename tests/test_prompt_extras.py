"""The date and time and the owner's note in the prompt (D40), and "Another reply" with more variety. Invented data only."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
from chatsim.app import Core
from chatsim.cli import main
from chatsim.clean import assign_seq, redact_messages
from chatsim.dataset import Person, iter_chats, load_person, person_split
from chatsim.importers.line_pc import LinePcImporter
from chatsim.llm import OllamaClient
from chatsim.prompts import LANG_OTHER, LANG_ZH_HANT, context_lines, labels, system_prompt
from chatsim.retrieve import ExamplePicker
from chatsim.settings import set_value
from chatsim.simulate import MAX_TEMPERATURE, Conversation, LiveTurn, Simulator, build_messages, run_chat
from chatsim.store import NOTE_MAX, StoreError, Vault
from samples import ME, OTHER, synthetic_line_pc
from stub_ollama import StubOllama

NOTE = "大學同學，講話很直接"          # invented


def person(note=""):
    msgs = assign_seq(redact_messages(LinePcImporter().parse(synthetic_line_pc()).messages)[0])
    meta = {"me_name": ME, "participants": [ME, OTHER]}
    if note:
        meta["note"] = note
    return Person(pid="x", meta=meta, messages=msgs)


def run(*argv, inputs=None):
    out, err = io.StringIO(), io.StringIO()
    feed = iter(inputs or [])

    def fake_input(prompt=""):
        try:
            return next(feed)
        except StopIteration:
            raise EOFError from None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("builtins.input", fake_input):
        code = main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class ContextLinesTests(unittest.TestCase):
    def test_date_time_and_note(self):
        self.assertEqual(context_lines(LANG_ZH_HANT, "2026-03-06T23:05"), "現在是 2026-03-06（星期五）23:05。")
        self.assertEqual(context_lines(LANG_OTHER, "2026-03-08T07:30"), "It is now Sunday, 2026-03-08, 07:30.")
        self.assertEqual(context_lines(LANG_ZH_HANT, note=f"  {NOTE} "), f"關於這段對話的背景：{NOTE}")
        both = context_lines(LANG_OTHER, "2026-03-06T23:05", "an old friend")
        self.assertEqual(both, "It is now Friday, 2026-03-06, 23:05.\nBackground to this chat: an old friend")
        self.assertEqual(context_lines(LANG_ZH_HANT), "")

    def test_the_lines_follow_the_system_prompt_and_come_before_the_examples(self):
        p = person(NOTE)
        examples = p.exchanges("them")[:2]
        msgs = build_messages(p, "them", [LiveTurn("me", ["在嗎"])], examples, LANG_ZH_HANT,
                              now="2026-03-06T23:05", note=p.note)
        system = msgs[0]["content"]
        base = system_prompt("them", LANG_ZH_HANT)
        self.assertTrue(system.startswith(base + "\n現在是 2026-03-06（星期五）23:05。\n關於這段對話的背景："))
        self.assertLess(system.index(NOTE), system.index("例 1"))
        plain = build_messages(p, "them", [LiveTurn("me", ["在嗎"])], [], LANG_ZH_HANT)
        self.assertEqual(plain[0]["content"], base)                  # nothing added without them


class SimulatorTimeTests(unittest.TestCase):
    def setUp(self):
        self.stub = StubOllama().__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        self.client = OllamaClient(self.stub.url, timeout=10)
        self.times = iter(["2026-03-06T23:05", "2026-03-06T23:41", "2026-03-07T08:00"])

    def sim(self, refresh, p=None, **kw):
        p = p or person()
        picker = ExamplePicker(p, p.exchanges("them"), labels(LANG_ZH_HANT))
        return Simulator(p, self.client, "stub-chat:1b", pickers={"them": picker}, examples=2, refresh=refresh,
                         time_in_prompt=True, clock=lambda: next(self.times), **kw)

    def systems(self):
        return [b["messages"][0]["content"] for b in self.stub.chat_bodies()]

    def test_without_a_gpu_the_time_is_kept_with_the_examples(self):
        conv = Conversation(self.sim("start"), "them")
        for text in ("在嗎", "晚餐吃什麼？"):
            conv.add_typed([text])
            conv.reply()
        first, second = self.systems()
        self.assertEqual(first, second)                    # the same start: Ollama reuses what it has read
        self.assertIn("23:05", first)
        conv.clear()                                       # a new conversation: a new time
        conv.add_typed(["早"])
        conv.reply()
        self.assertIn("23:41", self.systems()[-1])

    def test_with_a_gpu_the_time_is_read_for_every_message(self):
        conv = Conversation(self.sim("turn"), "them")
        for text in ("在嗎", "晚餐吃什麼？"):
            conv.add_typed([text])
            conv.reply()
        self.assertIn("23:05", self.systems()[0])
        self.assertIn("23:41", self.systems()[1])

    def test_evaluation_gives_the_time_of_the_held_out_reply(self):
        sim = self.sim("turn")
        sim.reply([LiveTurn("me", ["在嗎"])], "them", now="2026-01-05T09:01")
        self.assertIn("現在是 2026-01-05（星期一）09:01。", self.systems()[-1])
        sim.time_in_prompt = False
        sim.reply([LiveTurn("me", ["在嗎"])], "them", now="2026-01-05T09:01")
        self.assertNotIn("現在是", self.systems()[-1])

    def test_the_note_is_in_every_prompt(self):
        sim = self.sim("start", p=person(NOTE))
        sim.reply([LiveTurn("me", ["在嗎"])], "them")
        self.assertIn(f"關於這段對話的背景：{NOTE}", self.systems()[-1])

    def test_another_reply_has_a_little_more_variety(self):
        conv = Conversation(self.sim("start", temperature=0.8), "them")
        conv.add_typed(["在嗎"])
        conv.reply()
        conv.drop_last_reply()
        conv.reply(regen=True)
        temps = [b["options"]["temperature"] for b in self.stub.chat_bodies()]
        self.assertAlmostEqual(temps[0], 0.8)
        self.assertAlmostEqual(temps[1], 1.0)
        hot = Conversation(self.sim("start", temperature=1.4), "them")
        hot.add_typed(["在嗎"])
        hot.reply(regen=True)
        self.assertEqual(self.stub.chat_bodies()[-1]["options"]["temperature"], MAX_TEMPERATURE)

    def test_regen_in_the_terminal_chat(self):
        feed, out = iter(["在嗎", "/regen"]), []

        def fake_input(prompt):
            try:
                return next(feed)
            except StopIteration:
                raise EOFError from None
        run_chat(self.sim("start", temperature=0.8), "them", input_fn=fake_input, print_fn=out.append)
        temps = [b["options"]["temperature"] for b in self.stub.chat_bodies()]
        self.assertEqual(len(temps), 2)
        self.assertAlmostEqual(temps[1], 1.0)


class NoteAndDatasetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.vault = Vault(self.dir / "vault")
        self.export = self.dir / "chat.txt"
        self.export.write_text(synthetic_line_pc(), encoding="utf-8")
        self.assertEqual(run("import", self.export, "--me", ME, "--vault", self.vault.root)[0], 0)

    def test_set_show_and_clear_a_note(self):
        code, out, _ = run("note", OTHER, "--vault", self.vault.root)
        self.assertIn("no note", out)
        code, out, _ = run("note", OTHER, f"  {NOTE}  ", "--vault", self.vault.root)
        self.assertEqual(code, 0)
        self.assertIn(f"note saved for {OTHER} ({len(NOTE)} characters)", out)
        self.assertEqual(run("note", OTHER, "--vault", self.vault.root)[1].strip(), NOTE)
        self.assertEqual(load_person(self.vault, OTHER).note, NOTE)
        run("import", self.export, "--me", ME, "--vault", self.vault.root)          # a later import keeps it
        self.assertEqual(load_person(self.vault, OTHER).note, NOTE)
        code, out, _ = run("note", OTHER, "--clear", "--vault", self.vault.root)
        self.assertIn("note removed", out)
        self.assertNotIn("note", self.vault.load_meta(OTHER))
        with self.assertRaises(StoreError):
            self.vault.set_note(OTHER, "長" * (NOTE_MAX + 1))
        code, _, err = run("note", "nobody", "x", "--vault", self.vault.root)
        self.assertEqual(code, 2)
        self.assertIn("No saved person", err)

    def test_datasets_carry_the_same_lines_as_the_runtime(self):
        self.vault.set_note(OTHER, NOTE)
        code, out, err = run("export-finetune", OTHER, "--vault", self.vault.root)
        self.assertEqual((code, err), (0, ""), out)
        path = self.vault.person_path(OTHER, "datasets", "them-train.jsonl")
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        p = load_person(self.vault, OTHER)
        train = p.exchanges("them")[:len(records)]
        for record, ex in zip(records, train):
            system = record["messages"][0]["content"]
            self.assertEqual(system, system_prompt("them", LANG_ZH_HANT) + "\n"
                             + context_lines(LANG_ZH_HANT, ex.reply.start, NOTE))   # each reply's own time
        meta = json.loads(path.with_name("them-train.meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["prompt"], {"time": True, "note": True})
        set_value(self.vault.root, "time_in_prompt", "false")
        self.vault.set_note(OTHER, "")
        run("export-finetune", OTHER, "--vault", self.vault.root)
        first = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(first["messages"][0]["content"], system_prompt("them", LANG_ZH_HANT))
        meta = json.loads(path.with_name("them-train.meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["prompt"], {"time": False, "note": False})

    def test_iter_chats_without_a_person_is_unchanged(self):
        p = load_person(self.vault, OTHER)
        record = next(iter_chats(p.exchanges("them"), OTHER, "them", LANG_ZH_HANT))
        self.assertEqual(record["messages"][0]["content"], system_prompt("them", LANG_ZH_HANT))

    def test_evaluation_and_the_window_logic(self):
        with StubOllama() as stub:
            for key, value in (("ollama_url", stub.url), ("chat_model", "stub-chat:1b"),
                               ("embedding_model", "stub-embed:1b"), ("examples", "2")):
                set_value(self.vault.root, key, value)
            code, out, _ = run("eval-generate", OTHER, "--limit", "2", "--vault", self.vault.root)
            self.assertEqual(code, 0, out)
            _, test, _ = person_split(load_person(self.vault, OTHER), "them")
            held_out = {context_lines(LANG_ZH_HANT, ex.reply.start) for ex in test}
            systems = [b["messages"][0]["content"] for b in stub.chat_bodies()]
            self.assertEqual(len(systems), 2)
            for system in systems:                                       # the held-out reply's time, not today's
                self.assertEqual(sum(line in held_out for line in system.split("\n")), 1, system)
            core = Core(self.vault, hardware={"os": "Windows", "ram_gb": 16, "gpus": [], "max_vram_gb": 0.0})
            conv, _, p = core.open_conversation(OTHER)
            self.assertEqual(core.note(OTHER), "")
            self.assertEqual(core.set_note(OTHER, NOTE, p), NOTE)        # the open conversation gets it at once
            conv.add_typed(["在嗎"])
            conv.reply()
            self.assertIn(NOTE, stub.chat_bodies()[-1]["messages"][0]["content"])
            self.assertEqual(self.vault.load_meta(OTHER)["note"], NOTE)


if __name__ == "__main__":
    unittest.main()
