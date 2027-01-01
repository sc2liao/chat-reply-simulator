"""`chatsim uninstall` (D33): models through the stub Ollama, a fake .venv and vault in a temporary folder.

Nothing outside the temporary folder is touched: the fake system sees only files inside it (so this PC's real
Ollama is never found) and records commands instead of running them.
"""
import contextlib
import io
import os
import stat
import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
from chatsim import hw
from chatsim.cli import main
from chatsim.importing import prepare_import, save_import
from chatsim.settings import FILE_NAME as SETTINGS_FILE
from chatsim.settings import set_value
from chatsim.setup_pc import BLOCKED_HINT, System
from chatsim.store import Vault
from chatsim.uninstall_pc import (
    CONFIRM_WORD,
    OLLAMA_LINUX_REMOVAL,
    WINGET_UNINSTALL,
    PcUninstall,
    chatsim_models,
    is_chatsim_model,
    size_text,
)
from samples import ME, synthetic_line_pc
from stub_ollama import StubOllama, free_port_url

GB = 1_000_000_000


class FakeSystem(System):
    def __init__(self, base, which=None, rc=0):
        self.base = Path(base).resolve()
        self.which_map = dict(which or {})
        self.rc = rc
        self.calls = []

    def which(self, name):
        return self.which_map.get(name)

    def run(self, cmd, cwd=None):
        self.calls.append([str(c) for c in cmd])
        return self.rc

    def exists(self, path):
        p = Path(path).resolve()
        return (p == self.base or self.base in p.parents) and p.exists()

    def start(self, cmd):
        raise AssertionError("uninstall never starts programs")


class UninstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.repo = self.dir / "repo"
        site = self.repo / ".venv" / "Lib" / "site-packages"
        site.mkdir(parents=True)
        (site / "package.py").write_bytes(b"x" * 2_000_000)
        self.stub = StubOllama(models=("qwen3:8b", "qwen2.5:7b", "bge-m3:latest", "qwen3-embedding:0.6b"),
                               embed_models=("bge-m3:latest", "qwen3-embedding:0.6b"),
                               sizes={"qwen3:8b": int(5.2 * GB), "qwen2.5:7b": int(4.7 * GB),
                                      "bge-m3:latest": int(1.2 * GB), "qwen3-embedding:0.6b": int(0.64 * GB)}).__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        self.vault = Vault(self.dir / "vault")
        set_value(self.vault.root, "ollama_url", self.stub.url)
        export = self.dir / "chat.txt"
        export.write_text(synthetic_line_pc(), encoding="utf-8")
        save_import(self.vault, prepare_import(self.vault, export, ME))
        self.out = []

    def uninstall(self, system=None, **kw):
        kw.setdefault("ask", lambda q: True)
        kw.setdefault("os_name", "Windows")
        kw.setdefault("prefix", str(self.dir / "system-python"))
        return PcUninstall(self.vault, repo=self.repo, system=system or FakeSystem(self.dir), out=self.out.append,
                           tiers=hw.load_tiers(), **kw)

    def text(self):
        return "\n".join(self.out)

    def deletes(self):
        return [b["model"] for p, b in self.stub.requests if p == "/api/delete"]

    def test_check_only_changes_nothing(self):
        system = FakeSystem(self.dir, which={"ollama": "C:/x/ollama.exe", "winget": "winget"})
        code = self.uninstall(system, check_only=True, remove_ollama=True, remove_data=True).run()
        self.assertEqual(code, 0, self.text())
        self.assertEqual((self.deletes(), system.calls), ([], []))
        self.assertEqual(len(self.stub.models), 4)
        self.assertTrue((self.repo / ".venv").exists())
        self.assertEqual(len(self.vault.list_persons()), 1)
        text = self.text()
        self.assertIn("(--check: nothing is changed)", text)
        self.assertIn("[plan] model qwen3:8b: would remove it (5.2 GB)", text)
        self.assertIn("[plan] model bge-m3:latest: would remove it (1.2 GB)", text)
        self.assertIn("[plan] model qwen3-embedding:0.6b: would remove it (640 MB)", text)
        self.assertIn("other models are kept (chatsim does not use them): qwen2.5:7b", text)
        self.assertIn("[plan] ollama: would uninstall Ollama with winget", text)
        self.assertIn("[plan] python packages: would delete .venv (2 MB)", text)
        self.assertIn("[plan] saved people: would delete 1 saved person(s)", text)

    def test_yes_removes_the_models_and_venv_and_keeps_ollama_and_data(self):
        code = self.uninstall(yes=True, ask=lambda q: self.fail("--yes must not ask")).run()
        self.assertEqual(code, 0, self.text())
        self.assertEqual(self.stub.models, ["qwen2.5:7b"])
        self.assertFalse((self.repo / ".venv").exists())
        self.assertTrue(self.repo.exists())                                  # the code folder stays
        self.assertEqual(len(self.vault.list_persons()), 1)
        text = self.text()
        self.assertIn("[done] model qwen3:8b: removed (5.2 GB freed)", text)
        self.assertIn("[done] python packages: deleted .venv", text)
        self.assertIn("[keep] ollama: kept, because other programs may use it", text)
        self.assertIn("[keep] saved people: kept: 1 saved person(s)", text)
        self.assertIn("summary: ", text)

    def test_every_removal_is_asked(self):
        questions = []

        def ask(question):
            questions.append(question)
            return "bge-m3" in question
        code = self.uninstall(ask=ask).run()
        self.assertEqual(code, 0)
        self.assertEqual(self.deletes(), ["bge-m3:latest"])
        self.assertTrue((self.repo / ".venv").exists())
        self.assertIn("Remove the model qwen3:8b (5.2 GB)?", questions)
        self.assertTrue(any(q.startswith("Delete the private Python environment .venv (2 MB") for q in questions))
        self.assertIn("[keep] model qwen3:8b: kept", self.text())

    def test_data_needs_the_typed_word(self):
        persons, settings = self.vault.root / "persons", self.vault.root / SETTINGS_FILE
        self.uninstall(remove_data=True, ask=lambda q: False, ask_text=lambda q: "yes").run()
        self.assertTrue(persons.exists() and settings.exists())
        self.assertIn("[keep] saved people: kept", self.text())
        prompts = []
        self.uninstall(remove_data=True, ask=lambda q: False,
                       ask_text=lambda q: (prompts.append(q), CONFIRM_WORD)[1]).run()
        self.assertFalse(persons.exists() or settings.exists())
        self.assertTrue(self.vault.root.exists())                            # only chatsim's own files go
        self.assertIn("Delete ALL 1 saved person(s)", prompts[0])
        self.assertIn(f"Type {CONFIRM_WORD}", prompts[0])

    def test_yes_with_data_deletes_without_typing(self):
        self.uninstall(yes=True, remove_data=True, ask_text=lambda q: self.fail("--yes --data must not ask")).run()
        self.assertFalse((self.vault.root / "persons").exists())
        self.assertIn("[done] saved people: deleted", self.text())

    def test_ollama_with_winget(self):
        system = FakeSystem(self.dir, which={"ollama": "C:/x/ollama.exe", "winget": "winget"})
        self.assertEqual(self.uninstall(system, yes=True, remove_ollama=True).run(), 0)
        self.assertEqual(system.calls, [WINGET_UNINSTALL])
        self.assertIn("[done] ollama: uninstalled", self.text())
        self.out.clear()
        system = FakeSystem(self.dir, which={"ollama": "C:/x/ollama.exe", "winget": "winget"}, rc=1)
        self.assertEqual(self.uninstall(system, yes=True, remove_ollama=True).run(), 1)
        self.assertIn("[TODO] ollama: winget could not uninstall Ollama (exit 1)", self.text())
        self.assertIn(BLOCKED_HINT, self.text())

    def test_ollama_without_winget_on_linux_and_not_installed(self):
        cases = (("Linux", {"ollama": "/usr/local/bin/ollama"}, OLLAMA_LINUX_REMOVAL),
                 ("Windows", {"ollama": "C:/x/ollama.exe"}, "Settings > Apps"),
                 ("Windows", {}, "[ok  ] ollama: not installed"))
        for os_name, which, expected in cases:
            self.out.clear()
            system = FakeSystem(self.dir, which=which)
            self.uninstall(system, yes=True, remove_ollama=True, os_name=os_name).run()
            self.assertIn(expected, self.text())
            self.assertEqual(system.calls, [])

    def test_inside_venv(self):
        venv = str(self.repo / ".venv")
        self.assertEqual(self.uninstall(yes=True, prefix=venv).run(), 1)
        self.assertTrue((self.repo / ".venv").exists())
        self.assertIn("[TODO] python packages: this program runs from .venv", self.text())
        self.out.clear()
        self.assertEqual(self.uninstall(check_only=True, prefix=venv).run(), 0)
        self.assertIn("would delete .venv (2 MB); chatsim.bat uninstall does it", self.text())

    def test_ollama_not_running(self):
        set_value(self.vault.root, "ollama_url", free_port_url())
        self.assertEqual(self.uninstall(yes=True).run(), 1)
        self.assertIn("[TODO] models: Ollama does not answer", self.text())
        self.assertFalse((self.repo / ".venv").exists())                    # the other steps still run

    def test_nothing_to_remove(self):
        self.stub.models[:] = ["qwen2.5:7b"]
        System().remove_tree(self.repo / ".venv")
        self.uninstall(yes=True).run()
        self.assertIn("[ok  ] models: no model of chatsim is installed", self.text())
        self.assertIn("[ok  ] python packages: no .venv folder", self.text())

    def test_cli_check_changes_nothing(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["uninstall", "--check", "--vault", str(self.vault.root)])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("(--check: nothing is changed)", out.getvalue())
        self.assertEqual(len(self.stub.models), 4)
        self.assertEqual(self.deletes(), [])


class HelperTests(unittest.TestCase):
    def test_chatsim_models(self):
        tiers = hw.load_tiers()
        known = chatsim_models(tiers, {"chat_model": "llama3:8b", "embedding_model": None})
        for tag in ("qwen3:8b", "qwen3:30b", "qwen3-embedding:0.6b", "bge-m3", "llama3:8b"):
            self.assertIn(tag, known)
        self.assertEqual(len(known), len(set(known)))
        self.assertTrue(is_chatsim_model("bge-m3:latest", known))
        self.assertTrue(is_chatsim_model("chatsim-someone-qwen3:8b", known))     # future fine-tuned models (P5)
        self.assertFalse(is_chatsim_model("qwen2.5:7b", known))

    def test_size_text(self):
        self.assertEqual(size_text(0.0251), "25 MB")
        self.assertEqual(size_text(5.24), "5.2 GB")

    def test_real_system_removes_read_only_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "folder"
            (folder / "sub").mkdir(parents=True)
            locked = folder / "sub" / "locked.txt"
            locked.write_text("x" * 1000, encoding="utf-8")
            os.chmod(locked, stat.S_IREAD)
            system = System()
            self.assertAlmostEqual(system.size_gb(folder), 1e-6)
            system.remove_tree(folder)
            self.assertFalse(folder.exists())
            single = Path(tmp) / "single.txt"
            single.write_text("x", encoding="utf-8")
            system.remove_file(single)
            self.assertFalse(single.exists())


if __name__ == "__main__":
    unittest.main()
