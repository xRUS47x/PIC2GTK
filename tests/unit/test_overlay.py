"""Experimental objective: observation-space ranking and durable invariants."""
import base64, copy, tempfile, unittest
from pathlib import Path
import numpy as np
from pic2gtk.core.models import import_css,emit
from pic2gtk.reconstruction.overlay import bind, target_identity, objective
from pic2gtk.storage.store import png_decode, Store
from pic2gtk.storage.audit import audit,diagnostic
from pic2gtk.server.jobs import run_chain
from pic2gtk.optimization.optimize import l1
from pic2gtk.rendering.pixels import png_bytes
from tests.unit.test_storage import FakeScreen

def b64(b):return base64.b64encode(b).decode()

def fixture(native=None):
    n=native or FakeScreen();h,w=16,18
    css='ABC { background-color: rgba(40, 100, 220, 0.4); border: 1px solid rgba(100, 120, 200, 0.8); }'
    truth=n.frame(import_css(css,(h,w,4)),w,h)
    rng=np.random.default_rng(42);bg=rng.integers(0,256,(h,w,3),dtype=np.uint8)
    obs=truth.astype(np.int32);obs[...,:3]+=((255-obs[...,3:4])*bg.astype(np.int32)+127)//255;obs[...,3]=255
    obs=obs.astype(np.uint8);obs[5:8,6:9]=[0,0,0,255]
    target=truth.copy();target[1:-1,1:-1,1]=np.maximum(target[1:-1,1:-1,1],1)-1
    mask=np.full((h,w),2,np.uint8);mask[5:8,6:9]=0;mask[0,0]=1
    payload=dict(schema='overlay-objective-v1',source=b64(png_bytes(obs)),background=b64(bg.tobytes()),mask=b64(mask.tobytes()),box=dict(x=0,y=0,w=w,h=h),kind='reference',seed_css=css)
    return png_bytes(target),payload,truth

class OverlayTests(unittest.TestCase):
    def test_native_ranking_not_rgba_scaffold(self):
        raw,p,truth=fixture();t=bind(png_decode(raw),p,png_decode)
        self.assertEqual(l1(t,truth),0)
        self.assertGreater(l1(t,np.asarray(t)),0)
        self.assertEqual(l1(np.asarray(t),np.asarray(t)),0)
        self.assertGreater(l1(np.asarray(t),truth),0)
        self.assertIsNone(objective(t[1:]))
        changed=truth.copy();changed[5:8,6:9]=0
        self.assertEqual(l1(t,changed),0)
        self.assertEqual(t.overlay.report(truth)['excluded'],9)
        self.assertEqual(t.overlay.report(truth)['exact_pixels'],t.overlay.info['measured'])
    def test_jacobian(self):
        raw,p,truth=fixture();t=bind(png_decode(raw),p,png_decode);o=t.overlay
        j=np.random.default_rng(5).normal(size=(*truth.shape,2));f=truth.astype(float)/255
        a=o.jacobian(j);eps=1e-6
        for i in range(2):np.testing.assert_allclose(a[:,i],(o.residual(f+eps*j[...,i])-o.residual(f-eps*j[...,i]))/(2*eps),atol=1e-9)
    def test_malformed_and_identity(self):
        raw,p,_=fixture();t=png_decode(raw)
        for key,value in [('background','AQ=='),('mask',b64(bytes(t.shape[0]*t.shape[1]))),('kind','smooth'),('box',dict(x=1,y=0,w=t.shape[1],h=t.shape[0]))]:
            q=p|{key:value}
            with self.assertRaises(ValueError):bind(t,q,png_decode)
        a=bind(t,p,png_decode);q=copy.deepcopy(p);q['seed_css']+=' ';b=bind(t,q,png_decode)
        self.assertNotEqual(target_identity(a),target_identity(b))
    def test_job_persistence_and_memory_isolation(self):
        raw,p,truth=fixture();rt={'mode':'source-only','gtk':'fake-offline'}
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'memory.sqlite3','source-only');jid=s.create(raw,'overlay',64,1,127,rt,overlay=p,reuse=True,remember=True,adaptive_math=True,output_selector='.example')
            j=s.job(jid);self.assertFalse(j['remember']);self.assertFalse(j['adaptive_math']);self.assertEqual(j['overlay']['excluded'],9)
            s.claim('test',rt);s.pause(jid);run_chain(s,FakeScreen(),rt,jid,0,'test')
            old=s.job(jid);self.assertEqual(old['status'],'paused')
            s=Store(s.path,'source-only');s.resume(jid,rt);s.claim('test',rt);run_chain(s,FakeScreen(),rt,jid,0,'test')
            j=s.job(jid);self.assertEqual(j['status'],'done');self.assertLessEqual(j['best']['l1'],old['best']['l1']);self.assertEqual(s.memory_count(),0)
            self.assertEqual(j['best']['overlay_metrics']['rgb_mae'],0);self.assertEqual(j['best']['metrics']['mae']>0,True)
            self.assertTrue(s.artifact(jid,'full.css')[0].startswith(b'.example'))
            for name in ('source.png','observed.png','background.png','mask.png','composite.png','best.png','diff.png'):self.assertTrue(s.artifact(jid,name)[0].startswith(b'\x89PNG'))
            self.assertEqual(audit(s,jid)['status'],'PASS');self.assertTrue(diagnostic(s,jid).startswith(b'PK'))
            # A different background or mask must invalidate the objective
            # identity even if the extracted RGBA PNG is identical.
            with s.tx(True) as c:
                import json
                cfg=json.loads(c.execute('SELECT config FROM jobs WHERE id=?',(jid,)).fetchone()[0]);cfg['overlay']['seed_css']+=' '
                c.execute('UPDATE jobs SET config=? WHERE id=?',(json.dumps(cfg),jid))
            with self.assertRaises(ValueError):audit(s,jid)
