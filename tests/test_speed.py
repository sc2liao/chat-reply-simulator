"""Speed (D38, D39): the model warm-up, the index build that keeps its work, the shared sessions. Invented data only."""
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import _path  # noqa: F401
from chatsim.clean import assign_seq, redact_messages
from chatsim.dataset import Person
from chatsim.importers.line_pc import LinePcImporter
from chatsim.index import EmbeddingIndex, EmbeddingSearch, context_text, exchange_id
from chatsim.llm import OllamaClient
from chatsim.models import Message
from chatsim.prompts import labels
from chatsim.retrieve import ExamplePicker
from chatsim.simulate import LiveTurn, Simulator, model_command
from samples import ME, OTHER, synthetic_line_pc
from stub_ollama import StubOllama, free_port_url

LAB = labels("zh-Hant")


def person():
    msgs = assign_seq(redact_messages(LinePcImporter().parse(synthetic_line_pc()).messages)[0])
    return Person(pid="x", meta={"me_name": ME, "participants": [ME, OTHER]}, messages=msgs)


def wait_for(condition, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


class WarmUpTests(unittest.TestCase):
    def setUp(self):
        self.stub = StubOllama(models=("stub-chat:1b", "stub-embed:1b", "stub-two:1b")).__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        self.client = OllamaClient(self.stub.url, timeout=10)
        self.p = person()

    def sim(self, **kw):
        args = dict(examples=0, keep_alive="10m", preload=True)
        args.update(kw)
        return Simulator(self.p, self.client, "stub-chat:1b", **args)

    def test_warm_up_loads_the_chat_model_with_the_reply_options(self):
        picker = ExamplePicker(self.p, self.p.exchanges("them"), LAB)
        sim = self.sim(cpu_threads=3, examples=3, pickers={"them": picker})
        self.assertTrue(sim.warm_up("them"))
        self.assertEqual(self.stub.loaded, ["stub-chat:1b"])
        (warm,) = self.stub.warmup_bodies()
        self.assertEqual(warm["options"]["num_thread"], 3)       # another num_thread would load the model again
        self.assertEqual(warm["options"]["num_predict"], 1)
        self.assertEqual(warm["keep_alive"], "10m")
        sim.reply([LiveTurn("me", ["在嗎"])], "them")
        system = self.stub.chat_bodies()[-1]["messages"][0]["content"]
        # The first reply's prompt starts with what the warm-up read, so Ollama can reuse that part.
        self.assertTrue(system.startswith(warm["messages"][0]["content"]))
        self.assertIn("例 1", system)
        self.assertTrue(sim.warm_up("them"))                      # already in memory: nothing is sent again
        self.assertEqual(len(self.stub.warmup_bodies()), 1)

    def test_no_warm_up_when_the_memory_is_freed_at_once_or_preload_is_off(self):
        self.assertFalse(self.sim(keep_alive=0).warm_up())
        self.assertIsNone(self.sim(keep_alive=0).start_warm_up())
        self.assertIsNone(self.sim(preload=False).start_warm_up())
        self.assertEqual(self.stub.requests, [])

    def test_start_warm_up_runs_in_the_background_with_the_role_prompt(self):
        seen = []
        thread = self.sim().start_warm_up("me", done=seen.append)
        thread.join(10)
        self.assertEqual(seen, [True])
        self.assertEqual(self.stub.loaded, ["stub-chat:1b"])
        self.assertIn("扮演「我」", self.stub.warmup_bodies()[0]["messages"][0]["content"])   # suggest-my-reply prompt

    def test_a_reply_waits_for_the_warm_up(self):
        sim = self.sim()
        gate = threading.Event()
        real_load = sim._load
        sim._load = lambda role: gate.wait(10) and real_load(role)       # a model that takes a while to load
        sim.start_warm_up("them")
        out = []
        reply = threading.Thread(target=lambda: out.append(sim.reply([LiveTurn("me", ["在嗎"])], "them")))
        reply.start()
        time.sleep(0.3)
        self.assertEqual(self.stub.chat_bodies(), [])                        # still waiting for the load
        gate.set()
        reply.join(10)
        self.assertEqual(out[0][0], ["好啊～", "你呢？"])
        self.assertEqual(len(self.stub.warmup_bodies()), 1)                  # loaded once, by the warm-up

    def test_a_second_warm_up_never_blocks_the_caller(self):
        sim = self.sim()
        gate = threading.Event()
        real_load = sim._load
        sim._load = lambda role: gate.wait(10) and real_load(role)
        first = sim.start_warm_up("them")
        start = time.monotonic()
        second = sim.start_warm_up("them")                  # e.g. the window switched the model meanwhile
        self.assertLess(time.monotonic() - start, 1.0)
        gate.set()
        first.join(10)
        second.join(10)
        self.assertEqual(len(self.stub.warmup_bodies()), 1)  # the second found the model in memory

    def test_the_embedding_model_is_loaded_first(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        index = EmbeddingIndex(Path(tmp.name) / "index.sqlite")
        index.build(self.p, self.client, "stub-embed:1b", ["them"], LAB)
        self.stub.loaded.clear()
        self.stub.requests.clear()
        picker = ExamplePicker(self.p, self.p.exchanges("them"), LAB, name="embedding", scorer_factory=lambda ex, texts:
                               EmbeddingSearch(index, self.client, "stub-embed:1b", "them", ex, texts))
        sim = self.sim(examples=3, pickers={"them": picker})
        self.assertTrue(sim.warm_up("them"))
        self.assertEqual([p for p, _ in self.stub.requests if p != "/api/ps"], ["/api/embed", "/api/chat"])
        self.assertEqual(self.stub.loaded, ["stub-embed:1b", "stub-chat:1b"])

    def test_warm_up_never_raises(self):
        down = Simulator(self.p, OllamaClient(free_port_url(), timeout=2), "stub-chat:1b", examples=0, preload=True)
        self.assertFalse(down.warm_up())
        self.stub.fail_chat = (500, "model runner crashed")
        self.assertFalse(self.sim().warm_up())
        self.stub.loaded.clear()                       # the stub counts even a failed request as loading the model
        seen = []
        self.sim().start_warm_up(done=seen.append).join(10)
        self.assertEqual(seen, [False])

    def test_switching_the_model_in_the_chat_loads_the_new_one(self):
        sim = self.sim()
        self.assertTrue(sim.warm_up())
        text = model_command(sim, "/model", "stub-two:1b", "them")
        self.assertTrue(text.startswith("model: stub-two:1b from the next reply on"))
        self.assertTrue(wait_for(lambda: "stub-two:1b" in self.stub.loaded))
        self.assertEqual([b["model"] for b in self.stub.warmup_bodies()], ["stub-chat:1b", "stub-two:1b"])
        self.assertEqual(self.stub.unloaded, ["stub-chat:1b"])          # the old one's memory is freed


class IndexKeepsItsWorkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.stub = StubOllama().__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        self.client = OllamaClient(self.stub.url, timeout=10)
        self.p = person()

    def build(self, name, **kw):
        return EmbeddingIndex(Path(self.tmp.name) / name).build(self.p, self.client, "stub-embed:1b", ["them", "me"],
                                                                 LAB, **kw)

    def ids(self, role):
        return {exchange_id(role, context_text(e, self.p, LAB, 2), e) for e in self.p.exchanges(role)}

    def test_a_stopped_build_keeps_its_batches_and_the_next_one_goes_on(self):
        class Stopped(Exception):
            pass

        def stop(done, total):                        # e.g. the window was closed after the first batch
            raise Stopped
        with self.assertRaises(Stopped):
            self.build("index.sqlite", batch_size=4, progress=stop)
        path = Path(self.tmp.name) / "index.sqlite"
        with closing(sqlite3.connect(str(path))) as con:
            saved = dict(con.execute("SELECT id, role FROM items").fetchall())
        self.assertTrue(saved)
        self.assertEqual(set(saved.values()), {"them"})          # the simulated side first
        newest = self.p.exchanges("them")[-1]
        self.assertIn(exchange_id("them", context_text(newest, self.p, LAB, 2), newest), saved)   # newest first
        res = self.build("index.sqlite", batch_size=4)
        self.assertEqual((res["kept"], res["rebuilt"]), (len(saved), 0))
        items = EmbeddingIndex(path).info()["items"]
        self.assertEqual(items, {"them": len(self.ids("them")), "me": len(self.ids("me"))})
        self.build("whole.sqlite")                                     # one build without a stop gives the same
        self.assertEqual(items, EmbeddingIndex(Path(self.tmp.name) / "whole.sqlite").info()["items"])

    def test_ctrl_c_in_the_index_command_keeps_the_saved_part(self):
        import contextlib
        import io
        import re
        from unittest import mock

        from chatsim.cli import main
        from chatsim.settings import set_value
        from chatsim.store import Vault
        vault = Vault(Path(self.tmp.name) / "vault")
        export = Path(self.tmp.name) / "chat.txt"
        export.write_text(synthetic_line_pc(), encoding="utf-8")
        set_value(vault.root, "ollama_url", self.stub.url)
        set_value(vault.root, "embedding_model", "stub-embed:1b")
        quiet = contextlib.redirect_stdout(io.StringIO())
        with quiet:
            self.assertEqual(main(["import", str(export), "--me", ME, "--vault", str(vault.root)]), 0)
        real_embed = OllamaClient.embed
        calls = []

        def embed_then_stop(client, model, inputs, **kw):     # the owner presses Ctrl+C during the second batch
            calls.append(1)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real_embed(client, model, inputs, **kw)
        out = io.StringIO()
        with mock.patch.object(OllamaClient, "embed", embed_then_stop), contextlib.redirect_stdout(out):
            code = main(["index", OTHER, "--vault", str(vault.root)])
        self.assertEqual(code, 130)
        saved = re.search(r"stopped; saved so far: items them (\d+)\. Run the same command again", out.getvalue())
        self.assertTrue(saved, out.getvalue())                 # the first batch (32 texts, a few used twice)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["index", OTHER, "--vault", str(vault.root)]), 0)
        self.assertIn(f"{saved.group(1)} kept", out.getvalue())

    def test_vectors_reads_only_the_role_asked_for(self):
        self.build("index.sqlite")
        index = EmbeddingIndex(Path(self.tmp.name) / "index.sqlite")
        them = self.ids("them")
        self.assertEqual(set(index.vectors(list(them), "them")), them)
        self.assertEqual(index.vectors(list(them), "me"), {})
        self.assertEqual(set(index.vectors(list(them))), them)


class SharedSessionsTests(unittest.TestCase):
    def test_copies_share_the_sessions_and_new_messages_count(self):
        p = person()
        sessions = p.sessions()
        self.assertIs(p.sessions(), sessions)
        self.assertIs(replace(p, member=None).sessions(), sessions)     # choose() makes copies like this one
        n = len(p.exchanges("them"))
        p.messages.extend([Message("2026-05-01T20:00", ME, "新的問題？"), Message("2026-05-01T20:01", OTHER, "新的回答")])
        self.assertIsNot(p.sessions(), sessions)
        self.assertEqual(len(p.exchanges("them")), n + 1)


if __name__ == "__main__":
    unittest.main()
