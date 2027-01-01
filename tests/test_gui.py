"""The desktop window (D32) driven like a user would, with invented data and the stub Ollama.

Skipped where Tk cannot open a window (no Tkinter, or no screen). The main window stays hidden; message boxes are
answered by the test; the real clipboard is never touched.
"""
import contextlib
import gc
import io
import sys
import tempfile
import time
import unittest
import weakref
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
from chatsim import hw
from chatsim.app import Core
from chatsim.cli import main
from chatsim.importing import prepare_import, save_import
from chatsim.index import EmbeddingIndex
from chatsim.runtime import uses_index
from chatsim.settings import load_overrides, set_value
from chatsim.store import Vault, slugify
from samples import GROUP_MEMBERS, ME, OTHER, SAMPLE_WHATSAPP_AMBIGUOUS, synthetic_line_pc, synthetic_line_pc_group
from stub_ollama import StubOllama

_build = EmbeddingIndex.build


def small_batches(self, *args, **kw):     # several batches even for the small invented chat (pause tests, D45)
    return _build(self, *args, **dict(kw, batch_size=4))

try:
    import tkinter as tk

    from chatsim import gui
except ImportError:                       # Python without Tkinter
    tk = gui = None

HARDWARE = {"os": "Windows", "ram_gb": 15.7, "gpus": [], "max_vram_gb": 0.0}
KEEP = []          # Tk objects must be freed by the main thread: keep every window until the tests end


def hidden_root():
    if tk is None:
        return None
    try:
        root = tk.Tk()
    except tk.TclError:                   # no screen
        return None
    root.withdraw()
    return root


