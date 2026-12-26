"""Fresh-source manifest verification; runtime data must remain outside it."""
import shutil
import tempfile
import unittest
from pathlib import Path
from tools.source_manifest import ROOT, inventory, manifest_bytes, verify

class SourceInventoryTests(unittest.TestCase):
    def make_tree(self, path):
        for name in ('pic2gtk','tests','docs','tools'):
            (path / name).mkdir()
        (path / 'README.md').write_text('Synthetic source\n')
        (path / 'pic2gtk/example.py').write_text('value = 1\n')
        (path / 'SHA256SUMS.txt').write_bytes(manifest_bytes(path))

    def test_tampering_and_unlisted_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_tree(root)
            self.assertEqual(verify(root),2)
            (root/'pic2gtk/example.py').write_text('value = 2\n')
            with self.assertRaises(ValueError):
                verify(root)
            (root/'pic2gtk/example.py').write_text('value = 1\n')
            (root/'pic2gtk/new.py').write_text('pass\n')
            with self.assertRaises(ValueError):
                verify(root)

    def test_runtime_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_tree(root)
            (root/'data').mkdir()
            (root/'data/private.sqlite3').write_bytes(b'local sample')
            self.assertEqual(verify(root),2)

    def test_non_source_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_tree(root)
            (root/'tests/private.png').write_bytes(b'local sample')
            with self.assertRaises(ValueError):
                inventory(root)
