"""Encrypted person packs (P6-1). Needs `cryptography` (chatsim setup installs it into .venv); skipped without it."""
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
from chatsim import pack
from chatsim.cli import main
from chatsim.store import Vault
from samples import ME, ME_LINES, OTHER, THEM_LINES, synthetic_line_pc

try:
    import cryptography  # noqa: F401
    HAVE_CRYPTOGRAPHY = True
except ImportError:
    HAVE_CRYPTOGRAPHY = False

PASS = "correct horse battery"


def run(*argv, passwords=()):
    out, err = io.StringIO(), io.StringIO()
    feed = iter(passwords)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
            mock.patch("getpass.getpass", lambda prompt="": next(feed)):
        code = main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


@unittest.skipUnless(HAVE_CRYPTOGRAPHY, "cryptography is not installed (chatsim setup installs it into .venv)")
class PackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        kdf = mock.patch.dict(pack.KDF, {"n": 2 ** 14})          # fast keys for tests; real packs use 2^17
        kdf.start()
        self.addCleanup(kdf.stop)
        self.a, self.b = Vault(self.dir / "a"), Vault(self.dir / "b")
        self.import_into(self.a, days=12)
        self.out = self.dir / "usb" / "friend.cpack"

    def import_into(self, vault, days):
        export = self.dir / f"export-{days}.txt"
        export.write_text(synthetic_line_pc(days=days), encoding="utf-8")
        code, out, err = run("import", export, "--me", ME, "--vault", vault.root)
        self.assertEqual((code, err), (0, ""), out)

    def test_round_trip_into_a_new_vault(self):
        res = pack.make_pack(self.a, OTHER, self.out, PASS)
        self.assertEqual(res["messages"], len(self.a.load_messages(OTHER)))
        got = pack.unpack(self.b, self.out, PASS)
        self.assertEqual((got["person"], got["new"]), (OTHER, True))
        self.assertEqual(self.b.load_messages(OTHER), self.a.load_messages(OTHER))
        meta_a, meta_b = self.a.load_meta(OTHER), self.b.load_meta(OTHER)
        for key in ("display_name", "me_name", "participants", "parser", "redaction_profile", "counts"):
            self.assertEqual(meta_a[key], meta_b[key])
        self.assertEqual(meta_b["imports"][-1]["format"], "pack")

    def test_wrong_passphrase_saves_nothing(self):
        pack.make_pack(self.a, OTHER, self.out, PASS)
        with self.assertRaises(pack.PackError) as ctx:
            pack.unpack(self.b, self.out, "not the right one")
        self.assertIn("Wrong passphrase", str(ctx.exception))
        self.assertFalse(self.b.root.exists())

    def test_a_changed_byte_is_detected(self):
        pack.make_pack(self.a, OTHER, self.out, PASS)
        data = bytearray(self.out.read_bytes())
        for position in (len(data) - 5, data.index(b'"cipher"') + 3):      # in the encrypted part, in the header
            changed = bytearray(data)
            changed[position] ^= 0x01
            self.out.write_bytes(bytes(changed))
            with self.assertRaises(pack.PackError):
                pack.unpack(self.b, self.out, PASS)
        self.assertFalse(self.b.root.exists())

    def test_merges_into_a_saved_person_without_duplicates(self):
        self.import_into(self.b, days=6)
        partial = len(self.b.load_messages(OTHER))
        pack.make_pack(self.a, OTHER, self.out, PASS)
        got = pack.unpack(self.b, self.out, PASS)
        full = len(self.a.load_messages(OTHER))
        self.assertEqual((got["new"], got["added"], got["total"]), (False, full - partial, full))
        self.assertEqual(self.b.load_messages(OTHER), self.a.load_messages(OTHER))
        again = pack.unpack(self.b, self.out, PASS)
        self.assertEqual((again["added"], again["total"]), (0, full))

    def test_the_note_travels_and_a_merge_keeps_this_pcs_note(self):
        self.a.set_note(OTHER, "大學同學")                                   # invented
        pack.make_pack(self.a, OTHER, self.out, PASS)
        pack.unpack(self.b, self.out, PASS)
        self.assertEqual(self.b.load_meta(OTHER)["note"], "大學同學")          # a new person: copied
        self.b.set_note(OTHER, "")
        pack.unpack(self.b, self.out, PASS)
        self.assertEqual(self.b.load_meta(OTHER)["note"], "大學同學")          # merged, this PC had none: taken
        self.b.set_note(OTHER, "高中同學")
        pack.unpack(self.b, self.out, PASS)
        self.assertEqual(self.b.load_meta(OTHER)["note"], "高中同學")          # this PC's own note stays

    def test_the_file_holds_no_readable_chat_or_names(self):
        pack.make_pack(self.a, OTHER, self.out, PASS)
        raw = self.out.read_bytes()
        for text in ME_LINES + THEM_LINES + (ME, OTHER):
            self.assertNotIn(text.encode("utf-8"), raw)

    def test_refused_places(self):
        repo = self.dir / "repo"
        (repo / ".git").mkdir(parents=True)
        with self.assertRaises(pack.PackError):
            pack.make_pack(self.a, OTHER, repo / "x.cpack", PASS)
        work = self.dir / "OneDrive - Some Company"
        with self.assertRaises(pack.PackError):
            pack.make_pack(self.a, OTHER, work / "x.cpack", PASS)
        with mock.patch.dict(os.environ, {"OneDriveCommercial": str(self.dir / "WorkCloud")}):
            self.assertTrue(pack.company_cloud_folder(self.dir / "WorkCloud" / "x.cpack"))
        self.assertFalse(pack.company_cloud_folder(self.dir / "OneDrive" / "x.cpack"))   # personal OneDrive
        pack.make_pack(self.a, OTHER, self.out, PASS)
        with self.assertRaises(pack.PackError):                                        # no silent overwrite
            pack.make_pack(self.a, OTHER, self.out, PASS)
        with self.assertRaises(pack.PackError):
            pack.make_pack(self.a, OTHER, self.dir / "y.cpack", "short")

    def test_the_index_travels_only_to_the_same_embedding_model(self):
        (self.a.person_dir(OTHER) / "index.sqlite").write_bytes(b"not really sqlite")
        with mock.patch.object(pack.EmbeddingIndex, "info", return_value={"model": "emb:1", "dim": 4, "items": {}}):
            pack.make_pack(self.a, OTHER, self.out, PASS)
        got = pack.unpack(self.b, self.out, PASS, embedding_model="emb:2")
        self.assertIn("not copied", got["index"])
        self.assertFalse((self.b.person_dir(OTHER) / "index.sqlite").exists())
        c = Vault(self.dir / "c")
        got = pack.unpack(c, self.out, PASS, embedding_model="emb:1")
        self.assertIn("index copied", got["index"])
        self.assertEqual((c.person_dir(OTHER) / "index.sqlite").read_bytes(), b"not really sqlite")

    def test_cli_pack_and_unpack(self):
        code, out, err = run("pack", OTHER, "--out", self.out, "--vault", self.a.root, passwords=[PASS, PASS])
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn(f"packed {OTHER}", out)
        code, out, err = run("unpack", self.out, "--person", "copy-1", "--vault", self.b.root, passwords=[PASS])
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("person id: copy-1 (new person)", out)
        self.assertEqual(self.b.load_meta("copy-1")["id"], "copy-1")
        for text in ME_LINES + THEM_LINES + (PASS,):
            self.assertNotIn(text, out)
        code, _, err = run("pack", OTHER, "--out", self.dir / "z.cpack", "--vault", self.a.root,
                           passwords=[PASS, PASS + "!"])
        self.assertEqual(code, 2)
        self.assertIn("differ", err)
        self.assertFalse((self.dir / "z.cpack").exists())
        code, _, err = run("pack", OTHER, "--out", self.dir / "z.cpack", "--vault", self.a.root, passwords=["short", "short"])
        self.assertIn("at least", err)


class WithoutCryptographyTests(unittest.TestCase):
    def test_clear_message_when_the_package_is_missing(self):
        with mock.patch.dict("sys.modules", {"cryptography": None, "cryptography.exceptions": None}):
            with self.assertRaises(pack.PackError) as ctx:
                pack._crypto()
        self.assertIn("setup", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
