"""The adaptive lanes share one ledger; larger truth is evaluation-only."""
import copy,tempfile,unittest
from pathlib import Path
from collections import Counter
import numpy as np
from pic2gtk.validation.synthetic_corpus import model,linear
from pic2gtk.rendering.forward import render
from pic2gtk.reconstruction.policy import next_lane,scale_risk,LANES,POLICY
from pic2gtk.validation.structural_study import evaluate,audit_arm
from tests.unit.test_structural import FakeNative

class FinalPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        m=model([40,90,120,255],[linear(180,[[0,[240,230,200,190]],[100,[10,20,50,5]]])],(20,30),dict(width=2,color=[34,48,72,220]));cls.t=render(m,19,18,quantized=True);cls.c=dict(w=19,h=18,seed=127);cls.cfg=dict(budget=512,beam_width=4,epochs=12,runtime=dict(mode='canonical-pair'),policy=POLICY);cls.a=evaluate(FakeNative(),cls.t,cls.c,cls.cfg,'structural')
    def test_shared_budget(self):
        audit_arm(self.a,self.t,self.c,self.cfg,'structural');s=self.a['policy_stats'];self.assertEqual(sum(s['lane_physical'].values())+self.a['initial_physical'],self.a['physical']);self.assertLessEqual(self.a['physical'],512)
        self.assertTrue(all(s['lane_attempts'][k]>0 for k in LANES))
    def test_fair_scheduler(self):
        self.assertEqual(next_lane(Counter(),Counter(),Counter(),2),'compact');self.assertEqual(next_lane(Counter(compact=160),Counter(compact=1000),Counter(compact=1),2),'growth');self.assertEqual(next_lane(Counter(compact=400,growth=20),Counter(compact=1000),Counter(compact=3,growth=1),2),'growth')
    def test_scheduler_tamper(self):
        a=copy.deepcopy(self.a);a['policy_stats']['dispatches'][0]['lane']='growth'
        with self.assertRaises(ValueError):audit_arm(a,self.t,self.c,self.cfg,'structural')
    def test_grant_tamper(self):
        a=copy.deepcopy(self.a);a['policy_stats']['dispatches'][0]['grant']+=2
        with self.assertRaises(ValueError):audit_arm(a,self.t,self.c,self.cfg,'structural')
    def test_totals_tamper(self):
        a=copy.deepcopy(self.a);a['policy_stats']['lane_gain_l1']['growth']+=1
        with self.assertRaises(ValueError):audit_arm(a,self.t,self.c,self.cfg,'structural')
    def test_scale_proxy(self):
        self.assertEqual(scale_risk(model([40,50,60,255]),19,18),0);self.assertIsNone(scale_risk(model([40,50,60,255]),512,512));self.assertGreater(scale_risk(model([40,50,60,255],border=dict(width=2,color=[200,100,60,255])),19,18),0)
    def test_determinism(self):
        b=evaluate(FakeNative(),self.t,self.c,self.cfg,'structural');self.assertEqual((self.a['css_sha256'],self.a['physical'],self.a['policy_stats']['dispatches']),(b['css_sha256'],b['physical'],b['policy_stats']['dispatches']))
