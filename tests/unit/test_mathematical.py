import unittest
import numpy as np
from pic2gtk.optimization.mathfit import colors,rgb,apply
from pic2gtk.optimization.basis import l1_lp
from pic2gtk.optimization.coupled import solve_directional,combine,directions
from pic2gtk.validation.synthetic_corpus import make_cases
from pic2gtk.core.models import validate
from pic2gtk.core.integrity import load
from pic2gtk.rendering.forward import render
from pic2gtk.storage.frame_codec import unpack_frame
from pic2gtk.storage.store import png_decode

class MathematicalTests(unittest.TestCase):
    def setUp(self):
        self.model=make_cases()[-1]['truth'];self.target=render(self.model,19,18,quantized=True)
    def test_linear_rgb(self):
        m=self.model;h,w=self.target.shape[:2];A,p=colors(m,w,h);x=rgb(m,p);np.testing.assert_allclose((A@x).reshape(h,w,3),render(m,w,h)[...,:3]*255,atol=1e-9)
        q=apply(m,p,np.clip(x+np.random.default_rng(42).integers(-20,21,x.shape),0,255));np.testing.assert_allclose((A@rgb(q,p)).reshape(h,w,3),render(q,w,h)[...,:3]*255,atol=1e-9);np.testing.assert_array_equal(render(q,w,h)[...,3],render(m,w,h)[...,3])
    def test_all_component_families(self):
        for c in make_cases():
            m=c['truth'];A,p=colors(m,19,18);np.testing.assert_allclose((A@rgb(m,p)).reshape(18,19,3),render(m,19,18)[...,:3]*255,atol=1e-9,err_msg=c['id'])
    def test_l1_program(self):
        x=np.full(3,100.);A=np.eye(3);r=np.array([5.,-12.,3.]);d=l1_lp(A,r,x,6);np.testing.assert_allclose(d,[5,-6,3],atol=1e-7)
    def test_directional_program(self):
        A=np.eye(4);r=np.array([1.,.5,1.5,-1.]);d=solve_directional(A,r);self.assertLess(np.abs(r-A@d).sum(),np.abs(r).sum());self.assertTrue(np.all((d>=0)&(d<=1.5)))
    def test_coupled_stop_projection(self):
        m=self.model;changes=[]
        for b,i in directions(m):
            if '-stop' in b.name:changes.append((b.name,b.paths[i],100))
        validate(combine(m,changes,np.ones(len(changes))))
if __name__=='__main__':unittest.main()
