import unittest
import numpy as np
from pic2gtk.core import timing
from pic2gtk.optimization.optimize import robust_step, fit_block
from pic2gtk.optimization.parameters import blocks
from pic2gtk.reconstruction.infer import residual_stop
from pic2gtk.validation.replay_study import cases
from pic2gtk.rendering.forward import render


class P10(unittest.TestCase):
    def test_mask_and_direction(self):
        layer=dict(stops=[[0,[100]*4],[50,[100]*4],[100,[100]*4]])
        t=np.array([[25.]*10+[75.]*10])
        delta=np.zeros((1,20,3))
        delta[0,:10,0]=99
        delta[0,10:,1]=-2
        gain,index,stop=residual_stop(layer,t,delta,t>50)
        self.assertEqual((index,stop[0]),(2,75))
        self.assertLess(stop[1][1],100)
        self.assertEqual(stop[1][0],100)
        self.assertIsNone(residual_stop(layer,t,delta,False))

    def test_grammar(self):
        for stops in [[0,12],[0,20,40,60,100]]:
            layer=dict(stops=[[x,[100]*4] for x in stops])
            self.assertIsNone(residual_stop(layer,np.full((8,8),6.),np.ones((8,8,3)),True))

    def test_small_system(self):
        jac=np.eye(3)
        r=np.array([.01,-.02,0])
        weights=1/np.hypot(1.,255*r)
        expected=-r*weights/(weights+weights.sum()*1e-5)
        np.testing.assert_allclose(robust_step(r,jac),expected)
        self.assertFalse(robust_step(r,jac*0).any())

    def test_columns(self):
        m=cases()[0]['model']
        frame=render(m,24,24,quantized=True)
        target=frame.copy()
        target[2:6,2:6]=0
        columns={}
        for b in blocks(m):
            expected=fit_block(m,b,target,frame,.1,3)
            for _ in range(2):
                out=fit_block(m,b,target,frame,.1,3,_columns=columns)
                self.assertEqual(out[:2],expected[:2])
        self.assertTrue(columns)
        self.assertLessEqual(sum(x.nbytes for x in columns.values()),4194304)

    def test_legacy(self):
        old=dict.fromkeys(timing.P9_STAGES,0)
        data=dict(schema=timing.SCHEMA,physical=1,covered=1,ns=old,calls=old,total_ns=0)
        self.assertEqual(timing.summary([(data,1)],1)['events']['fit_pause'],0)
