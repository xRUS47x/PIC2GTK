"""Inject real subprocess faults without GTK or display access."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pic2gtk.rendering import isolation as iso
from pic2gtk.rendering.native import Native

class StartupTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.pool=iso.IsolatedDraws(lambda *_: self.fail('unexpected fallback'),'3.24','1')
        self.addCleanup(self.pool.close)
        self.pool.path=self.root/'helper'

    def helper(self,body):
        self.pool.path.write_text("""#!/usr/bin/env python3
import sys,struct
from pathlib import Path
def send(data):
    sys.stdout.buffer.write(struct.pack('<BI',0,len(data))+data)
    sys.stdout.buffer.flush()
"""+body)
        self.pool.path.chmod(0o700)

    def test_transient_then_ready(self):
        self.helper("""flag=Path(__file__).with_name('count')
n=int(flag.read_text()) if flag.exists() else 0
flag.write_text(str(n+1))
if n<2:sys.exit([20,24][n])
send(b'3.24|1')
size,w,h=struct.unpack('<III',sys.stdin.buffer.read(12))
assert sys.stdin.buffer.read(size)==b'opaque'
send(bytes(w*h*4)+struct.pack('<QQQ',10,20,30))
""")
        f=self.pool.draw('opaque',2,3,cold=True)
        self.assertEqual(f.shape,(3,2,4))
        self.assertEqual((self.pool.starts,self.pool.retries,self.pool.start_failures),(3,2,2))
        self.assertFalse(self.pool.children)

    def test_truncated_telemetry(self):
        self.helper("""send(b'3.24|1')
size,w,h=struct.unpack('<III',sys.stdin.buffer.read(12))
sys.stdin.buffer.read(size)
send(bytes(w*h*4+23))
""")
        with self.assertRaisesRegex(RuntimeError,'frame size'):
            self.pool.draw('opaque',2,3,cold=True)
        self.assertEqual(self.pool.starts,1)

    def test_bounded_and_reaped(self):
        self.helper("sys.exit(24)")
        with self.assertRaises(iso.StartupError) as caught:self.pool.draw('x',1,1)
        self.assertEqual(caught.exception.phase,'event_drain')
        self.assertEqual(self.pool.starts,3)
        self.assertFalse(self.pool.children)
        self.assertEqual(caught.exception.rc,24)

    def test_theme_fatal(self):
        self.helper('sys.exit(25)')
        with self.assertRaisesRegex(iso.StartupError,'phase=theme'):self.pool.draw('x',1,1)
        self.assertEqual(self.pool.starts,1)

    def test_identity_fatal(self):
        self.helper("send(b'wrong')")
        with self.assertRaisesRegex(iso.StartupError,'runtime differs'):self.pool.draw('x',1,1)
        self.assertEqual(self.pool.starts,1)

    def test_no_retry_after_dispatch(self):
        self.helper("send(b'3.24|1')\nsys.stdin.buffer.read(12)\nsys.exit(24)")
        with self.assertRaises(EOFError):self.pool.draw('x',1,1)
        self.assertEqual(self.pool.starts,1)
        self.assertFalse(self.pool.children)

    def test_accounting(self):
        import numpy as np
        n=Native.__new__(Native)
        n.seconds=n.physical=0
        n.exporter=lambda css:(css,None)
        n.isolation=self.pool
        fail=iso.StartupError('theme',25,1,'test')
        with patch('pic2gtk.rendering.native.qualify'),patch('pic2gtk.rendering.native.body',return_value=''):
            with patch.object(self.pool,'draw',side_effect=[fail,np.zeros((1,1,4)),fail]):
                for count in (0,1):
                    with self.assertRaises(iso.StartupError):n.css_frame('x',1,1,cold=True)
                    self.assertEqual(n.physical,count)

