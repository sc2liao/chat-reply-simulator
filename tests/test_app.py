"""The desktop window's logic (app.Core) with invented data and the stub Ollama: no window, no real Ollama."""
import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
from chatsim import hw
from chatsim.app import SETTING_LABELS, Core, MissingModelError, person_label
from chatsim.importers import ImporterError
from chatsim.runtime import SetupError
from chatsim.settings import SettingsError, load_overrides, set_value
from chatsim.setup_pc import System
from chatsim.store import Vault, slugify
from samples import ME, OTHER, synthetic_line_pc
from stub_ollama import StubOllama, free_port_url

HARDWARE = {"os": "Windows", "ram_gb": 15.7, "gpus": [], "max_vram_gb": 0.0}       # tier m: qwen3:8b

try:
    import cryptography  # noqa: F401
    HAVE_CRYPTO = True
except ImportError:
    HAVE_CRYPTO = False


class FakeSystem(System):
    """Starting programs is recorded, not done; `files` are the paths that exist."""

    def __init__(self, which=None, files=()):
        self.which_map, self.files, self.started = dict(which or {}), {str(f) for f in files}, []

    def which(self, name):
        return self.which_map.get(name)

    def exists(self, path):
        return str(path) in self.files

    def start(self, cmd):
        self.started.append([str(c) for c in cmd])

    def sleep(self, seconds):
        pass


