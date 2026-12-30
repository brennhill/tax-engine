"""Re-signing law files must never silently change a closed vintage."""
import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class FrozenVintages(unittest.TestCase):
    def test_locked_files(self):
        manifest = json.loads((ROOT / ".audit/frozen-2025.json").read_text(encoding="utf-8"))
        self.assertIn("uv.lock", manifest["files"])
        for name, digest in manifest["files"].items():
            with self.subTest(path=name):
                self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), digest)
