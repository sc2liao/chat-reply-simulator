"""Ask the chat (P8-5, D42) and the busiest hours, with the stub Ollama and invented chats only."""
import contextlib
import io
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
from chatsim.ask import ask, find_parts
from chatsim.cli import main
from chatsim.dataset import load_person
from chatsim.importing import prepare_import, save_import
from chatsim.runtime import SetupError, resolve
from chatsim.settings import set_value
from chatsim.stats import compute_stats, format_stats
from chatsim.store import Vault
from samples import ME, OTHER, synthetic_line_pc, synthetic_line_pc_group
from stub_ollama import StubOllama

# Invented facts on invented days, after twelve invented evenings (2026-03-02 .. 03-13): a trip to Tainan is planned
# on Friday 2026-03-20 and talked about again on Monday 2026-03-23.
TRIP = (
    "2026.03.20 Friday\n"
    f"21:00 {ME} 週六要不要去台南玩？\n"
    f"21:01 {OTHER} 好啊～我想吃牛肉湯\n"
    f"21:03 {ME} 那我們搭早上八點的高鐵\n"
    f"21:04 {OTHER} 好，我來訂車票\n"
    "2026.03.23 Monday\n"
    f"19:30 {ME} 台南的牛肉湯真的好好吃\n"
    f"19:31 {OTHER} 下次再去！\n"
)
QUESTION = "我們什麼時候去台南？"
ANSWER = "2026-03-20 那天約好週六去台南。"


