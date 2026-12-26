"""Alpha geometry tests: exact support, geometry bounds, full native accounting.
FakeScreen tests check contracts only, not native visual quality.
"""
import copy,json,tempfile,unittest
from pathlib import Path
import numpy as np
from pic2gtk.core.integrity import encode,sha
from pic2gtk.core.models import emit,qualify,validate
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.validation.synthetic_corpus import model,radial,linear
from pic2gtk.rendering.forward import render,coordinate
from pic2gtk.reconstruction.infer import ImageEvidence
from pic2gtk.reconstruction.search import search
from pic2gtk.reconstruction.geometry import Box,AlphaGeometry
from pic2gtk.validation.padding_study import aligned
from pic2gtk.storage.store import Store,png_decode
from pic2gtk.storage.state import Session,Paused
from pic2gtk.server.jobs import run_chain
from pic2gtk.storage.audit import check_state,audit
from tests.unit.test_storage import FakeScreen

class PaddingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=model([0,0,0,0],[radial([44,39,48,53],[[0,[240,80,40,255]],[31,[120,60,220,130]],[69,[0,0,0,0]]])])
        cls.t=render(cls.m,15,14,quantized=True);cls.pad=np.pad(cls.t,((2,1),(3,2),(0,0)));cls.rt={'mode':'source-only','gtk':'fake-offline','manifest':'p31-test-only'}
    def test_exact_alpha_bounds_and_faint_shadow(self):
        t=np.zeros((8,9,4),np.uint8);t[2:5,3:7,3]=255;t[6,1,3]=1;b=Box.of(t);self.assertEqual((b.x,b.y,b.w,b.h),(1,2,6,5));self.assertTrue(b.active);self.assertEqual(b.crop(t)[4,0,3],1)
    def test_original_dimensions_and_alignment(self):
        t=self.pad.copy();b=Box.of(t);g=AlphaGeometry(ImageEvidence(t));self.assertEqual(g.box,b);self.assertTrue(np.array_equal(g.crop.target,b.crop(t)));self.assertTrue(np.array_equal(self.pad,t));self.assertEqual(t.shape,self.pad.shape)
    def test_geometry_projection(self):
        b=Box(3,2,15,14,20,17);m=b.lift(self.m);l=self.m['layers'][0];q=m['layers'][0];self.assertTrue(np.allclose(coordinate(l,15,14,(0,0,15,14)),coordinate(q,20,17,(0,0,20,17))[2:16,3:18],atol=1e-5));self.assertTrue(qualify(emit(m)))
    def test_refuse_nontransportable_models(self):
        b=Box(3,2,15,14,20,17)
        variants=[]
        for k,v in [('bg',[0,0,0,1]),('radius',[25,25]),('border',dict(width=1,color=[0,0,0,255])),('shadows',[dict(geometry=[0,1,2,0],color=[0,0,0,128],inset=True)]),('layers',[linear(0,[[0,[1,2,3,4]],[100,[0,0,0,0]]])])]:
            x=copy.deepcopy(self.m);x[k]=v;variants.append(x)
        for m in variants:self.assertIsNone(b.lift(m))
        self.assertIsNone(Box(10,10,2,2,200,200).radial([8,8,50,50]))
    def test_degenerate_support(self):
        t=np.zeros((6,6,4),np.uint8);t[3,1:5,3]=255;self.assertFalse(Box.of(t).active);self.assertIsNone(AlphaGeometry(ImageEvidence(t)).crop)
    def test_seed_budget_and_both_spaces(self):
        g=AlphaGeometry(ImageEvidence(self.pad));rows,n=g.seed_shortlist(set(),18);self.assertLessEqual(len(rows),18);self.assertEqual(len({r[2] for r in rows}),len(rows));self.assertTrue(any(r[1]=='seed-alpha-radial' for r in rows));self.assertTrue(any(r[1]!='seed-alpha-radial' for r in rows));self.assertGreaterEqual(n,len(rows));[qualify(r[2]) for r in rows]
    def test_no_padding_parity(self):
        t=render(model([40,90,120,255],[linear(180,[[0,[240,230,200,190]],[100,[10,20,50,5]]])]),9,8,quantized=True)
        a,_=search(FakeScreen(),t,96,73);b,_=search(FakeScreen(),t,96,73,alpha_aware=True)
        self.assertIsNone(b['alpha_geometry']);self.assertEqual((a['css_sha256'],a['frame_sha256'],a['physical'],a['policy_stats']['dispatches']),(b['css_sha256'],b['frame_sha256'],b['physical'],b['policy_stats']['dispatches']))
    def test_full_frame_scoring_and_alignment(self):
        f=self.pad.copy();f[0,0,3]=5;d=aligned(self.pad,f,[3,2,15,14]);self.assertEqual(d['aligned_l1'],0);self.assertEqual(d['padding_l1'],5);self.assertEqual(d['full_l1'],5)
    def test_persistent_padding_resume(self):
        t=png_decode(png_bytes(self.pad));raw=png_bytes(self.pad);target=t.copy();cap=224
        a,f=search(FakeScreen(),t,cap,127,alpha_aware=True)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'memory.sqlite3';s=Store(path,'source-only');j=s.create(raw,'padded',cap,1,127,self.rt,remember=False);owner='unit';self.assertEqual(s.claim(owner,self.rt),('chain',j,0));s.pause(j);self.assertIsNone(run_chain(s,FakeScreen(),self.rt,j,0,owner));self.assertTrue(s.job(j)['alpha_geometry']['active'])
            s=Store(path,'source-only');s.resume(j,self.rt);self.assertEqual(s.claim(owner,self.rt),('chain',j,0));r=run_chain(s,FakeScreen(),self.rt,j,0,owner);self.assertEqual((r['css_sha256'],r['frame_sha256'],r['physical'],r['policy_stats']['lane_physical']),(a['css_sha256'],a['frame_sha256'],a['physical'],a['policy_stats']['lane_physical']));self.assertTrue(np.array_equal(t,target));self.assertEqual(s.job(j)['best']['l1'],a['l1']);self.assertEqual(audit(s)['status'],'PASS')
            if s.job(j)['chains'][0]['stop']=='budget':
                s.resume(j,self.rt,64);self.assertEqual(s.claim(owner,self.rt),('chain',j,0));q=run_chain(s,FakeScreen(),self.rt,j,0,owner);self.assertLessEqual(q['l1'],a['l1']);self.assertLessEqual(q['physical'],cap+64);self.assertEqual(audit(s)['status'],'PASS')
