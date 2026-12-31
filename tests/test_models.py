"""Model management (D34): the Ollama client's model calls, the model list and /model while chatting (stub Ollama)."""
import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
from chatsim import hw
from chatsim.catalog import (
    NOTE_BETTER,
    NOTE_DEFAULT,
    NOTE_FASTER,
    NOTE_SEARCH,
    NOTE_SEARCH_ALT,
    NOTE_TOO_BIG,
    catalog,
    guess_kind,
)
from chatsim.clean import assign_seq, redact_messages
from chatsim.dataset import Person
from chatsim.importers.line_pc import LinePcImporter
from chatsim.llm import OllamaClient, OllamaError
from chatsim.runtime import resolve
from chatsim.settings import set_value
from chatsim.simulate import HELP, Simulator, model_command, run_chat
from chatsim.store import Vault
from samples import ME, OTHER, synthetic_line_pc
from stub_ollama import StubOllama

GB = 1_000_000_000
HARDWARE = {"os": "Windows", "ram_gb": 15.7, "gpus": [], "max_vram_gb": 0.0}       # tier m


def person():
    msgs = assign_seq(redact_messages(LinePcImporter().parse(synthetic_line_pc()).messages)[0])
    return Person(pid="x", meta={"me_name": ME, "participants": [ME, OTHER]}, messages=msgs)


class ClientModelTests(unittest.TestCase):
    def setUp(self):
        self.stub = StubOllama(sizes={"stub-chat:1b": 1_300_000_000}).__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        self.client = OllamaClient(self.stub.url, timeout=10)

    def test_details_loaded_and_unload(self):
        self.assertEqual(self.client.model_details(), [{"name": "stub-chat:1b", "size": 1_300_000_000},
                                                       {"name": "stub-embed:1b"}])
        self.assertEqual(self.client.loaded_models(), [])
        self.client.chat("stub-chat:1b", [{"role": "user", "content": "嗨"}])
        self.assertEqual(self.client.loaded_models(), ["stub-chat:1b"])
        self.client.unload("stub-chat:1b")
        self.assertEqual(self.client.loaded_models(), [])
        self.assertEqual(self.stub.unloaded, ["stub-chat:1b"])
        self.assertIn(("/api/generate", {"model": "stub-chat:1b", "keep_alive": 0}), self.stub.requests)

    def test_pull_reports_progress(self):
        seen = []
        self.client.pull("new-model:2b", lambda status, done, total: seen.append((status, done, total)))
        self.assertIn("new-model:2b", self.client.list_models())
        self.assertEqual(seen[0][0], "pulling manifest")
        self.assertEqual(seen[-1][0], "success")
        self.assertIn(("pulling abc", 1500, 3000), seen)
        self.assertIn(("/api/pull", {"model": "new-model:2b", "stream": True}), self.stub.requests)

    def test_pull_failure_and_cut_download(self):
        self.stub.fail_pull = "pull model manifest: file does not exist"
        with self.assertRaises(OllamaError) as cm:
            self.client.pull("nope:1b")
        self.assertIn("nope:1b", str(cm.exception))
        self.assertIn("file does not exist", str(cm.exception))
        self.stub.fail_pull, self.stub.cut_pull = None, True
        with self.assertRaises(OllamaError) as cm:
            self.client.pull("cut:1b")
        self.assertIn("stopped before it was complete", str(cm.exception))
        self.assertNotIn("cut:1b", self.client.list_models())

    def test_delete(self):
        self.client.delete("stub-chat:1b")
        self.assertEqual(self.client.list_models(), ["stub-embed:1b"])
        self.assertIn(("/api/delete", {"model": "stub-chat:1b"}), self.stub.requests)
        with self.assertRaises(OllamaError) as cm:
            self.client.delete("stub-chat:1b")
        self.assertNotIn("ollama pull", str(cm.exception))          # no download hint for a removal


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = Vault(Path(self.tmp.name) / "vault")
        self.stub = StubOllama(models=("qwen3:8b", "qwen2.5:7b", "qwen3-embedding:0.6b"),
                               embed_models=("qwen3-embedding:0.6b",),
                               sizes={"qwen3:8b": int(5.2 * GB), "qwen2.5:7b": int(4.7 * GB),
                                      "qwen3-embedding:0.6b": int(0.64 * GB)}).__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        set_value(self.vault.root, "ollama_url", self.stub.url)
        self.tiers = hw.load_tiers()

    def entries(self, hardware=HARDWARE, **kw):
        rt = resolve(self.vault, hardware=hardware, tiers=self.tiers)
        listed = catalog(rt.client, rt, self.tiers, **kw)
        return {e.tag: e for e in listed}, [e.tag for e in listed]

    def test_installed_and_suggested_models(self):
        by_tag, order = self.entries()
        self.assertEqual(order, ["qwen3:30b", "qwen3:14b", "qwen3:8b", "qwen2.5:7b", "qwen3:4b", "qwen3:1.7b",
                                 "bge-m3", "qwen3-embedding:0.6b"])
        e = by_tag["qwen3:8b"]
        self.assertEqual((e.kind, e.installed, e.size_gb, e.tier, e.fits, e.default, e.current, e.note),
                         ("chat", True, 5.2, "m", True, True, True, NOTE_DEFAULT))
        e = by_tag["qwen2.5:7b"]
        self.assertEqual((e.installed, e.tier, e.fits, e.default, e.note), (True, "", None, False, NOTE_FASTER))
        e = by_tag["qwen3:14b"]
        self.assertEqual((e.installed, e.size_gb, e.fits, e.note), (False, 9.3, False, NOTE_TOO_BIG))
        e = by_tag["qwen3:4b"]
        self.assertEqual((e.installed, e.size_gb, e.fits, e.note), (False, 2.5, True, NOTE_FASTER))
        e = by_tag["qwen3-embedding:0.6b"]
        self.assertEqual((e.kind, e.installed, e.default, e.note), ("embedding", True, True, NOTE_SEARCH))
        e = by_tag["bge-m3"]
        self.assertEqual((e.kind, e.installed, e.size_gb, e.note), ("embedding", False, 1.2, NOTE_SEARCH_ALT))

    def test_default_and_current_follow_settings_and_the_switch(self):
        set_value(self.vault.root, "chat_model", "qwen2.5:7b")
        by_tag, _ = self.entries(current="qwen3:8b")
        self.assertEqual((by_tag["qwen2.5:7b"].default, by_tag["qwen2.5:7b"].current, by_tag["qwen2.5:7b"].note),
                         (True, False, NOTE_DEFAULT))
        self.assertEqual((by_tag["qwen3:8b"].default, by_tag["qwen3:8b"].current, by_tag["qwen3:8b"].note),
                         (False, True, NOTE_BETTER))

    def test_a_bigger_pc_fits_bigger_models(self):
        gpu = {"os": "Windows", "ram_gb": 64.0, "gpus": [{"name": "GPU", "vram_gb": 24.0}], "max_vram_gb": 24.0}
        by_tag, _ = self.entries(hardware=gpu)
        self.assertTrue(all(by_tag[t].fits for t in ("qwen3:30b", "qwen3:14b", "qwen3:8b", "qwen3:4b")))

    def test_guess_kind(self):
        client = OllamaClient(self.stub.url, timeout=10)
        self.assertEqual(guess_kind(client, "qwen3:8b"), "chat")
        self.assertEqual(guess_kind(client, "qwen3-embedding:0.6b"), "embedding")

        class OldOllama:                                  # /api/show without capabilities, or an error
            def capabilities(self, tag):
                raise OllamaError("old")
        self.assertEqual(guess_kind(OldOllama(), "nomic-embed-text"), "embedding")
        self.assertEqual(guess_kind(OldOllama(), "bge-m3"), "embedding")
        self.assertEqual(guess_kind(OldOllama(), "llama3:8b"), "chat")


