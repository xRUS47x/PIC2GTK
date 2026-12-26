"""Layout, isolation and native-memory migration contract."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pic2gtk.core.paths import ROOT, safe_output
from pic2gtk.server.http import data_dir
from pic2gtk.storage.store import Store, make_winner, png_decode
from pic2gtk.storage.state import member_out
from pic2gtk.server.jobs import runtime_of
from pic2gtk.reconstruction.search import Member
from pic2gtk.core.models import emit
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.optimization.optimize import l1
from tests.unit.test_storage import FakeScreen, fixture

class ArchitectureTests(unittest.TestCase):
    def test_portable_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            with patch('pic2gtk.server.http.ROOT',root),patch('pic2gtk.core.paths.ROOT',root):
                self.assertEqual(data_dir('canonical-pair'),root/'data/memory')
                self.assertEqual(data_dir('source-only'),root/'data/memory-screen')
                self.assertEqual(safe_output(root/'data/runtime/qa'),root/'data/runtime/qa')
                with self.assertRaises(ValueError):safe_output(root/'runtime/qa')
                with self.assertRaises(ValueError):data_dir('canonical-pair',root.parent/'outside')
                p=root/'data/runtime/unsafe';p.symlink_to(root.parent,target_is_directory=True)
                with self.assertRaises(ValueError):safe_output(p/'qa')


