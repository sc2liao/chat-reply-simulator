"""Pause and resume of the example index (D45): the `pending` mark, Core, settings, the web page. Invented data only."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
from chatsim import hw
from chatsim.app import Core
from chatsim.importing import prepare_import, save_import
from chatsim.index import FILE_NAME, EmbeddingIndex
from chatsim.llm import OllamaClient
from chatsim.prompts import labels
from chatsim.settings import SettingsError, parse_value, set_value
from chatsim.store import Vault
from chatsim.webui import WebUI
from samples import ME, synthetic_line_pc
from stub_ollama import StubOllama
from test_speed import person

LAB = labels("zh-Hant")
HARDWARE = {"os": "Windows", "ram_gb": 15.7, "gpus": [], "max_vram_gb": 0.0}
_build = EmbeddingIndex.build


def small_batches(self, *args, **kw):        # several batches even for the small invented chat
    return _build(self, *args, **dict(kw, batch_size=4))


def pending(path):
    with closing(sqlite3.connect(str(path))) as con:
        row = con.execute("SELECT value FROM meta WHERE key = 'pending'").fetchone()
    return int(row[0]) if row else None


class IndexPauseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.stub = StubOllama().__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        self.client = OllamaClient(self.stub.url, timeout=10)
        self.p = person()
        self.path = Path(self.tmp.name) / FILE_NAME
        self.index = EmbeddingIndex(self.path)

    def build(self, **kw):
        return self.index.build(self.p, self.client, "stub-embed:1b", ["them", "me"], LAB, batch_size=4, **kw)

    def test_pause_after_a_batch_then_go_on(self):
        calls = []

        def stop():                            # Pause pressed while the first batch was embedded
            calls.append(1)
            return len(calls) > 1
        res = self.build(stop=stop)
        self.assertEqual(res["stopped"], 1)
        left = self.index.unfinished()
        self.assertEqual(left["done"], res["added"])
        self.assertEqual(left["total"] - left["done"], res["left"])
        self.assertGreater(res["left"], 0)
        self.assertEqual(pending(self.path), res["left"])
        again = self.build()
        self.assertEqual((again["stopped"], again["left"], again["added"], again["kept"]), (0, 0, res["left"], res["added"]))
        self.assertIsNone(self.index.unfinished())
        self.assertIsNone(pending(self.path))                 # the mark goes when the build is done

    def test_a_build_that_dies_keeps_the_mark(self):
        class PcOff(Exception):
            pass

        def progress(done, total):              # the PC is turned off after the first batch
            raise PcOff
        with self.assertRaises(PcOff):
            self.build(progress=progress)
        left = self.index.unfinished()
        self.assertGreaterEqual(left["done"], 4)               # the first batch (4 texts, maybe more items) is kept
        self.assertGreater(left["total"], left["done"])
        self.build()
        self.assertIsNone(self.index.unfinished())

    def test_a_finished_or_old_index_is_not_unfinished(self):
        self.assertIsNone(self.index.unfinished())           # no file
        self.build()
        self.assertIsNone(self.index.unfinished())
        self.assertEqual(self.build(stop=lambda: True)["stopped"], 0)   # nothing to do: nothing to pause


class CoreAndPageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.stub = StubOllama(models=("stub-chat:1b", "stub-embed:1b")).__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        self.vault = Vault(self.dir / "vault")
        for key, value in (("ollama_url", self.stub.url), ("chat_model", "stub-chat:1b"),
                           ("embedding_model", "stub-embed:1b")):
            set_value(self.vault.root, key, value)
        export = self.dir / "chat.txt"
        export.write_text(synthetic_line_pc(), encoding="utf-8")
        plan = prepare_import(self.vault, export, ME)
        save_import(self.vault, plan)
        self.pid = plan.pid
        patcher = mock.patch.object(EmbeddingIndex, "build", small_batches)
        patcher.start()
        self.addCleanup(patcher.stop)

    def core(self):
        return Core(self.vault, hardware=HARDWARE, tiers=hw.load_tiers())

    def test_core_reports_and_finishes_an_unfinished_index(self):
        core = self.core()
        calls = []
        res = core.build_index(self.pid, stop=lambda: bool(calls.append(1)) or len(calls) > 2)
        self.assertEqual(res["stopped"], 1)
        [p] = core.persons()
        self.assertEqual(p["unfinished"], res["unfinished"])
        self.assertEqual(p["unfinished"]["percent"], int(100 * p["unfinished"]["done"] / p["unfinished"]["total"]))
        self.assertEqual(core.resume_plan(), ("ask", [p]))
        set_value(self.vault.root, "resume_index", "auto")
        self.assertEqual(self.core().resume_plan()[0], "auto")
        res = core.build_index(self.pid)
        self.assertEqual((res["stopped"], res["unfinished"]), (0, None))
        self.assertEqual(core.resume_plan()[1], [])

    def test_the_setting(self):
        self.assertEqual(parse_value("resume_index", "off"), "off")
        with self.assertRaises(SettingsError):
            parse_value("resume_index", "later")

    def test_the_page_pauses_a_build(self):
        ui = WebUI(self.core())
        self.assertEqual(ui.state()["resume_index"], "ask")
        self.assertEqual(ui.pause_index({}), (200, {"pausing": False}))     # nothing runs
        items = []

        def emit(item):                          # the Pause request arrives after the first batch
            items.append(item)
            if "progress" in item:
                ui.index_stop.set()
        ui.build_index({"person": self.pid}, emit)
        done = items[-1]
        self.assertTrue(done["done"] and done["stopped"])
        self.assertGreater(done["unfinished"]["total"], done["unfinished"]["done"])
        self.assertEqual(ui.state()["persons"][0]["unfinished"], done["unfinished"])
        items.clear()
        ui.build_index({"person": self.pid}, items.append)                 # Go on: the stop is cleared
        self.assertEqual((items[-1]["stopped"], items[-1]["unfinished"]), (False, None))


if __name__ == "__main__":
    unittest.main()
