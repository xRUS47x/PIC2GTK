"""Presentation rules, opaque selectors and bounded conservative proposals."""
import json
import tempfile
import unittest
from pathlib import Path
from copy import deepcopy
from pic2gtk.core.models import import_css,emit,qualify
from pic2gtk.export.compact import (seed_and_selector,with_selector,compact_css,
                                    proposals,build_presentation,DEFAULT_SELECTOR)
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.storage.store import Store
from pic2gtk.server.jobs import run_chain
from tests.unit.test_storage import fixture,FakeScreen

RUBBER='''ABC { background-color: rgba(0,0,0,0);
background-image: linear-gradient(0deg, rgba(80,140,60,0.4) 0%, rgba(80,139,60,0.4) 50%, rgba(80,140,60,0.4) 100%);
border: 1px solid #749251; }'''

class CompactTests(unittest.TestCase):
    def test_selectors(self):
        for seed,explicit,expected,has_seed in (
            ('','',DEFAULT_SELECTOR,False),('.rubberband','','.rubberband',False),
            ('.rubberband {}','','.rubberband',False),('ABC { border: 0; }','','ABC',True),
            ('ABC { border: 0; }','.rubberband','.rubberband',True),
            ('button:hover { border: 0; }','','button:hover',True),
            ('','.rubberband','.rubberband',False)):
            with self.subTest(seed=seed,explicit=explicit):
                css,name=seed_and_selector(seed,explicit)
                self.assertEqual(name,expected);self.assertEqual(bool(css),has_seed)
        for bad in ('@import x','a { } b { }','a; b','a\x00b'):
            with self.assertRaises(ValueError):seed_and_selector('',bad)

    def test_flat_candidate_and_strong_gradient(self):
        m=import_css(RUBBER,None);original=deepcopy(m)
        self.assertTrue(qualify(emit(m)))
        css=with_selector(compact_css(next(proposals(m))),'.rubberband')
        self.assertEqual(css,'.rubberband {\n    background-color: rgba(80, 140, 60, 0.4);\n    border: 1px solid #749251;\n}\n')
        self.assertEqual(m,original)
        strong=import_css('ABC {background-image:linear-gradient(180deg,rgba(0,0,0,1) 0%, rgba(255,255,255,1) 100%);}',None)
        self.assertEqual(list(proposals(strong)),[])
        self.assertIn('linear-gradient',compact_css(strong))

    def test_compact_seed_roundtrip(self):
        m=import_css('ABC { background-image: linear-gradient(rgba(80, 140, 60, 0.4), rgba(80, 140, 60, 0.4)); border: 1px solid #749251; }',None)
        self.assertEqual(m,import_css(with_selector(compact_css(m),'.rubberband'),None))
        self.assertTrue(qualify(emit(m)))
        m=import_css('ABC {background-image:linear-gradient(90deg,rgba(0,0,0,1),rgba(100,100,100,1),rgba(255,255,255,1));}',None)
        self.assertEqual([p for p,c in m['layers'][0]['stops']],[0,50,100])

    def test_persistence_and_fallback_without_native(self):
        _,target=fixture()
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'memory.sqlite3';store=Store(path,'source-only');n=FakeScreen();rt=dict(mode='source-only',manifest='test')
            jid=store.create(png_bytes(target),'unit',32,1,127,rt,seed_css='.rubberband',remember=False)
            with store.tx() as c:
                cfg=json.loads(c.execute('SELECT config FROM jobs WHERE id=?',(jid,)).fetchone()[0])
            self.assertIsNone(cfg['warm']);self.assertEqual(cfg['output_selector'],'.rubberband')
            self.assertEqual(store.claim('unit',rt),('chain',jid,0))
            run_chain(store,n,rt,jid,0,'unit')
            store=Store(path,'source-only');j=store.job(jid)
            self.assertFalse(j['best']['compact']);self.assertEqual(j['best']['compact_draws'],0)
            for name in ('compact.css','full.css'):
                self.assertTrue(store.artifact(jid,name)[0].startswith(b'.rubberband {'))
            self.assertTrue(store.artifact(jid,'best.css')[0].startswith(b'button.pic2gtk {'))
            other=store.create(png_bytes(target),'default',32,1,127,rt,remember=False)
            self.assertEqual(store.job(other)['output_selector'],DEFAULT_SELECTOR)