class GuiTests(unittest.TestCase):
    def setUp(self):
        self.root = hidden_root()
        if self.root is None:
            self.skipTest("Tk cannot open a window here")
        self.app = None
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.stub = StubOllama(models=("stub-chat:1b", "stub-embed:1b", "stub-two:1b")).__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        self.vault = Vault(self.dir / "vault")
        for key, value in (("ollama_url", self.stub.url), ("chat_model", "stub-chat:1b"),
                           ("embedding_model", "stub-embed:1b"), ("examples", "3")):
            set_value(self.vault.root, key, value)
        self.export = self.dir / "chat.txt"
        self.export.write_text(synthetic_line_pc(), encoding="utf-8")
        self.errors, self.infos = [], []
        for name, fn in (("askyesno", lambda *a, **k: True),
                         ("showerror", lambda title, text, **k: self.errors.append(text)),
                         ("showinfo", lambda title, text, **k: self.infos.append(text))):
            patcher = mock.patch.object(gui.messagebox, name, fn)
            patcher.start()
            self.addCleanup(patcher.stop)
        # Registered last, so it runs first: the window's background work must end before the stub server stops
        # and the temporary folder is deleted (Windows cannot delete a file that a thread still has open).
        self.addCleanup(self.close_root)

    def close_root(self):
        if self.app is not None:
            self.app.stop()
            self.app.wait_for_work(10)
            KEEP.append(self.app)
        KEEP.append(self.root)
        try:
            self.root.destroy()
        except tk.TclError:
            pass                          # on_close destroyed it already
        # Free the closed dialogs now, in the main thread. Dialogs and their widgets refer to each other, so Python
        # frees them with its cycle collector, which could otherwise run later in any thread, for example in a test
        # server of another test: there each Tk variable waits one second for a main loop and then fails ("main
        # thread is not in main loop"). That made a server miss its 10 s timeout and printed into another test's output.
        gc.collect()

    def make_app(self, imported=True):
        if imported:
            save_import(self.vault, prepare_import(self.vault, self.export, ME))
        self.app = gui.App(self.root, self.vault, core=Core(self.vault, hardware=HARDWARE, tiers=hw.load_tiers()))
        return self.app

    def pump(self, condition, timeout=15.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if condition():
                return
            time.sleep(0.01)
        self.fail("the window did not get there in time")

    def ready(self, app):
        self.pump(lambda: app.conv is not None and app.overview and not app.busy)

    def send(self, app, text):
        app.input.insert("1.0", text)
        app.send()
        self.pump(lambda: not app.busy)

    def test_chat_and_switching_the_model(self):
        app = self.make_app()
        self.ready(app)                                    # the only person opens by itself
        self.assertEqual(app.title.cget("text"), OTHER)
        self.assertEqual(app.model_values(), ["stub-chat:1b", "stub-two:1b"])     # installed chat models only
        self.assertEqual(app.model_var.get(), "stub-chat:1b")
        self.send(app, "在嗎\n晚餐？")
        self.assertEqual(app.chat.bubbles(), [("right", "在嗎"), ("right", "晚餐？"), ("left", "好啊～"), ("left", "你呢？")])
        self.assertEqual(app.chat.group_text(app.last_group), "好啊～\n你呢？")
        app.choose_model("stub-two:1b")
        self.assertEqual(app.model_var.get(), "stub-two:1b")
        self.assertTrue(any(n.startswith("Model stub-two:1b from the next reply on") for n in app.chat.notes()))
        self.pump(lambda: "stub-chat:1b" in self.stub.unloaded)           # the old model's memory is freed
        app.regen()                                                         # the same message, the new model
        self.pump(lambda: not app.busy)
        self.assertEqual([b["model"] for b in self.stub.chat_bodies()], ["stub-chat:1b", "stub-two:1b"])
        self.assertEqual(len(app.chat.bubbles()), 4)                        # the old reply was replaced
        app.speed_var.set(True)
        self.send(app, "好")
        self.assertTrue(any(n.startswith("stub-two:1b: prompt 42 tokens") for n in app.chat.notes()))
        app.mode_var.set("me")
        app._mode_changed()
        self.pump(lambda: not app.busy)
        self.assertEqual(app.conv.mode, "me")
        self.send(app, "他說晚餐吃麵")
        self.assertEqual(app.chat.bubbles()[-3:], [("left", "他說晚餐吃麵"), ("right", "好啊～"), ("right", "你呢？")])
        app.new_conversation()
        self.assertEqual((app.conv.transcript, app.chat.bubbles(), app.last_group), ([], [], None))
        self.assertEqual(self.errors, [])

    def test_import_dialog_then_index(self):
        app = self.make_app(imported=False)
        self.pump(lambda: app.overview)
        self.assertTrue(any(n.startswith("No saved people yet") for n in app.chat.notes()))
        dialog = app.open_import(self.export)
        dialog.withdraw()
        self.pump(lambda: dialog.sniffed is not None)
        self.assertEqual(sorted(dialog.names), sorted([ME, OTHER]))
        dialog.me_var.set(ME)
        dialog._me_changed()
        self.assertEqual(dialog.pid_var.get(), slugify(OTHER))
        dialog.do_import()
        self.pump(lambda: dialog.done)
        pid = slugify(OTHER)
        self.pump(lambda: app.persons and app.persons[0]["index"] == "ready" and app.conv is not None and not app.busy)
        self.assertEqual(app.people.get_children(), (pid,))
        self.assertEqual(app.people.set(pid, "search"), "by meaning")
        self.pump(lambda: any(uses_index(n) for n in app.notes))          # the conversation now uses the index
        self.assertEqual(app._search_text(), "Examples are found by meaning (index)")
        dialog.destroy()
        self.assertEqual(self.errors, [])

    def test_ask_and_statistics_dialogs(self):
        app = self.make_app()
        self.ready(app)
        dialog = app.open_ask()
        dialog.withdraw()
        dialog.question.insert(0, "晚餐要吃什麼？")
        dialog.ask()
        self.pump(lambda: dialog.answered is not None)
        self.assertEqual(dialog.answer.get("1.0", "end").strip(), "好啊～\n你呢？")       # the stub's answer
        parts = dialog.parts.get("1.0", "end")
        self.assertTrue(parts.startswith("[1] "))
        self.assertIn("晚餐要吃什麼？", parts)
        self.assertIn("searched by shared words", dialog.status.cget("text"))
        self.assertIn("stub-chat:1b", app.loaded)
        stats = app.open_stats()
        stats.withdraw()
        self.pump(lambda: stats.shown.startswith("me = you"))
        self.assertIn(f"them = {OTHER}", stats.shown)
        self.assertIn("busiest hours: ", stats.shown)
        dialog.destroy()
        stats.destroy()
        self.assertEqual(self.errors, [])

    def test_an_unfinished_index_goes_on_when_the_window_opens(self):
        save_import(self.vault, prepare_import(self.vault, self.export, ME))
        pid = slugify(OTHER)
        core = Core(self.vault, hardware=HARDWARE, tiers=hw.load_tiers())
        with mock.patch.object(EmbeddingIndex, "build", small_batches):
            calls = []
            core.build_index(pid, stop=lambda: bool(calls.append(1)) or len(calls) > 1)   # paused, e.g. PC turned off
            self.assertIsNotNone(core.index_unfinished(pid))
            self.app = app = gui.App(self.root, self.vault, core=core)
            self.assertIn("% built", app.people.set(pid, "search"))
            self.pump(lambda: core.index_unfinished(pid) is None and not app.busy)    # askyesno answers yes
        self.assertEqual(app.people.set(pid, "search"), "by meaning")
        self.assertIn("Example index ready", app.activity.cget("text"))

    def test_pause_stops_the_index_build(self):
        app = self.make_app()
        self.ready(app)
        pid = slugify(OTHER)
        with mock.patch.object(EmbeddingIndex, "build", small_batches):
            app.build_index(pid)
            self.assertTrue(app.b_pause.winfo_ismapped() or app.busy == "index")
            app.pause_index()
            self.pump(lambda: not app.busy)
        self.assertIn("paused at", app.activity.cget("text"))
        self.assertIsNotNone(app.core.index_unfinished(pid))
        self.assertFalse(app.b_pause.winfo_ismapped())

    def test_a_dropped_export_opens_the_import_dialog(self):
        self.app = app = gui.App(self.root, self.vault, core=Core(self.vault, hardware=HARDWARE, tiers=hw.load_tiers()),
                                 import_file=self.export)
        dialog = app.dropped_import
        self.assertIsNotNone(dialog)
        dialog.withdraw()
        self.pump(lambda: dialog.sniffed is not None)
        self.assertEqual(sorted(dialog.names), sorted([ME, OTHER]))
        self.assertIsNone(app.import_file)                             # only once
        dialog.destroy()
        self.assertEqual(self.errors, [])

    def test_import_dialog_asks_for_the_date_order(self):
        unclear = self.dir / "whatsapp.txt"
        unclear.write_text(SAMPLE_WHATSAPP_AMBIGUOUS, encoding="utf-8")
        app = self.make_app(imported=False)
        self.pump(lambda: app.overview)
        dialog = app.open_import(unclear)
        dialog.withdraw()
        self.pump(lambda: dialog.sniffed is not None)
        self.assertTrue(dialog.order_frame.winfo_manager())           # the file fits both orders: ask
        self.assertEqual(dialog.me_frame.winfo_children(), [])         # the names come after the answer
        first = dialog.sniffed
        dialog.order_var.set("mdy")
        dialog.read_with_order()
        self.pump(lambda: dialog.sniffed is not first)
        self.assertFalse(dialog.order_frame.winfo_manager())
        self.assertIn("WhatsApp chat", dialog.detect_label.cget("text"))
        dialog.me_var.set(ME)
        dialog._me_changed()
        dialog.do_import()
        self.pump(lambda: dialog.done)
        dialog.destroy()
        self.assertEqual(self.vault.load_messages(slugify(OTHER))[0].ts, "2026-01-02T10:00")    # month first
        self.assertEqual(self.errors, [])

    def test_group_chat_import_and_member_box(self):
        group = self.dir / "group.txt"
        group.write_text(synthetic_line_pc_group(), encoding="utf-8")
        app = self.make_app(imported=False)
        self.pump(lambda: app.overview)
        dialog = app.open_import(group)
        dialog.withdraw()
        self.pump(lambda: dialog.sniffed is not None)
        self.assertEqual(len(dialog.names), 4)
        self.assertTrue(dialog.group_var.get())                 # more than two people: a group chat
        dialog.me_var.set(ME)
        dialog._me_changed()
        self.assertEqual(dialog.pid_var.get(), "")              # a PC export does not name the group
        dialog.do_import()
        self.assertIn("Type an id for the group", dialog.result.cget("text"))
        dialog.pid_var.set("weekend")
        dialog.do_import()
        self.pump(lambda: dialog.done)
        dialog.destroy()
        self.pump(lambda: app.conv is not None and not app.busy and app.person is not None)
        self.assertEqual(app.people.item("weekend", "text"), "weekend (group)")
        self.assertTrue(app.member_frame.winfo_manager())       # the member box is shown for a group
        self.assertEqual(app.member_var.get(), app.person.most_active_member())
        self.assertEqual(sorted(app.member_box.cget("values")), sorted(GROUP_MEMBERS))
        app.member_var.set("大雄")
        app._member_changed()
        self.pump(lambda: app.conv is not None and not app.busy and app.person.member == "大雄")
        self.assertIn("Simulating 大雄 in the group weekend", app.chat.notes()[0])
        self.send(app, "在嗎")
        self.assertEqual(app.chat.bubbles()[-2:], [("left", "好啊～"), ("left", "你呢？")])
        self.assertIn("扮演「大雄」", self.stub.chat_bodies()[-1]["messages"][0]["content"])
        self.assertEqual(self.errors, [])

    def test_models_and_settings_dialogs(self):
        app = self.make_app()
        self.ready(app)
        models = gui.ModelsDialog(app)
        models.withdraw()
        self.pump(lambda: models.entries)

        def select(tag):
            iid = next(i for i, e in models.entries.items() if e.tag == tag)
            models.tree.selection_set(iid)
            models.update_buttons()
            return models.entries[iid]
        self.assertTrue({"stub-chat:1b", "stub-two:1b", "stub-embed:1b", "qwen3:8b"} <= {e.tag for e in models.entries.values()})
        select("stub-two:1b")
        self.assertTrue(models.b_use.instate(["!disabled"]))
        models.use()
        self.assertEqual(app.core.rt.chat_model, "stub-two:1b")
        self.assertEqual(app.conv.sim.model, "stub-two:1b")
        self.pump(lambda: models.entries and not app.busy)
        self.assertFalse(select("qwen3:4b").installed)
        models.download()
        self.pump(lambda: "qwen3:4b" in self.stub.models and not app.busy)
        self.pump(lambda: any(e.tag == "qwen3:4b" and e.installed for e in models.entries.values()))
        select("qwen3:4b")
        models.remove()
        self.pump(lambda: "qwen3:4b" not in self.stub.models)
        self.pump(lambda: models.entries and not any(e.tag == "qwen3:4b" and e.installed for e in models.entries.values()))
        select("stub-two:1b")
        models.make_default()
        self.assertEqual(load_overrides(self.vault.root)["chat_model"], "stub-two:1b")
        models.destroy()

        settings = gui.SettingsDialog(app)
        settings.withdraw()
        settings.vars["examples"].set("5")
        settings.save()
        self.assertFalse(settings.winfo_exists())
        self.assertEqual(load_overrides(self.vault.root)["examples"], 5)
        self.pump(lambda: not app.busy)
        wrong = gui.SettingsDialog(app)
        wrong.withdraw()
        wrong.vars["temperature"].set("9")
        wrong.save()
        self.assertTrue(wrong.winfo_exists())                             # stays open to fix the value
        self.assertTrue(self.errors and "Variety (temperature)" in self.errors[-1])
        wrong.destroy()

    def test_errors_are_shown_and_closing_frees_memory(self):
        app = self.make_app()
        self.ready(app)
        self.stub.fail_chat = (500, "model runner crashed")
        self.send(app, "在嗎")
        self.assertTrue(any("model runner crashed" in n and "Another reply" in n for n in app.chat.notes()))
        self.stub.fail_chat = None
        app.regen()
        self.pump(lambda: not app.busy)
        self.assertEqual(app.chat.bubbles()[-2:], [("left", "好啊～"), ("left", "你呢？")])
        app.run_bg(lambda: 1 / 0)                                           # an unexpected error in the background
        self.pump(lambda: self.errors)
        self.assertIn("Something went wrong (ZeroDivisionError)", self.errors[-1])
        self.stub.loaded.append("other-program-model:1b")                  # loaded by another program
        dialog = gui.SettingsDialog(app)                                    # a closed dialog: Tk variables in
        dialog.destroy()                                                    # a reference cycle
        closed = weakref.ref(dialog)
        del dialog
        app.on_close()
        self.assertIsNone(closed())                     # freed while closing, in the main thread (see on_close)
        self.assertIn("stub-chat:1b", self.stub.unloaded)
        self.assertNotIn("other-program-model:1b", self.stub.unloaded)



    def test_the_model_loads_while_the_owner_types(self):
        app = self.make_app()
        self.ready(app)                                          # the only person opens by itself
        self.pump(lambda: "stub-chat:1b" in app.loaded)          # loaded in the background (setting preload, D38)
        self.assertEqual(len(self.stub.warmup_bodies()), 1)
        self.pump(lambda: "stub-chat:1b is ready" in app.activity.cget("text"))
        self.assertIn("Examples are found by shared words", app.activity.cget("text"))
        self.send(app, "在嗎")
        self.assertEqual(app.chat.bubbles()[-2:], [("left", "好啊～"), ("left", "你呢？")])
        self.assertFalse(any("loading stub-chat:1b" in n for n in app.chat.notes()))
        app.choose_model("stub-two:1b")                          # a new model loads at once as well
        self.pump(lambda: "stub-two:1b" in app.loaded and "stub-chat:1b" not in app.loaded)
        self.assertEqual([b["model"] for b in self.stub.warmup_bodies()], ["stub-chat:1b", "stub-two:1b"])
        self.assertEqual(self.errors, [])

    def test_no_warm_up_when_preload_is_off(self):
        set_value(self.vault.root, "preload", "false")
        app = self.make_app()
        self.ready(app)
        self.send(app, "在嗎")
        self.assertEqual(self.stub.warmup_bodies(), [])
        self.assertEqual(len(self.stub.chat_bodies()), 1)

    def test_note_dialog_and_another_reply(self):
        app = self.make_app()
        self.ready(app)
        dialog = app.open_note()
        dialog.withdraw()
        dialog.text.insert("1.0", "大學同學，講話很直接")                    # invented
        dialog._count()
        self.assertEqual(dialog.count.cget("text"), "10 / 500")
        dialog.save()
        self.assertFalse(dialog.winfo_exists())
        self.assertEqual(self.vault.load_meta(app.person.pid)["note"], "大學同學，講話很直接")
        self.send(app, "在嗎")
        self.assertIn("關於這段對話的背景：大學同學，講話很直接", self.stub.chat_bodies()[-1]["messages"][0]["content"])
        app.regen()
        self.pump(lambda: not app.busy)
        temps = [b["options"]["temperature"] for b in self.stub.chat_bodies()[-2:]]
        self.assertAlmostEqual(temps[1], temps[0] + 0.2)                   # "Another reply": a little more variety
        long = app.open_note()
        long.withdraw()
        long.text.insert("end", "長" * 600)
        long.save()
        self.assertTrue(long.winfo_exists())                               # stays open to shorten it
        self.assertIn("too long", self.errors[-1])
        long.destroy()

    def test_closing_during_an_index_build_asks_first(self):
        app = self.make_app()
        self.ready(app)
        asked = []
        app.busy = "index"                                       # as while Build index runs
        with mock.patch.object(gui.messagebox, "askyesno", lambda title, text, **k: asked.append(text) or False):
            app.on_close()
        self.assertTrue(app.root.winfo_exists())                 # the owner said no: the window stays open
        self.assertIn("What is done so far is kept", asked[0])
        app.busy = ""

class GuiCommandTests(unittest.TestCase):
    """`chatsim gui` when the window cannot start: the reason is shown (a message box only when there is no console)."""

    def run_gui_command(self):
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(err):
            code = main(["gui", "--vault", tmp])
        return code, err.getvalue()

    def test_without_tkinter(self):
        saved = sys.modules.pop("chatsim.gui", None)
        try:
            with mock.patch.dict(sys.modules, {"tkinter": None}):         # as if Python had no Tkinter
                code, err = self.run_gui_command()
        finally:
            if saved is not None:
                sys.modules["chatsim.gui"] = saved
        self.assertEqual(code, 2)
        self.assertIn("needs Tkinter", err)
        self.assertIn("chatsim ui", err)

    @unittest.skipIf(gui is None, "no Tkinter")
    def test_a_file_is_passed_to_the_window(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(gui, "run_gui", return_value=0) as run:
            self.assertEqual(main(["gui", str(Path(tmp) / "chat.txt"), "--vault", tmp]), 0)
            self.assertEqual(run.call_args.kwargs["import_file"], Path(tmp) / "chat.txt")
            self.assertEqual(main(["gui", "--vault", tmp]), 0)
            self.assertIsNone(run.call_args.kwargs["import_file"])

    @unittest.skipIf(gui is None, "no Tkinter")
    def test_a_start_error_is_reported(self):
        with mock.patch.object(gui, "run_gui", side_effect=RuntimeError("no screen")):
            code, err = self.run_gui_command()
        self.assertEqual(code, 2)
        self.assertIn("The chatsim window could not start: no screen", err)


if __name__ == "__main__":
    unittest.main()
