import unittest
import json
from copy import deepcopy
from pic2gtk.core.models import import_css,emit,qualify
from pic2gtk.export.border_shadow import alternative_css
from pic2gtk.export.compact import with_selector,seed_and_selector
from pic2gtk.storage.store import Store
from pic2gtk.rendering.pixels import png_bytes
from tests.unit.test_storage import fixture
import tempfile
from pathlib import Path

STOPS=[(i*6, 40+i*7, 140-i*5) for i in range(16)]
HEADER='widget.example:active,\nwidget.example:selected'
def long_css(shadow=False):
    depth=2 if shadow else 1
    sides=[f'inset {depth}px 0 0 rgba(220, 180, 90, 0.4)',f'inset 0 -{depth}px 0 rgba(220, 180, 90, 0.4)',f'inset -{depth}px 0 0 rgba(220, 180, 90, 0.4)',f'inset 0 {depth}px 0 rgba(220, 180, 90, 0.4)']
    if shadow:sides.append('inset 0 0 0 1px rgba(90, 140, 180, 0.8)')
    return HEADER+' {\nbackground-color: transparent;\nbackground-image: linear-gradient(180deg, '+', '.join(f'rgba({r}, {g}, 70, 0.6) {pos}%' for pos,r,g in STOPS)+');\n'+('' if shadow else 'border: 1px solid rgba(90, 140, 180, 0.8);\n')+'border-radius: 3px;\nbox-shadow: '+', '.join(sides)+';\n}'

class FrameTests(unittest.TestCase):
    def test_long_user_seed(self):
        for shadow in (False,True):
            notes=[];css=long_css(shadow)
            with self.assertRaises(ValueError):import_css(css,(70,76,4))
            m=import_css(css,(70,76,4),normalize_seed=True,notes=notes)
            self.assertTrue(qualify(emit(m)))
            self.assertAlmostEqual(m['radius'][0],300/76)
            self.assertAlmostEqual(m['radius'][1],300/70)
            self.assertEqual(m['border']['width'],1)
            self.assertEqual(m['border']['color'],[90,140,180,204])
            self.assertLessEqual(len(m['layers'][0]['stops']),5)
            self.assertEqual(len(m['shadows']),1)
            self.assertTrue(any('16 →' in n for n in notes))
            self.assertTrue(any('Pixel radius' in n for n in notes))
    def test_analytic_comments_and_selector(self):
        raw='/* Estimate */\n'+long_css()+'\n/* End */'
        seed,label=seed_and_selector(raw)
        self.assertEqual(label,HEADER)
        self.assertTrue(qualify(emit(import_css(seed,(70,76,4),normalize_seed=True))))
        self.assertTrue(qualify(emit(import_css(raw,(70,76,4),normalize_seed=True))))
    def test_job_accepts_long_css(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'memory.sqlite3','source-only')
            _,frame=fixture()
            for shadow in (False,True):
                jid=store.create(png_bytes(frame),'long-seed',32,1,127,{'mode':'source-only'},seed_css=long_css(shadow),remember=False)
                j=store.job(jid)
                self.assertEqual(j['output_selector'],HEADER)
                self.assertIn('16 →',j['warm_provenance'])
                with store.tx() as c:
                    cfg=json.loads(c.execute('SELECT config FROM jobs WHERE id=?',(jid,)).fetchone()[0])
                self.assertTrue(cfg['warm']['user_seed'])
                self.assertFalse(cfg['warm'].get('optional',False))
                self.assertTrue(qualify(emit(cfg['warm']['model'])))
    def test_translation_keeps_source(self):
        m=import_css('ABC {border:1px solid #3399ff; border-radius: 4%; box-shadow: inset 1px 0 0 rgba(220,180,90,0.4), inset 0 -1px 0 rgba(220,180,90,0.4);}',None)
        before=deepcopy(m);css=with_selector(alternative_css(m),HEADER)
        self.assertEqual(m,before)
        self.assertTrue(css.startswith(HEADER))
        self.assertNotIn('    border:',css)
        self.assertIn('inset 2px 0 0 ',css);self.assertIn('inset 0 -2px 0 ',css)
        self.assertTrue(css.rstrip().endswith('inset 0 0 0 1px rgba(51, 153, 255, 1);\n}'))
        self.assertIn('border-width: 0px;',alternative_css(m,True))
    def test_invalid_still_rejected(self):
        for css in ('x {background-image: url(test.png);}','x {border-radius: -3px;}','x {background-image:linear-gradient(180deg,rgba(0,0,0,1) 90%,rgba(0,0,0,1) 10%);}','x {background-image:linear-gradient(180deg,rgb(999,0,0) 0%,rgb(0,0,0) 100%); }'):
            with self.subTest(css=css),self.assertRaises(ValueError):
                import_css(css,(70,76,4),normalize_seed=True)
