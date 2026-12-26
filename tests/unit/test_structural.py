"""Independent offline P2 policy, budget, replay and tamper checks."""
import unittest, copy, tempfile
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from pic2gtk.core.models import emit,qualify,validate
from pic2gtk.core.integrity import sha,digest,load
from pic2gtk.validation.synthetic_corpus import model,linear,radial
from pic2gtk.rendering.forward import render,effective_knots
from pic2gtk.core.paths import ROOT
from pic2gtk.storage.frame_codec import pack_frame
from pic2gtk.reconstruction.infer import ImageEvidence,seed_models,edits,shortlist,positions,structure
from pic2gtk.reconstruction.search import search,NoEligibleSeed
from pic2gtk.validation.structural_study import evaluate,audit_arm

class FakeNative:
    cost=2
    physical=0
    last_canonical=None
    def frame(self,m,w,h):
        self.last_canonical=emit(m);qualify(self.last_canonical);self.physical+=2;return render(m,w,h,quantized=True)

class StructuralTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.truth=model([45,90,120,255],[linear(180,[[0,[240,230,200,190]],[100,[10,20,50,5]]]),radial([60,45,24,71],[[0,[20,200,240,180]],[100,[120,0,20,0]]])],(20,30))
        cls.target=render(cls.truth,19,18,quantized=True);cls.e=ImageEvidence(cls.target)
        cls.config=dict(budget=80,beam_width=3,epochs=4,runtime=dict(mode='canonical-pair'));cls.case=dict(w=19,h=18,seed=127)
        cls.fixed=evaluate(FakeNative(),cls.target,cls.case,cls.config,'fixed');cls.structural=evaluate(FakeNative(),cls.target,cls.case,cls.config,'structural')
    def test_seed_policy_determinism(self):
        a=list(seed_models(self.e));b=list(seed_models(ImageEvidence(self.target.copy())));self.assertEqual(a,b);self.assertGreater(len(a),100)
        for _,m in a:qualify(emit(m))
    def test_stop_bounds(self):
        for kind in ('linear','radial'):
            for n in range(2,6):
                s=positions(kind,n);self.assertTrue(all(b-a>=8 for a,b in zip(s,s[1:])));self.assertEqual(len(s),n)
                l=dict(type=kind,geometry=[0] if kind=='linear' else [50,50,50,50],stops=[[p,[0,0,0,255]] for p in s]);self.assertTrue(np.all(np.diff(effective_knots(l))>0))
    def test_features(self):
        f=self.e.features();self.assertEqual(f['alpha_nonzero'],int(np.count_nonzero(self.target[...,3])));self.assertEqual(len(f['radius_hypotheses']),3)
    def test_edits_and_bounds(self):
        m=copy.deepcopy(self.truth);m['layers']+=copy.deepcopy(m['layers']);m['border']=dict(width=1,color=[1,2,3,200]);m['shadows']=[dict(geometry=[0,1,1,0],color=[0,0,0,80],inset=True)]
        candidates=list(edits(self.e,m,render(m,19,18,quantized=True)));ops={op for op,_ in candidates};self.assertTrue({'add-linear','add-radial','remove-layer','split-layer','swap-layer','insert-stop','remove-border','add-shadow','remove-shadow','replace-linear','replace-radial'}<=ops)
        for _,x in candidates:qualify(emit(x))
        m['layers']=(m['layers']*3)[:10];candidates=list(edits(self.e,m,render(m,19,18,quantized=True)));self.assertTrue(all(len(x['layers'])<=10 for _,x in candidates))
        self.assertFalse(any(op.startswith('add-') and op!='add-shadow' or op=='split-layer' for op,_ in candidates))
    def test_shortlist_deduplicates(self):
        a=list(seed_models(self.e));css=emit(a[0][1]);s,_=shortlist(self.e,[a[0],a[0],*a[1:10]],{sha(css.encode())},5);self.assertTrue(all(r[2]!=css for r in s));self.assertEqual(len(s),len({r[2] for r in s}))
    def test_shared_initialization(self):
        self.assertEqual(self.fixed['initial_css_sha256'],self.structural['initial_css_sha256']);self.assertEqual(self.fixed['initial_l1'],self.structural['initial_l1']);self.assertEqual(self.fixed['initial_physical'],self.structural['initial_physical'])
    def test_event_and_native_budget(self):
        for a,k in ((self.fixed,'fixed'),(self.structural,'structural')):audit_arm(a,self.target,self.case,self.config,k);self.assertLessEqual(a['physical'],80);self.assertLessEqual(a['l1'],a['initial_l1'])
    def test_tampered_ledger(self):
        a=copy.deepcopy(self.structural);a['events'][0]['delta']+=2
        with self.assertRaises(ValueError):audit_arm(a,self.target,self.case,self.config,'structural')
    def test_tampered_winner(self):
        a=copy.deepcopy(self.structural);a['l1']+=1
        with self.assertRaises(ValueError):audit_arm(a,self.target,self.case,self.config,'structural')
    def test_unqualified_parent(self):
        a=copy.deepcopy(self.structural);e=next(x for x in a['events'] if x['parent'] is not None);e['parent']='0'*64
        with self.assertRaises(ValueError):audit_arm(a,self.target,self.case,self.config,'structural')
    def test_deadline_no_seed(self):
        n=FakeNative()
        with self.assertRaises(NoEligibleSeed):search(n,self.target,80,127,time_limit=0)
        self.assertEqual(n.physical,0)
    def test_deadline_audit_rejects_late(self):
        a=copy.deepcopy(self.structural);a['time_limit']=0.;cfg=self.config|dict(time_limit=0.)
        with self.assertRaises(ValueError):audit_arm(a,self.target,self.case,cfg,'structural')
    def test_transparent_and_overlarge_rejected(self):
        with self.assertRaises(ValueError):search(FakeNative(),np.zeros((2,2,4),np.uint8),80)
        f=np.full((512,512,4),255,np.uint8)
        with self.assertRaises(ValueError):search(FakeNative(),f,80)
if __name__=='__main__':unittest.main()