def run(*argv, stdin=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        if stdin is None:
            code = main([str(a) for a in argv])
        else:
            with mock.patch("sys.stdin", io.StringIO(stdin)):
                code = main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class AskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.stub = StubOllama(reply=ANSWER, dim=256)
        self.stub.__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        self.vault = Vault(self.dir / "vault")
        for key, value in (("ollama_url", self.stub.url), ("chat_model", "stub-chat:1b"),
                           ("embedding_model", "stub-embed:1b")):
            set_value(self.vault.root, key, value)
        export = self.dir / "chat.txt"
        export.write_text(synthetic_line_pc(days=12, start=date(2026, 3, 2)) + TRIP, encoding="utf-8")
        save_import(self.vault, prepare_import(self.vault, export, ME))
        self.person = load_person(self.vault, OTHER)
        self.rt = resolve(self.vault)

    def part_days(self, parts):
        return [p.first[:10] for p in parts]

    def test_without_an_index_shared_words_find_the_trip(self):
        parts, how, note = find_parts(self.vault, self.person, QUESTION, self.rt)
        self.assertEqual(how, "lexical")
        self.assertIn("no embedding index yet", note)
        self.assertIn("2026-03-20", self.part_days(parts))
        self.assertLessEqual(len(parts), 3)
        self.assertEqual(self.part_days(parts), sorted(self.part_days(parts)))         # in time order

    def test_the_answer_comes_from_the_parts_and_names_their_dates(self):
        answer = ask(self.vault, self.person, QUESTION, self.rt)
        self.assertEqual(answer.text, ANSWER)
        body = self.stub.chat_bodies()[-1]
        system, user = body["messages"][0]["content"], body["messages"][1]["content"]
        self.assertIn(f"使用者（{ME}）和{OTHER}的聊天", system)
        self.assertIn("[1] ", user)
        self.assertIn("2026-03-20（星期五）21:00 到 21:04", user)
        self.assertIn(f"{ME}：週六要不要去台南玩？", user)                            # real names, for the owner
        self.assertTrue(user.endswith("問題：" + QUESTION))
        self.assertEqual((body["options"]["temperature"], body["options"]["num_predict"]), (0.3, 400))
        self.assertEqual(answer.texts[0].split("\n", 1)[0][:4], "[1] ")

    def test_parts_are_widened_but_never_overlap(self):
        parts, _, _ = find_parts(self.vault, self.person, QUESTION, self.rt, k=5)
        for a in parts:
            self.assertLessEqual(a.end - a.start, 9)
            for b in parts:
                if a is not b and a.session == b.session:
                    self.assertTrue(a.end <= b.start or b.end <= a.start)

    def test_nothing_in_common_means_no_model_call(self):
        answer = ask(self.vault, self.person, "xyzzy", self.rt, search="lexical")
        self.assertEqual((answer.parts, answer.text), ([], "聊天記錄裡找不到和這個問題有關的對話。"))
        self.assertEqual(self.stub.chat_bodies(), [])

    def test_with_the_index_it_searches_by_meaning(self):
        code, _, err = run("index", OTHER, "--vault", self.vault.root)
        self.assertEqual(code, 0, err)
        embeds_before = sum(1 for p, _ in self.stub.requests if p == "/api/embed")
        parts, how, note = find_parts(self.vault, self.person, QUESTION, self.rt)
        self.assertEqual(how, "embedding")
        self.assertIn("searched by meaning", note)
        self.assertIn("2026-03-20", self.part_days(parts))
        embeds = [b for p, b in self.stub.requests if p == "/api/embed"][embeds_before:]
        self.assertEqual([b["input"] for b in embeds], [[QUESTION]])                  # only the question is embedded

    def test_search_by_meaning_without_an_index_is_refused(self):
        with self.assertRaises(SetupError):
            find_parts(self.vault, self.person, QUESTION, self.rt, search="embedding")
        with self.assertRaises(SetupError):
            ask(self.vault, self.person, "   ", self.rt)

    def test_a_group_chat_names_the_group_and_its_members(self):
        export = self.dir / "group.txt"
        export.write_text(synthetic_line_pc_group(), encoding="utf-8")
        save_import(self.vault, prepare_import(self.vault, export, ME, person="weekend", group=True))
        group = load_person(self.vault, "weekend")
        answer = ask(self.vault, group, "誰要買飲料？", self.rt)
        user = self.stub.chat_bodies()[-1]["messages"][1]["content"]
        self.assertIn("群組「weekend」", self.stub.chat_bodies()[-1]["messages"][0]["content"])
        self.assertIn("阿美：誰要買飲料？", user)
        self.assertTrue(answer.parts)

    def test_cli_one_question_and_a_loop(self):
        code, out, err = run("ask", OTHER, QUESTION, "--show", "--vault", self.vault.root)
        self.assertEqual(code, 0, err)
        self.assertIn("answer: " + ANSWER, out)
        self.assertIn("from: [1] ", out)
        self.assertIn("2026-03-20（星期五）21:00 到 21:04", out)
        self.assertIn(f"{OTHER}：好，我來訂車票", out)                                  # --show prints the parts
        code, out, err = run("ask", OTHER, "--vault", self.vault.root, stdin=QUESTION + "\n台南\n/quit\n")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.count("answer: " + ANSWER), 2)
        self.assertNotIn(f"{OTHER}：好，我來訂車票", out)                               # parts only with --show
        code, _, err = run("ask", OTHER, QUESTION, "--parts", "0", "--vault", self.vault.root)
        self.assertNotEqual(code, 0)


class BusiestHourTests(unittest.TestCase):
    def test_messages_per_hour_and_the_busiest_three(self):
        export = synthetic_line_pc(days=12, start=date(2026, 3, 2)) + TRIP
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chat.txt"
            path.write_text(export, encoding="utf-8")
            vault = Vault(Path(tmp) / "vault")
            save_import(vault, prepare_import(vault, path, ME))
            person = load_person(vault, OTHER)
        stats = compute_stats(person.messages, ME, OTHER)
        self.assertEqual(sum(stats["per_hour"].values()), stats["messages"])
        self.assertEqual(set(stats["per_hour"]), {"19", "20", "21"})
        line = next(x for x in format_stats(stats).split("\n") if x.startswith("busiest hours: "))
        self.assertTrue(line.startswith("busiest hours: 20:00-20:59 "))


if __name__ == "__main__":
    unittest.main()