def make_vault(root, stub):
    vault = Vault(root)
    for key, value in (("ollama_url", stub.url), ("chat_model", "stub-chat:1b"),
                       ("embedding_model", "stub-embed:1b"), ("examples", "3")):
        set_value(vault.root, key, value)
    return vault


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.stub = StubOllama(models=("stub-chat:1b", "stub-embed:1b", "stub-two:1b")).__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        self.vault = make_vault(self.dir / "vault", self.stub)
        self.export = self.dir / "chat.txt"
        self.export.write_text(synthetic_line_pc(), encoding="utf-8")
        self.core = Core(self.vault, hardware=HARDWARE, tiers=hw.load_tiers())
        self.plan = self.core.prepare_import(self.export, ME)
        self.saved = self.core.save_import(self.plan)
        self.pid = self.plan.pid

    def chat_models(self):
        return [b["model"] for b in self.stub.chat_bodies()]

    # ------------------------------------------------------------ import and people
    def test_import_and_persons(self):
        self.assertEqual(self.pid, slugify(OTHER))
        self.assertEqual(self.saved["added"], len(self.plan.messages))
        [p] = self.core.persons()
        self.assertEqual((p["id"], p["name"], p["label"], p["messages"], p["first"], p["index"]),
                         (self.pid, OTHER, OTHER, len(self.plan.messages), "2026-03-02", ""))
        self.assertEqual((person_label("hua-2", OTHER), person_label("mary-ann", "Mary Ann"), person_label("x", "🙂")),
                         (f"{OTHER} (hua-2)", "Mary Ann", "🙂 (x)"))
        again = self.core.prepare_import(self.export, ME)                 # the same file again
        self.assertFalse(again.another_chat)
        res = self.core.save_import(again)
        self.assertEqual((res["added"], res["already_imported"]), (0, True))

    def test_import_errors(self):
        with self.assertRaises(ImporterError) as cm:
            self.core.prepare_import(self.export, "nobody")
        self.assertIn("is not one of the participants", str(cm.exception))
        bad = self.dir / "bad.txt"
        bad.write_bytes("2026.03.02 Monday\n".encode("utf-16"))
        with self.assertRaises(ImporterError):
            self.core.prepare_import(bad, ME)

    def test_another_chat_with_the_same_name_is_noticed(self):
        other = self.dir / "other.txt"
        other.write_text(synthetic_line_pc(seed=99), encoding="utf-8")
        plan = self.core.prepare_import(other, ME)
        self.assertTrue(plan.another_chat)
        self.assertIn("different chat", plan.another_chat_text())
        self.assertFalse(self.core.prepare_import(other, ME, person="someone-else").another_chat)

    def test_remove_person(self):
        self.core.remove_person(self.pid)
        self.assertEqual(self.core.persons(), [])

    # ------------------------------------------------------------ conversations and the model switch
    def test_reply_and_switch_the_model_while_chatting(self):
        conv, notes, person = self.core.open_conversation(self.pid, "them")
        self.assertTrue(any(n.startswith("them: examples found by word overlap") for n in notes))
        conv.add_typed(["在嗎"])
        bubbles, _ = conv.reply()
        self.assertEqual(bubbles, ["好啊～", "你呢？"])
        self.assertEqual(self.core.set_model("stub-two:1b", conv), "stub-chat:1b")
        conv.add_typed(["晚餐？"])
        conv.reply()
        self.assertEqual(self.chat_models(), ["stub-chat:1b", "stub-two:1b"])
        self.core.reload()                                                  # e.g. after another change
        self.assertEqual(self.core.rt.chat_model, "stub-two:1b")            # the switch holds for this run
        self.assertEqual(load_overrides(self.vault.root)["chat_model"], "stub-chat:1b")     # but is not saved
        new, _ = self.core.rebuild_conversation(conv, person)
        self.assertEqual((new.transcript, new.mode, new.sim.model), (conv.transcript, "them", "stub-two:1b"))

    def test_make_default(self):
        self.core.set_model("stub-two:1b")
        self.core.make_default("stub-two:1b")
        self.assertEqual(load_overrides(self.vault.root)["chat_model"], "stub-two:1b")
        self.assertIsNone(self.core.model_override)
        self.assertEqual(self.core.rt.chat_model, "stub-two:1b")
        self.stub.models.append("stub-embed2:1b")
        self.core.make_default("stub-embed2:1b", "embedding")
        self.assertEqual(load_overrides(self.vault.root)["embedding_model"], "stub-embed2:1b")
        self.assertEqual(self.core.rt.embedding_model, "stub-embed2:1b")

    def test_overview(self):
        ov = self.core.overview()
        self.assertEqual((ov["ollama"], ov["error"], ov["chat_model"], ov["tier"]), ("0.0.0-stub", "", "stub-chat:1b", "m"))
        self.assertTrue(any(e.tag == "stub-chat:1b" and e.current for e in ov["models"]))
        set_value(self.vault.root, "ollama_url", free_port_url())
        self.core.reload()
        ov = self.core.overview()                                          # never raises
        self.assertIsNone(ov["ollama"])
        self.assertIn("does not answer", ov["error"])
        self.assertEqual(ov["models"], [])

    def test_download_delete_and_free_memory(self):
        seen = []
        self.core.download("new:1b", lambda status, done, total: seen.append(status))
        self.assertIn("success", seen)
        self.assertIn("new:1b", self.stub.models)
        self.core.delete_model("new:1b")
        self.assertNotIn("new:1b", self.stub.models)
        conv, _, _ = self.core.open_conversation(self.pid)
        conv.add_typed(["在嗎"])
        conv.reply()
        self.assertEqual(self.stub.loaded, ["stub-chat:1b"])
        self.assertEqual(self.core.free_memory(only=["stub-two:1b"]), [])    # chatsim's models only
        self.assertEqual(self.core.free_memory(), ["stub-chat:1b"])
        self.assertEqual(self.stub.unloaded, ["stub-chat:1b"])
        self.assertEqual(self.core.free_memory(["missing:1b"]), [])          # errors are ignored
        set_value(self.vault.root, "ollama_url", free_port_url())
        self.core.reload()
        self.assertEqual(self.core.free_memory(), [])                       # Ollama not running: nothing to free

    # ------------------------------------------------------------ the example index
    def test_build_index_needs_the_model_and_rebuilds_after_a_change(self):
        set_value(self.vault.root, "embedding_model", "missing-embed:1b")
        self.core.reload()
        with self.assertRaises(MissingModelError) as cm:
            self.core.build_index(self.pid)
        self.assertEqual(cm.exception.tag, "missing-embed:1b")
        set_value(self.vault.root, "embedding_model", "stub-embed:1b")
        self.core.reload()
        steps = []
        res = self.core.build_index(self.pid, lambda done, total: steps.append((done, total)))
        self.assertGreater(res["items"], 0)
        self.assertEqual(res["added"], res["items"])
        self.assertTrue(steps)
        self.assertEqual(self.core.index_state(self.pid), "ready")
        self.assertEqual(self.core.persons()[0]["index"], "ready")
        _, notes, _ = self.core.open_conversation(self.pid)
        self.assertTrue(any("embedding search (stub-embed:1b)" in n for n in notes))
        self.stub.models.append("stub-embed2:1b")
        self.stub.embed_models.add("stub-embed2:1b")
        set_value(self.vault.root, "embedding_model", "stub-embed2:1b")
        self.core.reload()
        self.assertEqual(self.core.index_state(self.pid), "rebuild")
        res = self.core.build_index(self.pid)                               # starts over by itself
        self.assertEqual(res["added"], res["items"])
        self.assertEqual(self.core.index_state(self.pid), "ready")

    # ------------------------------------------------------------ settings
    def test_settings_rows_and_save(self):
        rows = {r["key"]: r for r in self.core.settings_rows()}
        self.assertEqual(list(rows), [k for k, _ in SETTING_LABELS])
        self.assertEqual(rows["examples"]["value"], "3")
        self.assertEqual((rows["temperature"]["value"], rows["temperature"]["automatic"]), ("", "0.8"))
        self.assertEqual(rows["allow_remote_ollama"]["automatic"], "false")
        with self.assertRaises(SettingsError) as cm:                        # one wrong value: nothing is saved
            self.core.save_settings({"temperature": "0.5", "examples": "many"})
        self.assertIn("Example replies per answer", str(cm.exception))
        self.assertNotIn("temperature", load_overrides(self.vault.root))
        self.assertEqual(self.core.save_settings({"examples": "5", "temperature": "0.5"}), ["examples", "temperature"])
        saved = load_overrides(self.vault.root)
        self.assertEqual((saved["examples"], saved["temperature"]), (5, 0.5))
        self.assertEqual(self.core.rt.examples, 5)
        self.core.set_model("stub-two:1b")
        self.core.save_settings({"chat_model": ""})                         # empty = automatic
        self.assertNotIn("chat_model", load_overrides(self.vault.root))
        self.assertIsNone(self.core.model_override)
        self.assertEqual(self.core.rt.chat_model, "qwen3:8b")               # tier m
        self.assertIn("(tier m)", {r["key"]: r for r in self.core.settings_rows()}["chat_model"]["automatic"])
        with self.assertRaises(SettingsError):
            self.core.save_settings({"colour": "blue"})
        with self.assertRaises(SettingsError) as cm:                        # a tier that is not in tiers.json
            self.core.save_settings({"tier": "huge"})
        self.assertIn("Hardware tier", str(cm.exception))
        self.assertNotIn("tier", load_overrides(self.vault.root))

    def test_import_from_bytes(self):
        raw = self.export.read_bytes()                                      # what the web page sends
        by_path, by_bytes = self.core.sniff(self.export), self.core.sniff(raw)
        self.assertEqual((by_bytes.format, by_bytes.participants, by_bytes.file_name),
                         (by_path.format, by_path.participants, ""))
        plan = self.core.prepare_import(raw, ME)
        self.assertEqual((plan.pid, len(plan.messages)), (self.pid, len(self.plan.messages)))
        res = self.core.save_import(plan)                                   # the file saved in setUp, as bytes
        self.assertEqual((res["added"], res["already_imported"]), (0, True))

    # ------------------------------------------------------------ starting Ollama
    def test_start_ollama(self):
        exe = "C:/fake/Ollama/ollama.exe"
        system = FakeSystem(which={"ollama": exe})
        self.assertEqual(self.core.start_ollama(wait_seconds=2, system=system, os_name="Windows"), "0.0.0-stub")
        self.assertEqual(system.started, [[exe, "serve"]])
        app = Path(exe).with_name("ollama app.exe")                        # the tray app, as the installer sets it up
        system = FakeSystem(which={"ollama": exe}, files=[app])
        self.core.start_ollama(wait_seconds=2, system=system, os_name="Windows")
        self.assertEqual(system.started, [[str(app)]])
        with self.assertRaises(SetupError) as cm:
            self.core.start_ollama(wait_seconds=2, system=FakeSystem(), os_name="Linux")
        self.assertIn("not installed", str(cm.exception))

    def test_start_ollama_refuses_another_machine_and_reports_no_answer(self):
        set_value(self.vault.root, "allow_remote_ollama", "true")
        set_value(self.vault.root, "ollama_url", "http://192.168.1.5:11434")
        self.core.reload()
        with self.assertRaises(SetupError) as cm:
            self.core.start_ollama(system=FakeSystem(which={"ollama": "ollama"}), os_name="Linux")
        self.assertIn("another machine", str(cm.exception))
        set_value(self.vault.root, "ollama_url", free_port_url())
        self.core.reload()
        system = FakeSystem(which={"ollama": "ollama"})
        with self.assertRaises(SetupError) as cm:
            self.core.start_ollama(wait_seconds=1, system=system, os_name="Linux")
        self.assertIn("does not answer yet", str(cm.exception))
        self.assertEqual(system.started, [["ollama", "serve"]])

    # ------------------------------------------------------------ packs
    @unittest.skipUnless(HAVE_CRYPTO, "packs need the cryptography package (.venv)")
    def test_pack_to_another_vault(self):
        path = self.dir / "carry.cpack"
        res = self.core.export_pack(self.pid, path, "correct horse battery")
        self.assertEqual((res["person"], res["messages"]), (self.pid, len(self.plan.messages)))
        other = Core(make_vault(self.dir / "vault2", self.stub), hardware=HARDWARE, tiers=hw.load_tiers())
        res = other.import_pack(path, "correct horse battery")
        self.assertEqual((res["person"], res["new"], res["total"]), (self.pid, True, len(self.plan.messages)))
        self.assertEqual([p["id"] for p in other.persons()], [self.pid])


if __name__ == "__main__":
    unittest.main()
