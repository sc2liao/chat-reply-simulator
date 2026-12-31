import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
from chatsim import hw
from chatsim.settings import (DEFAULTS, SettingsError, load_overrides, load_settings, ollama_keep_alive, parse_value,
                              set_value, set_values)

TIERS = hw.load_tiers()


class HardwareTests(unittest.TestCase):
    def test_parse_nvidia_smi(self):
        out = "NVIDIA GeForce RTX 3060, 12288\nNVIDIA RTX A2000, 6138\n\nnot a gpu line\n"
        self.assertEqual(hw.parse_nvidia_smi(out),
                         [{"name": "NVIDIA GeForce RTX 3060", "vram_gb": 12.0}, {"name": "NVIDIA RTX A2000", "vram_gb": 6.0}])

    def test_nvidia_smi_runs_without_a_console_window(self):
        calls = []

        def fake_run(cmd, **kw):
            calls.append(kw)
            return subprocess.CompletedProcess(cmd, 0, stdout="NVIDIA GeForce RTX 3060, 12288\n", stderr="")
        with mock.patch.object(hw.subprocess, "run", fake_run):
            self.assertEqual(hw.nvidia_gpus(), [{"name": "NVIDIA GeForce RTX 3060", "vram_gb": 12.0}])
        self.assertEqual(calls[0]["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
        with mock.patch.object(hw.subprocess, "run", side_effect=FileNotFoundError):     # no nvidia-smi
            self.assertEqual(hw.nvidia_gpus(), [])

    def test_tier_table_in_the_repo(self):
        names = [t["name"] for t in TIERS["tiers"]]
        self.assertEqual(names, ["xl", "l", "m", "s", "xs"])
        self.assertTrue(all("examples" in t and "chat_model" in t for t in TIERS["tiers"]))
        self.assertTrue(TIERS["embedding_model"])

    def test_choose_tier(self):
        def tier(ram, vram=0.0):
            return hw.choose_tier({"ram_gb": ram, "max_vram_gb": vram}, TIERS)["name"]
        self.assertEqual(tier(64), "xl")                 # RAM alone can reach a tier that also lists a GPU limit
        self.assertEqual(tier(16, 24), "xl")
        self.assertEqual(tier(16, 12), "l")
        self.assertEqual(tier(15.7), "m")                # 16 GB PC without NVIDIA GPU
        self.assertEqual(tier(11.8), "m")                # 12 GB PC: the OS reports a little less than installed
        self.assertEqual(tier(11.4), "s")
        self.assertEqual(tier(29.6), "xl")               # 32 GB PC with 2 GB taken by an integrated GPU
        self.assertEqual(tier(8, 6), "m")
        self.assertEqual(tier(8), "s")
        self.assertEqual(tier(4), "xs")
        self.assertEqual(tier(None), "xs")               # RAM unknown
        self.assertIn("RAM", hw.choose_tier({"ram_gb": 16, "max_vram_gb": 0}, TIERS)["reason"])

    def test_forced_tier(self):
        self.assertEqual(hw.choose_tier({"ram_gb": 64}, TIERS, forced="s")["chat_model"], TIERS["tiers"][3]["chat_model"])
        with self.assertRaises(ValueError):
            hw.choose_tier({"ram_gb": 64}, TIERS, forced="huge")

    def test_detect_runs_on_this_pc(self):
        info = hw.detect()
        self.assertIn("os", info)
        self.assertTrue(info["ram_gb"] is None or info["ram_gb"] > 0)
        self.assertIsInstance(info["gpus"], list)


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "vault"

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults_without_a_file(self):
        self.assertEqual(load_settings(self.root), DEFAULTS)
        self.assertFalse(self.root.exists())

    def test_set_and_unset(self):
        set_value(self.root, "chat_model", "qwen3:4b")
        set_value(self.root, "temperature", "0.6")
        self.assertEqual(load_overrides(self.root), {"chat_model": "qwen3:4b", "temperature": 0.6})
        self.assertEqual(load_settings(self.root)["chat_model"], "qwen3:4b")
        set_value(self.root, "chat_model", None)
        self.assertEqual(load_overrides(self.root), {"temperature": 0.6})
        saved = json.loads((self.root / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"temperature": 0.6})

    def test_bad_values(self):
        for key, raw in (("temperature", "hot"), ("temperature", "3"), ("examples", "-1"), ("nope", "1"),
                         ("allow_remote_ollama", "maybe"), ("ollama_url", "not a url")):
            with self.assertRaises(SettingsError, msg=f"{key}={raw}"):
                set_value(self.root, key, raw)
        self.assertEqual(parse_value("allow_remote_ollama", "yes"), True)
        self.assertEqual(parse_value("ollama_url", "http://localhost:11434/"), "http://localhost:11434")

    def test_resource_settings(self):
        set_value(self.root, "cpu_threads", "4")
        set_value(self.root, "keep_alive", "1h")
        self.assertEqual(load_settings(self.root)["cpu_threads"], 4)
        for raw in ("0", "-1", "30s", "10m"):
            self.assertEqual(parse_value("keep_alive", raw), raw)
        for key, raw in (("cpu_threads", "-1"), ("cpu_threads", "999"), ("keep_alive", "forever"),
                         ("keep_alive", "10"), ("keep_alive", "5d")):
            with self.assertRaises(SettingsError, msg=f"{key}={raw}"):
                parse_value(key, raw)
        self.assertEqual((ollama_keep_alive("0"), ollama_keep_alive("-1"), ollama_keep_alive("10m")), (0, -1, "10m"))

    def test_another_machine_needs_an_explicit_ok(self):
        with self.assertRaises(SettingsError) as ctx:
            set_value(self.root, "ollama_url", "http://192.168.1.20:11434")
        self.assertIn("allow_remote_ollama", str(ctx.exception))
        set_value(self.root, "allow_remote_ollama", "true")
        set_value(self.root, "ollama_url", "http://192.168.1.20:11434")
        self.assertEqual(load_settings(self.root)["ollama_url"], "http://192.168.1.20:11434")
        with self.assertRaises(SettingsError):                       # cannot withdraw the OK while it is used
            set_value(self.root, "allow_remote_ollama", "false")

    def test_several_settings_in_one_write(self):
        # The OK and the address change together, in either order (the window and the web page save a form).
        set_values(self.root, {"ollama_url": "http://192.168.1.20:11434", "allow_remote_ollama": "true"})
        self.assertEqual(load_settings(self.root)["ollama_url"], "http://192.168.1.20:11434")
        set_values(self.root, {"allow_remote_ollama": None, "ollama_url": None})
        self.assertEqual(load_overrides(self.root), {})
        with self.assertRaises(SettingsError):                       # one wrong value: nothing is written
            set_values(self.root, {"temperature": "0.5", "ollama_url": "http://192.168.1.20:11434"})
        with self.assertRaises(SettingsError):
            set_values(self.root, {"temperature": "0.5", "colour": "blue"})
        self.assertEqual(load_overrides(self.root), {})

    def test_broken_file(self):
        self.root.mkdir(parents=True)
        (self.root / "settings.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(SettingsError):
            load_settings(self.root)

    def _hand_edited(self, data):
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "settings.json").write_text(json.dumps(data), encoding="utf-8")

    def test_hand_edited_text_is_read_like_the_command_line(self):
        # "false" in quotes is a non-empty string, which Python would count as true: it must mean false
        self._hand_edited({"allow_remote_ollama": "false", "ollama_url": "http://192.168.1.20:11434"})
        with self.assertRaises(SettingsError) as ctx:
            load_settings(self.root)
        self.assertIn("allow_remote_ollama", str(ctx.exception))
        self._hand_edited({"allow_remote_ollama": "false", "examples": "4", "temperature": 1})
        self.assertEqual(load_overrides(self.root), {"allow_remote_ollama": False, "examples": 4, "temperature": 1.0})

    def test_hand_edited_bad_values_are_refused(self):
        for data in ({"allow_remote_ollama": 1}, {"examples": 2.5}, {"examples": True}, {"examples": "abc"},
                     {"temperature": 3}, {"live_turns": 0}, {"chat_model": 7}, {"examples_refresh": "never"}):
            self._hand_edited(data)
            with self.assertRaises(SettingsError, msg=str(data)) as ctx:
                load_settings(self.root)
            self.assertIn("chatsim settings", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