class ChatModelCommandTests(unittest.TestCase):
    def setUp(self):
        self.stub = StubOllama().__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        self.client = OllamaClient(self.stub.url, timeout=10)
        self.sim = Simulator(person(), self.client, "stub-chat:1b", examples=3)

    def test_model_shows_lists_and_switches(self):
        self.assertIn("model: stub-chat:1b", model_command(self.sim, "/model", ""))
        self.assertEqual(model_command(self.sim, "/models", ""),
                         "installed chat models: stub-chat:1b (in use). /model TAG switches")
        text = model_command(self.sim, "/model", "qwen3:4b")
        self.assertIn("ollama pull qwen3:4b", text)
        self.assertEqual(self.sim.model, "stub-chat:1b")                  # not installed: unchanged
        self.stub.models.append("stub-two:1b")
        self.assertIn("from the next reply on", model_command(self.sim, "/model", "stub-two:1b"))
        self.assertEqual(self.sim.model, "stub-two:1b")

    def test_examples(self):
        self.assertIn("examples: 3 per reply", model_command(self.sim, "/examples", ""))
        for bad in ("many", "31", "-1"):
            self.assertEqual(model_command(self.sim, "/examples", bad), "use /examples N with N from 0 to 30")
        model_command(self.sim, "/examples", "5")
        self.assertEqual(self.sim.examples, 5)

    def test_errors_are_shown(self):
        class DownClient:
            def list_models(self):
                raise OllamaError("Ollama does not answer.")
            has_model = list_models
        sim = Simulator(person(), DownClient(), "stub-chat:1b", examples=0)
        self.assertEqual(model_command(sim, "/models", ""), "error: Ollama does not answer.")

    def test_the_chat_loop_switches_the_model(self):
        self.stub.models.append("stub-two:1b")
        feed, out = iter(["在嗎", "/model stub-two:1b", "還在嗎"]), []

        def fake_input(prompt):
            try:
                return next(feed)
            except StopIteration:
                raise EOFError from None
        self.assertEqual(run_chat(self.sim, "them", input_fn=fake_input, print_fn=out.append), 0)
        self.assertEqual([b["model"] for b in self.stub.chat_bodies()], ["stub-chat:1b", "stub-two:1b"])
        self.assertTrue(any(o.startswith("model: stub-two:1b from the next reply on") for o in out))
        self.assertEqual(self.stub.unloaded, ["stub-chat:1b"])             # the old model's memory is freed
        self.assertIn("/model", HELP)
        self.assertIn("/examples", HELP)


if __name__ == "__main__":
    unittest.main()
