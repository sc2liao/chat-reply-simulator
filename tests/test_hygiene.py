"""Guards against private data ending up in the repository."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN_SUFFIXES = {".jsonl", ".cpack", ".sqlite", ".sqlite3", ".db", ".gguf", ".safetensors"}
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "build", "dist"}


class RepoHygieneTests(unittest.TestCase):
    def test_gitignore_protects_private_data(self):
        lines = {ln.strip() for ln in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()}
        for needed in ("vault/", "persons/", "adapters/", "*.cpack", "*.jsonl", ".env", "settings.local.*"):
            self.assertIn(needed, lines, f".gitignore must contain {needed}")

    def test_no_private_looking_files_in_the_repo(self):
        found = []
        for path in ROOT.rglob("*"):
            rel = path.relative_to(ROOT)
            if any(part in SKIP_DIRS for part in rel.parts) or not path.is_file():
                continue
            suffix = path.suffix.lower()
            if suffix in FORBIDDEN_SUFFIXES or (suffix == ".txt" and "line" in path.name.lower()):
                found.append(str(rel))
        self.assertEqual(found, [], "private-looking files must stay outside the repository")


if __name__ == "__main__":
    unittest.main()
