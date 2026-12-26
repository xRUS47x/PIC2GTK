"""Numerical parity, fallback and time-matched local strategy evidence."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import numpy as np
from pic2gtk.rendering import numeric,forward
from pic2gtk.server.guided import resolve
from pic2gtk.server.http import Server,STRATEGY_SCHEMA


class NumericTests(unittest.TestCase):
    def tearDown(self):
        forward.mask.cache_clear()

    def test_rounding(self):
        if numeric.library() is None:
            self.skipTest('no compiled helper')
        rng=np.random.default_rng(620)
        for i in range(120):
            w,h=map(int,rng.integers(2,106,size=2))
            x,y=rng.uniform(-4,.8,2)
            radius=tuple(rng.uniform(.001,89,size=2))
            args=(w,h,(x,y,w-x,h-y),radius,1+i%8)
            fast=forward.mask(*args)
            forward.mask.cache_clear()
            with patch.object(numeric,'library',return_value=None):
                slow=forward.mask(*args)
            self.assertEqual(fast.tobytes(),slow.tobytes())

    def test_composite(self):
        if numeric.library() is None:
            self.skipTest('no compiled helper')
        rng=np.random.default_rng(621)
        for c in (rng.random((70,76,4)),np.broadcast_to(rng.random(4),(70,76,4))):
            m=rng.random((70,76))
            a=rng.random(c.shape)
            top=forward.premul_covered(c,m[...,None])
            expected=forward.over(top,a)
            for op in (lambda out:numeric.composite(c,m,out),lambda out:numeric.stack(top,out)):
                out=a.copy()
                self.assertTrue(op(out))
                self.assertEqual(expected.tobytes(),out.tobytes())

    def test_strides_and_fallback(self):
        c=np.ones((20,30,4))
        for value in (c[:,::-1],c.astype('f'),c[:10]):
            self.assertFalse(numeric.composite(value,c[...,0].copy(),c.copy()))
        with patch.object(numeric,'library',return_value=None):
            self.assertFalse(numeric.stack(c,c.copy()))


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.rows=[]
        perf=dict(schema=STRATEGY_SCHEMA,strategies={},rows=self.rows)
        for mode,n,seconds,l1,front in [('independent',12,3,100,100),('dynamic',6,4,80,89)]:
            perf['strategies']['overlay/'+mode]=dict(chains=24,workers=n)
            self.rows.append(dict(family='overlay',strategy=mode,workers=n,seconds=seconds,
                l1=l1,physical=2048,budget=2048,seed=127,chains=24,
                frontier_complete=True,frontier_seconds=[2,5],frontier_l1=[front,l1]))
        self.s=SimpleNamespace(performance=perf,settings={'workers':'auto'},worker_limit=24)
        self.s.execution=Server.execution.__get__(self.s)

    def plan(self):
        return resolve(self.s,'auto',76,70,True)

    def test_quality_beats_worker_cutoff(self):
        p=self.plan()
        self.assertTrue(p['dynamic_budget'])
        self.assertEqual(p['workers'],6)
        self.assertEqual(p['comparison']['gain'],.2)
        self.assertFalse(resolve(self.s,'fast',76,70,True)['dynamic_budget'])

    def test_reject_incomparable(self):
        for change in (dict(seed=83),dict(peer_rejected=1),dict(physical=2),dict(frontier_complete=False)):
            original=self.rows[1]
            self.rows[1]=original|change
            self.assertIsNone(self.plan()['comparison'])
            self.rows[1]=original

    def test_equal_time_and_final_guards(self):
        self.rows[0]['seconds']=1.8
        self.rows[1].update(seconds=2.4,frontier_l1=[130,80])
        self.assertFalse(self.plan()['dynamic_budget'])
        self.rows[1].update(frontier_l1=[90,80])
        self.assertTrue(self.plan()['dynamic_budget'])
        self.rows[1]['seconds']=8
        self.assertFalse(self.plan()['dynamic_budget'])
        self.rows[1].update(seconds=2.4,l1=110)
        self.assertFalse(self.plan()['dynamic_budget'])

