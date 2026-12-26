"""Regression cases for solver identity, plan persistence and local pilot selection."""
import io,json,tempfile,unittest,zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from pic2gtk.core import timing
from pic2gtk.core.models import import_css
from pic2gtk.optimization.fit_cache import fit_cached,_local
from pic2gtk.optimization.parameters import blocks
from pic2gtk.reconstruction.overlay import bind
from pic2gtk.rendering import numeric
from pic2gtk.server.http import Server,STRATEGY_SCHEMA
from pic2gtk.server.guided import resolve
from pic2gtk.server.jobs import run_chain
from pic2gtk.storage.store import Store,png_decode
from pic2gtk.storage.audit import diagnostic
from tests.unit.test_overlay import fixture
from tests.unit.test_storage import FakeScreen


class Solver(unittest.TestCase):
    def test_projection(self):
        if numeric.library() is None:self.skipTest('no compiled helper')
        raw,p,frame=fixture()
        obj=bind(png_decode(raw),p,png_decode).overlay
        rng=np.random.default_rng(814)
        for cols in (0,1,2,4,8,20):
            x=rng.normal(size=frame.shape+((cols,) if cols else ()))
            fast=numeric.project(obj,x,bool(cols))
            self.assertIsNotNone(fast)
            with patch.object(numeric,'library',return_value=None):
                slow=obj.jacobian(x) if cols else obj.residual(x)
            self.assertEqual(fast.shape,slow.shape)
            self.assertEqual(fast.tobytes(),slow.tobytes())

    def test_cache_and_timing(self):
        raw,p,frame=fixture()
        t=bind(png_decode(raw),p,png_decode)
        m=import_css(p['seed_css'],frame.shape)
        block=next(blocks(m))
        if hasattr(_local,'entries'):_local.entries.clear()
        with timing.collect() as pipe:
            result=fit_cached(m,block,t,frame,.1,3)
            result[0]['bg'][0]=-1
            again=fit_cached(m,block,t,frame,.1,3)
            self.assertGreaterEqual(again[0]['bg'][0],0)
            anchor=frame.copy();anchor[0,0,0]^=1
            fit_cached(m,block,t,anchor,.1,3)
            fit_cached(m,block,t,frame,.2,3)
            fit_cached(m,block,np.asarray(t),frame,.1,3)
        self.assertEqual(pipe.calls['fit_reuse'],1)
        self.assertEqual(pipe.calls['math_fit'],4)
        for k in ('fit_solver','fit_jacobian','fit_residual'):
            self.assertGreater(pipe.calls[k],0)

    def test_legacy_pipeline(self):
        values=dict.fromkeys(timing.LEGACY_STAGES,0)
        data=dict(schema=timing.SCHEMA,physical=8,covered=8,ns=values|dict(math_fit=90),calls=values,total_ns=90)
        self.assertEqual(timing.summary([(data,8)],8)['seconds'],90/1e9)
        with self.assertRaises(ValueError):
            timing.valid(data|dict(ns=values|dict(fit_solver=90)),8)


class Strategy(unittest.TestCase):
    def setUp(self):
        rows=[]
        for mode,n,seconds,l1 in [('independent',12,3.7,108000),('dynamic',6,7.5,79000),
                                  ('dynamic',12,4.8,85000),('dynamic',24,5.0,85000)]:
            rows.append(dict(strategy=mode,workers=n,seconds=seconds,l1=l1,physical=2048,
                budget=2048,seed=127,chains=24,family='overlay',frontier_complete=True,
                frontier_seconds=[2,5,10,20],frontier_l1=[None,l1,l1,l1]))
        profile=dict(schema=STRATEGY_SCHEMA,rows=rows,strategies={
            'overlay/dynamic':dict(workers=6,chains=24),
            'overlay/independent':dict(workers=12,chains=24)})
        self.server=SimpleNamespace(settings=dict(workers='auto'),worker_limit=24,performance=profile)
        self.server.execution=Server.execution.__get__(self.server)

    def test_faster_alternative(self):
        plan=resolve(self.server,'auto',76,70,True)
        self.assertTrue(plan['dynamic_budget'])
        self.assertEqual(plan['workers'],12)
        self.assertEqual(plan['trials'][0]['rejected'],['time'])
        self.assertIn('21.3',plan['reason'])
        self.server.performance['rows'][2]['peer_rejected']=1
        self.assertEqual(resolve(self.server,'auto',76,70,True)['workers'],24)
        self.server.worker_limit=12
        self.assertFalse(resolve(self.server,'auto',76,70,True)['dynamic_budget'])

    def test_diagnostic(self):
        raw,p,frame=fixture()
        rt=dict(mode='source-only',gtk='fake-offline')
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'db','source-only')
            plan=resolve(self.server,'auto',18,16,True)
            jid=store.create(raw,'test',plan['budget'],plan['chains'],127,rt,overlay=p,
                             worker_limit=plan['workers'],dynamic_budget=True,initial_plan=plan)
            store.claim('test',rt);store.pause(jid)
            run_chain(store,FakeScreen(),rt,jid,0,'test')
            with zipfile.ZipFile(io.BytesIO(diagnostic(store,jid))) as z:
                self.assertEqual(json.loads(z.read('strategy_decision.json')),plan)
                self.assertIn('strategy_decision.json',json.loads(z.read('inventory.json')))
