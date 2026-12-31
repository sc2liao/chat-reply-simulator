"""CLI tests for the commands that talk to Ollama (P3/P4), against the stub server."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
from chatsim.cli import main
from chatsim.runtime import uses_index
from chatsim.store import Vault
from samples import ME, ME_LINES, OTHER, THEM_LINES, synthetic_line_pc
from stub_ollama import StubOllama


def run(*argv, inputs=None):
    out, err = io.StringIO(), io.StringIO()
    feed = iter(inputs or [])

    def fake_input(prompt=""):
        out.write(prompt)
        try:
            return next(feed)
        except StopIteration:
            raise EOFError from None

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("builtins.input", fake_input):
        code = main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class RuntimeCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.vault = self.dir / "vault"
        self.stub = StubOllama().__enter__()
        export = self.dir / "synthetic.txt"
        export.write_text(synthetic_line_pc(), encoding="utf-8")
        code, out, err = run("import", export, "--me", ME, "--vault", self.vault)
        self.assertEqual((code, err), (0, ""), out)
        for key, value in (("ollama_url", self.stub.url), ("chat_model", "stub-chat:1b"),
                           ("embedding_model", "stub-embed:1b"), ("examples", "3")):
            code, _, err = run("settings", key, value, "--vault", self.vault)
            self.assertEqual((code, err), (0, ""))

    def tearDown(self):
        self.stub.__exit__(None, None, None)
        self.tmp.cleanup()

    def v(self, *argv, **kw):
        return run(*argv, "--vault", self.vault, **kw)

    def assert_no_chat_text(self, text):
        for line in ME_LINES + THEM_LINES:
            self.assertNotIn(line, text)

    def test_settings_show_set_unset(self):
        code, out, _ = self.v("settings")
        self.assertEqual(code, 0)
        self.assertIn("chat_model", out)
        self.assertIn("set on this PC", out)
        code, out, _ = self.v("settings", "temperature", "0.5")
        self.assertIn("0.5", out)
        code, out, _ = self.v("settings", "temperature", "--unset")
        self.assertIn("default", out)
        code, _, err = self.v("settings", "ollama_url", "http://10.0.0.5:11434")
        self.assertEqual(code, 2)
        self.assertIn("allow_remote_ollama", err)

    def test_doctor(self):
        code, out, _ = self.v("doctor")
        self.assertEqual(code, 0, out)
        self.assertIn("ollama: answers", out)
        self.assertIn("model chat: stub-chat:1b - installed", out)
        self.assertIn(f"person {OTHER}:", out)
        self.assertIn("no embedding index", out)
        self.v("settings", "embedding_model", "qwen3-embedding:0.6b")
        code, out, _ = self.v("doctor")
        self.assertEqual(code, 1)
        self.assertIn("ollama pull qwen3-embedding:0.6b", out)
        self.assertEqual([p for p, _ in self.stub.requests if p.startswith("/api/pull")], [])   # never pulls

    def test_doctor_when_ollama_is_down(self):
        self.stub.__exit__(None, None, None)
        self.v("settings", "timeout_s", "5")
        code, out, _ = self.v("doctor")
        self.assertEqual(code, 1)
        self.assertIn("does not answer", out)
        self.stub = StubOllama().__enter__()          # for tearDown

    def test_chat_with_word_overlap_examples(self):
        code, out, err = self.v("chat", OTHER, "--timing", inputs=["晚餐要吃什麼？", "/quit"])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("found by word overlap", out)
        self.assertIn("the model is loaded in the background while you type", out)     # setting preload (D38)
        self.assertIn("them> 好啊～", out)
        self.assertIn("prompt 42 tokens", out)
        system = self.stub.chat_bodies()[-1]["messages"][0]["content"]
        self.assertEqual(system.count("\n\n例 "), 3)

    def test_index_then_chat_uses_embeddings(self):
        code, out, err = self.v("index", OTHER)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("with stub-embed:1b", out)
        self.assert_no_chat_text(out)
        code, out, _ = self.v("index", OTHER)
        self.assertIn("0 added", out)
        code, out, _ = self.v("chat", OTHER, inputs=["在嗎"])
        self.assertIn("found by embedding search (stub-embed:1b)", out)
        code, out, _ = self.v("chat", OTHER, "--retrieval", "none", inputs=["在嗎"])
        self.assertIn("no examples", out)
        self.assertNotIn("例 1", self.stub.chat_bodies()[-1]["messages"][0]["content"])

    def test_resource_settings_reach_ollama(self):
        self.v("settings", "cpu_threads", "2")
        self.v("settings", "keep_alive", "0")
        code, out, err = self.v("index", OTHER)
        self.assertEqual((code, err), (0, ""), out)
        self.v("chat", OTHER, inputs=["在嗎"])
        embeds = [b for p, b in self.stub.requests if p == "/api/embed"]
        self.assertTrue(embeds)
        self.assertTrue(all(b["options"] == {"num_thread": 2} and b["keep_alive"] == 0 for b in embeds))
        chat = self.stub.chat_bodies()[-1]
        self.assertEqual((chat["options"]["num_thread"], chat["keep_alive"]), (2, 0))
        self.v("settings", "cpu_threads", "--unset")
        self.v("settings", "keep_alive", "--unset")
        self.v("chat", OTHER, inputs=["在嗎"])
        chat = self.stub.chat_bodies()[-1]
        self.assertNotIn("num_thread", chat["options"])
        self.assertEqual(chat["keep_alive"], "10m")

    def test_only_the_index_note_counts_as_search_by_meaning(self):
        code, out, _ = self.v("chat", OTHER, inputs=["/quit"])
        note = next(line.strip() for line in out.splitlines() if "found by word overlap" in line)
        self.assertIn("no embedding index yet", note)              # names the index, but the search is word overlap
        self.assertFalse(uses_index(note))
        self.assertTrue(uses_index("them: examples found by embedding search (stub-embed:1b)"))

    def test_embedding_retrieval_needs_an_index(self):
        code, _, err = self.v("chat", OTHER, "--retrieval", "embedding", inputs=["在嗎"])
        self.assertEqual(code, 2)
        self.assertIn("no embedding index", err)

    def test_index_needs_the_embedding_model(self):
        self.v("settings", "embedding_model", "qwen3-embedding:0.6b")
        code, _, err = self.v("index", OTHER)
        self.assertEqual(code, 2)
        self.assertIn("ollama pull qwen3-embedding:0.6b", err)

    def test_eval_generate_then_eval_style(self):
        code, out, err = self.v("eval-generate", OTHER, "--limit", "3")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("generated 3/3", out)
        self.assertIn("only replies before the test period", out)
        self.assert_no_chat_text(out)
        evals = Vault(self.vault).person_path(OTHER, "evals")
        cands = sorted(evals.glob("candidates-them-*.jsonl"))
        self.assertEqual(len(cands), 1)
        rows = [json.loads(x) for x in cands[0].read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["reply"] for r in rows], ["好啊～\n你呢？"] * 3)
        meta = json.loads(cands[0].with_name(cands[0].name[:-len(".jsonl")] + ".meta.json").read_text(encoding="utf-8"))
        self.assertEqual((meta["model"], meta["generated"]), ("stub-chat:1b", 3))
        code, out, _ = self.v("eval-style", OTHER, "--candidates", cands[0])
        self.assertEqual(code, 0)
        self.assertIn("style distance", out)

    def test_eval_examples_come_only_from_before_the_test_period(self):
        import chatsim.runtime as runtime
        pickers = []
        original = runtime.picker_factory

        def spy(*args, **kwargs):
            factory = original(*args, **kwargs)

            def wrapped(role):
                pickers.append(factory(role))
                return pickers[-1]
            return wrapped
        with mock.patch.object(runtime, "picker_factory", spy):
            code, out, _ = self.v("eval-generate", OTHER, "--limit", "2", "--test-fraction", "0.5")
        self.assertEqual(code, 0, out)
        meta_file = next(Vault(self.vault).person_path(OTHER, "evals").glob("*.meta.json"))
        cutoff = json.loads(meta_file.read_text(encoding="utf-8"))["test_period_from"]
        self.assertTrue(cutoff)
        self.assertEqual(len(pickers), 1)
        self.assertGreater(len(pickers[0].exchanges), 5)
        self.assertTrue(all(e.reply.start < cutoff for e in pickers[0].exchanges))

    def test_blind_test(self):
        answers = ["a", "b", "s", "q"]
        code, out, _ = self.v("blind-test", OTHER, "--rounds", "4", "--seed", "1", inputs=answers)
        self.assertEqual(code, 0)
        self.assertIn("round 1/4", out)
        self.assertIn("you found the real reply in", out)
        path = Vault(self.vault).person_path(OTHER, "evals", "blind-tests.jsonl")
        record = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(record["rounds"], 2)                       # a and b answered, s skipped, q quit
        self.assertEqual(set(record), {"at", "role", "model", "retrieval", "examples", "rounds", "correct"})


if __name__ == "__main__":
    unittest.main()
