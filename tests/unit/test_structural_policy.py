"""Consolidation regressions: numerical feasibility, region models, fit admission,
long-budget policy, tamper detection and exact original comparison contract."""
import copy
import tempfile
import unittest
from pathlib import Path
import numpy as np
from pic2gtk.core.integrity import load,sha
from pic2gtk.core.models import emit,qualify,validate
from pic2gtk.optimization.parameters import blocks
from pic2gtk.rendering.forward import render
from pic2gtk.optimization.optimize import fit_block
from pic2gtk.core.paths import ROOT
from pic2gtk.storage.frame_codec import unpack_frame
from pic2gtk.reconstruction.infer import ImageEvidence,shortlist,edits
from pic2gtk.reconstruction.regions import boundaries,region_models,optical_models
from pic2gtk.validation.structural_study import evaluate,audit_arm,png_target
from tests.unit.test_structural import FakeNative

from pic2gtk.core.model_builders import model,linear

def cls_boundary():
    return model([24,55,80,255],[linear(90,[[0,[1,20,50,255]],[8,[90,60,30,220]],[16,[180,120,70,100]],[100,[200,220,245,0]]])])

class ConsolidationPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.progress=np.full((15,25,4),255,np.uint8);cls.progress[:,:20,:3]=[60,90,120];cls.progress[:,20:,:3]=[180,160,140]
        # EN.2 solves the pure horizontal step at the initial seed. The isolated
        # off-axis perturbation keeps this dispatch-accounting test non-exact.
        cls.progress[4,5,:3]=[95,65,143];cls.e=ImageEvidence(cls.progress)
        cls.c=dict(w=cls.e.w,h=cls.e.h,seed=127);cls.cfg=dict(budget=192,beam_width=4,epochs=1,runtime=dict(mode='canonical-pair'),policy='adaptive-v3')
        cls.a=evaluate(FakeNative(),cls.progress,cls.c,cls.cfg,'structural');audit_arm(cls.a,cls.progress,cls.c,cls.cfg,'structural')
    def test_observed_solver_boundary(self):
        m=cls_boundary();validate(m);b=next(b for b in blocks(m) if '-stop' in b.name);x=b.vector(m);self.assertTrue(np.all((x>=0)&(x<=1)));t=render(m,19,18,quantized=True);q,_,_=fit_block(m,b,t,t,.1,max_nfev=2);qualify(emit(q))
    def test_all_model_blocks_feasible(self):
        m=cls_boundary()
        for b in blocks(m):self.assertTrue(np.all((b.vector(m)>=0)&(b.vector(m)<=1)),b.name)
    def test_region_detection(self):
        self.assertTrue(any(angle==90 and abs(pos-80)<1e-7 for _,angle,pos in boundaries(self.e)))
        candidates=list(region_models(self.e));self.assertTrue(candidates)
        for _,m in candidates:qualify(emit(m))
        self.assertLess(min(np.mean(np.abs(render(m,self.e.w,self.e.h,quantized=True).astype(float)-self.progress)) for _,m in candidates),2.)
    def test_uniform_has_no_false_region(self):
        self.assertEqual(boundaries(ImageEvidence(np.full((12,10,4),255,np.uint8))),[])
    def test_optical_models_bounded(self):
        for _,m in optical_models(self.e):qualify(emit(m));self.assertLessEqual(len(m['layers']),3)
    def test_fit_qualification_ledger(self):
        a=self.a;self.assertEqual(a['policy'],'adaptive-v3');self.assertTrue(a['policy_stats']['fit_roles']);self.assertNotEqual(a['stop'],'epoch-limit');self.assertLessEqual(a['physical'],self.cfg['budget']);self.assertGreaterEqual(a['policy_stats']['qualified_fit_anchors'],1)
    def test_fit_role_tamper(self):
        a=copy.deepcopy(self.a);a['policy_stats']['qualified_fit_anchors']+=1
        with self.assertRaises(ValueError):audit_arm(a,self.progress,self.c,self.cfg,'structural')
    def test_duplicate_count_tamper(self):
        a=copy.deepcopy(self.a);a['cross_fit_duplicate_probes']+=1
        with self.assertRaises(ValueError):audit_arm(a,self.progress,self.c,self.cfg,'structural')
    def test_missing_png_message(self):
        with self.assertRaisesRegex(ValueError,'file not found'):png_target('/nonexistent_pic2gtk_test.png')
    def test_growth_quota(self):
        m=self.a['model'];f=render(m,self.e.w,self.e.h,quantized=True);s,_=shortlist(self.e,edits(self.e,m,f),set(),24,anchor=(m,f),growth_quota=3);self.assertGreaterEqual(sum(op in ('add-linear','add-radial','split-layer') for _,op,*_ in s),1)
if __name__=='__main__':unittest.main()
