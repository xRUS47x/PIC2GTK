import tempfile, unittest
from pathlib import Path
import numpy as np
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.core.models import emit
from pic2gtk.reconstruction.search import Member
from pic2gtk.storage.state import member_out
from pic2gtk.storage.store import Store, make_winner, png_decode
from pic2gtk.server.jobs import runtime_of
from pic2gtk.storage.frame_codec import pack_frame
from pic2gtk.validation.quality import assess
from tests.unit.test_storage import FakeScreen, fixture

class RC5Tests(unittest.TestCase):
    def test_default_opt_in(self):
        from pic2gtk.storage.store import ROOT
        self.assertIn('id="adaptive_math" type="checkbox">', (ROOT/'pic2gtk/web/index.html').read_text())
        self.assertIn("v.get('adaptive_math',False)",(ROOT/'pic2gtk/server/http.py').read_text())
    def test_tail_gate(self):
        t=np.full((10,10,4),255,np.uint8);p=dict(runtime={'mode':'canonical-pair'},cases=[dict(id='case',family='x',seed=73,target=pack_frame(t))]);r=dict(rows=[dict(id='case',structural_l1=3044,adaptive_l1=8162)],scales=[],median_relative_gain=.2,incomplete=0)
        q=assess(p,r);self.assertEqual(q['paired_gate'],'NO_GO');self.assertEqual(len(q['severe']),1);self.assertEqual(q['default'],'structural')
        r['rows'][0].update(structural_l1=1000,adaptive_l1=950);self.assertEqual(assess(p,r)['paired_gate'],'PASS')
        p['runtime']['mode']='source-only';self.assertEqual(assess(p,r)['paired_gate'],'NO_GO')
    def test_near_exact_gate(self):
        t=np.full((10,10,4),255,np.uint8);p=dict(runtime={'mode':'canonical-pair'},cases=[dict(id='case',family='x',seed=73,target=pack_frame(t))]);r=dict(rows=[dict(id='case',structural_l1=1,adaptive_l1=2)],scales=[],median_relative_gain=.0,incomplete=0)
        self.assertFalse(assess(p,r)['severe']);r['scales']=[dict(structural_mae=1.,adaptive_mae=2.)];self.assertEqual(assess(p,r)['paired_gate'],'NO_GO')
