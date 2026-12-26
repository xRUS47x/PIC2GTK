import unittest
from unittest.mock import Mock
import numpy as np
from pic2gtk.core import timing
from pic2gtk.optimization.optimize import scalar_step,expensive_geometry
from pic2gtk.optimization.parameters import blocks
from pic2gtk.rendering.isolation import IsolatedDraws,geometry
from pic2gtk.validation.replay_study import cases


class P9(unittest.TestCase):
    def test_bounded_step(self):
        r=np.array([.2,-.4])
        self.assertAlmostEqual(scalar_step(r,2*r,-1,1),-.5)
        self.assertEqual(scalar_step(r,2*r,-.1,.2),-.1)
        self.assertEqual(scalar_step(r,-r,-.1,.2),.2)
        self.assertEqual(scalar_step(r,0*r,-1,1),0.)

    def test_sensitive(self):
        m=cases()[0]['model']
        b={v.name:v for v in blocks(m)}
        self.assertTrue(expensive_geometry(b['radius'],m))
        self.assertFalse(expensive_geometry(b['bg'],m))
        for s in m['shadows']:s['geometry'][2]=0
        self.assertFalse(expensive_geometry(b['radius'],m))

    def test_lookahead_and_restarts(self):
        pool=IsolatedDraws(None,'gtk','cairo')
        self.addCleanup(pool.close)
        pool._new=Mock(side_effect=lambda:Mock())
        with timing.collect() as p:
            p.bind('id',0,0,None)
            for k in 'ABCDE':pool.draw(k,5,5)
            pool.anticipate(['F','A'])
            pool.consume('F')
            pool.draw('F',5,5)
            self.assertIn((5,5,geometry('A')),pool.children)
            self.assertNotIn((5,5,geometry('B')),pool.children)
            pool.consume('A')
            pool.draw('A',5,5)
            pool.draw('B',5,5)
            pool.draw('A',5,5,cold=True)
            data=p.snapshot('id',0,9,True)
            events=timing.summary([(data,9)],9)['events']
            self.assertEqual(events['geometry_new'],6)
            self.assertEqual(events['geometry_return'],1)
            self.assertEqual(events['geometry_hit'],1)
            self.assertEqual(events['geometry_cold'],1)
            self.assertEqual(pool._new.call_count,8)

    def test_p8_compatibility(self):
        old={k:0 for k in timing.P8_STAGES}
        data=dict(schema=timing.SCHEMA,physical=1,covered=1,ns=old,calls=old,total_ns=0)
        self.assertFalse(any(timing.summary([(data,1)],1)['events'].values()))
