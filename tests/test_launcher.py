"""The launchers (decision D44): run_chatsim.py picks the Python, chatsim.bat is the only batch file."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("run_chatsim", ROOT / "run_chatsim.py")
run_chatsim = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_chatsim)       # the __main__ block does not run


class VenvChoiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.scripts = self.root / ".venv" / "Scripts"
        self.scripts.mkdir(parents=True)

    def choose(self, argv, env=None, executable="C:/Python/python.exe", prefix="C:/Python"):
        return run_chatsim.venv_python(self.root, argv, env or {}, executable, prefix)

    def test_a_working_venv_runs_the_command(self):
        (self.scripts / "python.exe").write_bytes(b"")
        (self.scripts / "pythonw.exe").write_bytes(b"")
        self.assertEqual(self.choose(["stats", "x"]), self.scripts / "python.exe")
        self.assertEqual(self.choose(["gui"], executable="C:/Python/pythonw.exe"), self.scripts / "pythonw.exe")

    def test_uninstall_and_the_switch_off_stay_with_this_python(self):
        (self.scripts / "python.exe").write_bytes(b"")
        self.assertIsNone(self.choose(["uninstall", "--check"]))
        self.assertIsNone(self.choose(["stats"], env={"CHATSIM_NO_VENV": "1"}))
        self.assertIsNone(self.choose(["stats"], prefix=str(self.root / ".venv")))

    def test_no_or_a_broken_venv_uses_this_python(self):
        self.assertIsNone(self.choose(["stats"]))       # Scripts without python.exe, e.g. a half-deleted .venv


class OneLauncherTests(unittest.TestCase):
    def test_chatsim_bat_is_the_only_launcher(self):
        self.assertEqual(sorted(p.name for p in ROOT.glob("*.bat")), ["chatsim.bat"])
        self.assertEqual(list(ROOT.glob("*.sh")), [])

    def test_chatsim_bat_keeps_crlf_and_offers_each_way_in(self):
        raw = (ROOT / "chatsim.bat").read_bytes()
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))     # cmd.exe misreads goto labels in LF files
        text = raw.decode("utf-8")
        for needed in ("run_chatsim.py\" gui %*", "pyw -3", "py -3", "exist \"%~f1\""):
            self.assertIn(needed, text)


if __name__ == "__main__":
    unittest.main()
