"""Audit gates, exact integer loss equivalence, parent migration."""
import base64
import copy
import tempfile
import unittest
from pathlib import Path
import numpy as np
from pic2gtk.reconstruction.overlay import bind
from pic2gtk.storage.store import Store,png_decode
from pic2gtk.server.jobs import run_chain,runtime_of
from pic2gtk.storage.audit import audit
from tests.unit.test_storage import FakeScreen,fixture
from pic2gtk.rendering.pixels import png_bytes
from tests.unit.test_overlay import fixture as overlay_fixture


class LossParity(unittest.TestCase):
    def test_stop_weights_parity(self):
        from pic2gtk.rendering.forward import stop_weights
        rng=np.random.default_rng(792)
        for knots in (np.array([0.,1.]),np.array([0.,.2,.2,.7,1.]),
                      np.array([0.,.4,1.,1.,1.]),np.array([.3,.7]),
                      np.array([1.,1.]),np.sort(rng.random(64))):
            for t in (rng.uniform(-1,2,(70,76)),rng.uniform(-1,2,(19,18)).T,
                      np.concatenate([knots,np.nextafter(knots,-np.inf),
                                      np.nextafter(knots,np.inf),[-np.inf,np.inf,np.nan]]),
                      np.asarray(.5),np.empty((0,))):
                k=np.clip(np.searchsorted(knots,t,side='right')-1,0,len(knots)-2)
                width=knots[k+1]-knots[k]
                u=np.clip(np.divide(t-knots[k],width,out=np.zeros_like(t,dtype=float),where=width>1e-15),0,1)
                ref=np.eye(len(knots))[k]*(1-u[...,None])+np.eye(len(knots))[k+1]*u[...,None]
                ref=np.where((t>=knots[-1])[...,None],np.eye(len(knots))[-1],ref)
                np.testing.assert_array_equal(ref,stop_weights(t,knots))

    def test_exact_loss_kernel(self):
        raw,p,truth=overlay_fixture()
        rng=np.random.default_rng(433)
        for h,w in ((truth.shape[0],truth.shape[1]),(70,76),(256,256)):
            if (h,w)==truth.shape[:2]:payload=p;target=png_decode(raw)
            else:
                target=rng.integers(0,256,(h,w,4),dtype=np.uint8)
                target[...,:3]=np.minimum(target[...,:3],target[...,3:4])
                bg=rng.integers(0,256,(h,w,3),dtype=np.uint8)
                obs=rng.integers(0,256,(h,w,4),dtype=np.uint8);obs[...,3]=255
                mask=rng.choice([0,1,2],(h,w),p=[.12,.12,.76]).astype(np.uint8)
                b64=lambda a:base64.b64encode(a).decode()
                payload=dict(schema='overlay-objective-v1',source=b64(png_bytes(obs)),
                             background=b64(bg.tobytes()),mask=b64(mask.tobytes()),
                             box=dict(x=0,y=0,w=w,h=h),kind='reference',seed_css='')
            o=bind(target,payload,png_decode).overlay
            frames=[np.zeros((h,w,4),np.uint8),np.full((h,w,4),255,np.uint8)]
            for _ in range(12):
                f=rng.integers(0,256,(h,w,4),dtype=np.uint8)
                # Include invalid premul pixels too: old clipping must survive.
                frames.extend([f,np.minimum(f,f[...,3:4])])
            for f in frames:
                rgb,a=o.errors(f);ref=int(4*rgb[o.valid].sum()+a[o.anchor].sum())
                self.assertEqual(ref,o.loss(f));self.assertEqual(ref,o.report(f)['score'])
                self.assertEqual(ref,o.loss(f.astype(np.int32)))













