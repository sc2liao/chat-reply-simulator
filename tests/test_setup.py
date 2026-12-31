"""`chatsim setup` with a fake system: nothing is installed, downloaded or started for real."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
from chatsim import cli, hw
from chatsim.settings import load_overrides, set_value
from chatsim.setup_pc import WINGET_OLLAMA, PcSetup
from chatsim.store import Vault
from stub_ollama import StubOllama

HARDWARE = {"os": "Windows", "ram_gb": 15.7, "gpus": [], "max_vram_gb": 0.0}


class FakeSystem:
    def __init__(self, repo, files=(), which=None, installed=None, pip_ok=True, git=None, free=100.0, on_start=None):
        self.repo = repo
        self.files = {str(f) for f in files}
        self.which_map = dict(which or {})
        self.installed = dict(installed or {})
        self.pip_ok = pip_ok
        self.git = dict(git or {})
        self.free = free
        self.on_start = on_start
        self.calls, self.started = [], []
        self.vpy = repo / ".venv" / "Scripts" / "python.exe"

    def run(self, cmd, cwd=None):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        if cmd[1:3] == ["-m", "venv"]:
            self.files.add(str(self.vpy))
        elif cmd[1:4] == ["-m", "pip", "install"]:
            if not self.pip_ok:
                return 1
            self.installed["cryptography"] = "51.0.1"
        elif len(cmd) == 3 and cmd[1] == "pull":
            self.pulled(cmd[2])
        elif cmd == WINGET_OLLAMA:
            self.files.add(str(self.ollama_exe))
        elif cmd[:2] == ["git", "-C"] and cmd[3:5] == ["config", "core.hooksPath"]:
            self.git["core.hooksPath"] = cmd[5]
        return 0

    def capture(self, cmd, cwd=None, timeout=60):
        cmd = [str(c) for c in cmd]
        if cmd[1:2] == ["-c"] and "importlib.metadata" in cmd[2]:
            version = self.installed.get(cmd[3])
            return (0, version) if version else (1, "")
        if cmd[:2] == ["git", "-C"] and cmd[3] == "config":
            return (0, self.git[cmd[4]]) if cmd[4] in self.git else (1, "")
        return -1, ""

    def start(self, cmd):
        self.started.append([str(c) for c in cmd])
        if self.on_start:
            self.on_start()

    def which(self, name):
        return self.which_map.get(name)

    def exists(self, path):
        return str(path) in self.files

    def free_gb(self, path):
        return self.free

    def sleep(self, seconds):
        pass

    pulled = staticmethod(lambda tag: None)
    ollama_exe = Path("C:/fake/Ollama/ollama.exe")


class NotRunningSetup(PcSetup):
    """Ollama does not answer until the fake system starts it (a refused connection costs ~2 s on Windows)."""
    running = False

    def ollama_version(self, client):
        return "9.9.9" if self.running else None


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.repo = self.dir / "repo"
        self.repo.mkdir()
        (self.repo / "requirements.txt").write_text("cryptography==51.0.1  # packs\n", encoding="utf-8")
        self.vault = Vault(self.dir / "vault")
        self.stub = StubOllama(models=("stub-chat:1b",)).__enter__()
        self.addCleanup(self.stub.__exit__, None, None, None)
        for key, value in (("ollama_url", self.stub.url), ("chat_model", "stub-chat:1b"),
                           ("embedding_model", "stub-embed:1b")):
            set_value(self.vault.root, key, value)
        self.out = []

    def tearDown(self):
        self.tmp.cleanup()

    def setup(self, system, **kw):
        kw.setdefault("ask", lambda q: True)
        return PcSetup(self.vault, repo=self.repo, system=system, out=self.out.append, hardware=HARDWARE,
                       tiers=hw.load_tiers(), os_name="Windows", python="python", wait_seconds=3, **kw)

    def text(self):
        return "\n".join(self.out)

    def test_check_only_changes_nothing(self):
        system = FakeSystem(self.repo, which={"git": "git"}, files=[self.repo / ".git"])
        code = self.setup(system, check_only=True, model="stub-chat:1b").run()
        self.assertEqual(code, 1)
        self.assertEqual((system.calls, system.started), ([], []))
        self.assertNotIn("chat_model", load_overrides(self.vault.root).keys() - {"chat_model"})
        text = self.text()
        self.assertIn("would create .venv and install cryptography 51.0.1", text)
        self.assertIn("would download it: ollama pull stub-embed:1b", text)
        self.assertIn("would git config core.hooksPath .githooks", text)
        self.assertIn("device: Windows, RAM 15.7 GB, NVIDIA GPU: none", text)
        self.assertIn("training (fine-tuning) is not practical", text)

    def test_yes_sets_everything_up(self):
        system = FakeSystem(self.repo, which={"git": "git", "ollama": "ollama"}, files=[self.repo / ".git"],
                            git={"user.email": "1+someone@users.noreply.github.com"})
        system.pulled = lambda tag: self.stub.models.append(tag)
        code = self.setup(system, yes=True).run()
        self.assertEqual(code, 0, self.text())
        cmds = [" ".join(c) for c in system.calls]
        self.assertTrue(any(c.startswith("python -m venv") for c in cmds))
        self.assertTrue(any("-m pip install" in c and "requirements.txt" in c for c in cmds))
        self.assertIn("ollama pull stub-embed:1b", cmds)
        self.assertNotIn("ollama pull stub-chat:1b", cmds)          # already installed
        self.assertEqual(system.git["core.hooksPath"], ".githooks")
        self.assertTrue(any("unittest discover" in c for c in cmds))
        self.assertIn("ready.", self.text())

    def test_saying_no_changes_nothing(self):
        system = FakeSystem(self.repo, which={"git": "git", "ollama": "ollama"}, files=[self.repo / ".git"])
        code = self.setup(system, ask=lambda q: False, run_tests=False).run()
        self.assertEqual(code, 1)
        self.assertEqual(system.calls, [])

    def test_pip_failure_is_reported_not_retried(self):
        system = FakeSystem(self.repo, files=[self.repo / ".venv" / "Scripts" / "python.exe"], pip_ok=False)
        self.setup(system, yes=True, pull_models=False, run_tests=False).run()
        pip_calls = [c for c in system.calls if "pip" in c]
        self.assertEqual(len(pip_calls), 1)
        self.assertIn("ask IT", self.text())

    def not_running_setup(self, system, **kw):
        return NotRunningSetup(self.vault, repo=self.repo, system=system, out=self.out.append, hardware=HARDWARE,
                               tiers=hw.load_tiers(), os_name="Windows", python="python", wait_seconds=3, **kw)

    def test_ollama_is_installed_with_winget_and_started(self):
        system = FakeSystem(self.repo, which={"winget": "winget"})
        system.ollama_exe = self.dir / "Programs" / "Ollama" / "ollama.exe"
        system.pulled = lambda tag: self.stub.models.append(tag)
        setup = self.not_running_setup(system, yes=True, run_tests=False)
        system.on_start = lambda: setattr(setup, "running", True)
        with mock.patch.dict("os.environ", {"LOCALAPPDATA": str(self.dir)}):
            setup.run()
        self.assertIn(WINGET_OLLAMA, system.calls)
        self.assertEqual(system.started, [[str(system.ollama_exe), "serve"]])
        self.assertIn("[done] ollama: started", self.text())
        self.assertIn([str(system.ollama_exe), "pull", "stub-embed:1b"], system.calls)

    def test_linux_only_shows_the_official_command(self):
        system = FakeSystem(self.repo)
        setup = self.not_running_setup(system, yes=True, run_tests=False)
        setup.os_name = "Linux"
        setup.run()
        self.assertFalse(any("curl" in " ".join(c) or "sudo" in " ".join(c) for c in system.calls))
        self.assertIn("curl -fsSL https://ollama.com/install.sh | sh", self.text())
        self.assertIn("administrator rights", self.text())

    def test_a_real_email_is_flagged_without_showing_it(self):
        system = FakeSystem(self.repo, which={"git": "git", "ollama": "ollama"}, files=[self.repo / ".git"],
                            git={"core.hooksPath": ".githooks", "user.email": "real.person@example.com"})
        self.setup(system, run_tests=False, pull_models=False).run()
        self.assertIn("not a GitHub noreply address", self.text())
        self.assertNotIn("real.person", self.text())

    def test_model_flag_fixes_the_chat_model(self):
        system = FakeSystem(self.repo, which={"ollama": "ollama"})
        self.setup(system, model="stub-big:9b", ask=lambda q: False, run_tests=False).run()
        self.assertEqual(load_overrides(self.vault.root)["chat_model"], "stub-big:9b")
        self.assertIn("not done: download it: ollama pull stub-big:9b", self.text())

    def test_low_disk_space_is_reported(self):
        system = FakeSystem(self.repo, which={"ollama": "ollama"}, free=0.5)
        self.setup(system, ask=lambda q: False, run_tests=False).run()
        self.assertIn("[TODO] device: only 0.5 GB free", self.text())

    def test_cli_passes_the_options(self):
        with mock.patch.object(cli, "PcSetup") as fake, contextlib.redirect_stdout(io.StringIO()):
            fake.return_value.run.return_value = 0
            code = cli.main(["setup", "--check", "--model", "qwen3:4b", "--no-models", "--vault", str(self.dir / "v")])
        self.assertEqual(code, 0)
        kwargs = fake.call_args.kwargs
        self.assertEqual((kwargs["check_only"], kwargs["model"], kwargs["pull_models"], kwargs["yes"]),
                         (True, "qwen3:4b", False, False))


if __name__ == "__main__":
    unittest.main()
