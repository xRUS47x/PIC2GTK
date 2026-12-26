import os
import unittest
from types import SimpleNamespace
import numpy as np
from pic2gtk.optimization.dynamic_budget import matched_pilot,initial,grant,verify,diversity
from pic2gtk.rendering import numeric
from pic2gtk.rendering.isolation import Child


class FairTests(unittest.TestCase):
    def test_strata(self):
        # Unequal proportions at two depths would change the pooled medians.
        pilots=[dict(physical=190 if i<13 else 38,l1=(8547 if i%4==0 else 8531) if i<13 else 19091)
                for i in range(24)]
        r=matched_pilot(pilots)
        self.assertEqual(r['mode'],'balanced')
        self.assertEqual([x['depth'] for x in r['depths']],[38,190])

    def test_no_overlap(self):
        self.assertIsNone(matched_pilot([dict(physical=190 if i%4 else 38,l1=100) for i in range(24)]))

    def test_conflict(self):
        samples=[dict(physical=i//8+1,l1=(100 if i%4 else (5 if i<8 else 115))) for i in range(16)]
        self.assertEqual(matched_pilot(samples)['mode'],'balanced')

    def test_first_share(self):
        for cost in (1,2):
            caps,s=initial(32768,24,cost)
            rows=[dict(idx=i,physical=c,status='running',cap=c,l1=100,seconds=1.,stop=None)
                  for i,c in enumerate(caps)]
            feedback=dict(pilot=[dict(physical=38,l1=100)]*24,by_mode=dict(balanced=0))
            for i in [0]*110+list(range(1,24)):
                r=rows[i]
                r['cap']+=grant(s,rows,i,cost,feedback=feedback)
                r.update(physical=r['cap'],seconds=r['seconds']+1)
                verify(s,rows,32768,cost)
            self.assertTrue(all(x>=s['quantum'] for x in s['granted']))

    def test_short_budget_leaves_adaptive_capacity(self):
        from pic2gtk.optimization.dynamic_budget import fair_share
        for cost in (1,2):
            caps,s=initial(2048,8,cost)
            rows=[dict(idx=i,status='queued') for i in range(8)]
            reserve=s['reserve']
            minimum=fair_share(s,rows,0,cost,0)
            self.assertGreater(minimum,0)
            self.assertLessEqual(minimum*8,reserve//2)
            self.assertEqual(fair_share(s,rows,0,cost,reserve),reserve-7*minimum)

    def test_distinct(self):
        rows=[dict(idx=i,l1=100,status='running') for i in range(4)]
        feedback=dict(signatures={'0':['a','A'],'1':['b','A'],'2':['c','B'],'3':['b','A']})
        self.assertEqual(diversity(feedback,rows,1),dict(copies=2,distinct_css=3,family_size=3,distinct_families=2))
        self.assertEqual(diversity(feedback,rows,2)['family_size'],1)

    def test_exact_pair(self):
        if numeric.library() is None:self.skipTest('no compiled helper')
        x=np.random.default_rng(42).integers(0,256,(70,76,4),dtype=np.uint8)
        x[...,3]=255
        self.assertTrue(numeric.exact_pair(x,x.copy(),70,76))
        for k in range(4):
            y=x.copy();y[-1,-1,k]^=1
            self.assertFalse(numeric.exact_pair(x,y,70,76))
        x[0,0]=[11,0,0,10]
        self.assertFalse(numeric.exact_pair(x,x,70,76))
        self.assertFalse(numeric.exact_pair(x[:,::-1],x,70,76))

    def test_buffer_ownership(self):
        a,b=os.pipe()
        with os.fdopen(a,'rb') as f,os.fdopen(b,'wb',buffering=0) as writer:
            c=Child.__new__(Child)
            c.p=SimpleNamespace(stdout=f,pid=0)
            writer.write(b'frametest')
            first=c.read_exact(5);second=c.read_exact(4)
            self.assertEqual(first,b'frame')
            self.assertEqual(second,b'test')
            writer.close()
            with self.assertRaises(EOFError):c.read_exact(1)
