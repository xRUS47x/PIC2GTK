"""Independent numerical invariants and fail-closed boundaries."""
from copy import deepcopy
import unittest
import numpy as np
from pic2gtk.core.models import emit,import_css,validate,qualify
from pic2gtk.rendering.native_pixels import pair_rejection
from pic2gtk.rendering.forward import render,over,stop_weights,effective_knots,prepare_color
from pic2gtk.optimization.parameters import blocks
from pic2gtk.validation.synthetic_corpus import make_cases,perturb,model,linear
from pic2gtk.validation.calibration import rank_metrics
from pic2gtk.optimization.optimize import fit_block,l1

class FoundationTests(unittest.TestCase):
    def test_composition(self):
        a=np.array([.5,0,0,.5]);b=np.array([0,0,.7,.7]);np.testing.assert_allclose(over(a,b),[.5,0,.35,.85])
    def test_opaque_flat(self):
        a=render(model([12,45,230,255]),7,11,quantized=True);np.testing.assert_array_equal(a,np.broadcast_to([12,45,230,255],a.shape))
    def test_transparent_flat(self):
        self.assertFalse(render(model([255,80,40,0]),4,4).any())
    def test_straight_interpolation(self):
        m=model([0,0,0,0],[linear(90,[[0,[255,0,0,255]],[100,[0,0,255,0]]])]);np.testing.assert_allclose(render(m,1,1)[0,0],[.25,0,.25,.5],atol=1e-12)
    def test_stop_weights(self):
        z=stop_weights(np.array([-.1,0,.3,.7,1.,1.4]),np.array([.1,.5,.9]));np.testing.assert_allclose(z.sum(1),1);self.assertEqual(z[0,0],1);self.assertEqual(z[-1,-1],1)
    def test_radial_effective_knots(self):
        l=dict(type='radial',stops=[[s,[0,0,0,255]] for s in (31,39,51,67,96)])
        np.testing.assert_allclose(effective_knots(l),[.31,.70,.90,1,1]);np.testing.assert_allclose(effective_knots(l,'nominal'),[.31,.39,.51,.67,.96])
        weights=stop_weights(np.array([.99,1.,1.01]),effective_knots(l));self.assertTrue(np.isfinite(weights).all());np.testing.assert_allclose(weights.sum(1),1);self.assertEqual(weights[1,-1],1)
    def test_degenerate_radius(self):
        m=model([255,0,0,255],radius=(0,7.5));a=render(m,19,18,quantized=True);self.assertEqual(int(a[0,9,3]),0);self.assertEqual(int(a[1,9,3]),166);self.assertEqual(int(a[2,9,3]),255)
    def test_models(self):
        for c in make_cases():
            m=c['truth'];validate(m);self.assertTrue(qualify(emit(m)));self.assertEqual(emit(import_css(emit(m),None)),emit(m))
    def test_css_policy(self):
        css=emit(make_cases()[1]['truth']);
        for bad in (css.replace('100%', '1%'),css.replace('37deg','37px'),css.replace('linear-gradient','repeating-linear-gradient'),css.replace('background-image:', 'background-image: url(test),')):
            with self.assertRaises(ValueError):qualify(bad)
    def test_deterministic_start_and_bounds(self):
        for c in make_cases():
            m=c['truth'];old=deepcopy(m);a=perturb(m,73,.1,True);self.assertEqual(a,perturb(m,73,.1,True));self.assertEqual(old,m);validate(a)
            for b in blocks(a):validate(b.apply(a,np.zeros(len(b.paths)),True));validate(b.apply(a,np.ones(len(b.paths)),True))
    def test_premul_invariant(self):
        for c in make_cases():
            f=render(c['truth'],19,18);self.assertTrue(np.all(f[...,:3]<=f[...,3:4]+1e-12));self.assertTrue(np.isfinite(f).all())
    def test_jacobian(self):
        for c in make_cases()[:8]:
            m=perturb(c['truth'],42,.05,True)
            for b in blocks(m):
                if b.color_key is None:continue
                x=np.clip(b.vector(m),.02,.98);mm=b.apply(m,x);f,j=render(mm,11,9,jacobian=b.color_key)
                fp,jp=prepare_color(mm,11,9,b.color_key)(x);np.testing.assert_allclose(fp,f,atol=1e-12);np.testing.assert_allclose(jp,j,atol=1e-12)
                for i in [0,len(x)-1]:
                    y=x.copy();z=x.copy();y[i]+=1e-5;z[i]-=1e-5
                    diff=(render(b.apply(m,y),11,9)-render(b.apply(m,z),11,9))/(2e-5)
                    np.testing.assert_allclose(j[...,i],diff,atol=2e-6)
    def test_local_fit(self):
        m=model([50,100,150,255]);target=render(m,10,8,quantized=True);start=model([80,130,130,255]);anchor=render(start,10,8,quantized=True);b=next(blocks(start));cand,gain,count=fit_block(start,b,target,anchor,.5)
        self.assertGreater(gain,0);self.assertGreater(count,0);self.assertLess(l1(target,render(cand,10,8,quantized=True)),l1(target,anchor))
    def test_native_invalid_pair(self):
        x=np.zeros((1,1,4),np.uint8);x[0,0,0]=1;self.assertIsNotNone(pair_rejection([(x,None),(x,None)],x.shape));y=x.copy();y[0,0,0]=2
        with self.assertRaises(ValueError):pair_rejection([(y,None),(y,None)],y.shape)
    def test_frame_integrity(self):
        from pic2gtk.storage.frame_codec import pack_frame
        from pic2gtk.storage.frame_codec import unpack_frame
        f=render(model([12,40,90,220]),8,9,quantized=True);r=pack_frame(f);np.testing.assert_array_equal(unpack_frame(r),f)
        with self.assertRaises(ValueError):unpack_frame(r|{'sha256':'0'*64})
    def test_rank_metrics(self):
        z=rank_metrics([dict(predicted=i,actual=i) for i in range(-3,4)]);self.assertAlmostEqual(z['spearman'],1);self.assertEqual(z['recall_top10'],1);self.assertEqual(z['missed_positive'],0)
        z=rank_metrics([dict(predicted=0,actual=0)]);self.assertIsNone(z['spearman']);self.assertIsNone(z['sign_agreement'])
    def test_rank_miss(self):
        z=rank_metrics([dict(predicted=-1,actual=1),dict(predicted=1,actual=-1)]);self.assertEqual(z['missed_positive'],1);self.assertEqual(z['recall_top10'],0)

if __name__=='__main__':unittest.main(verbosity=2)
