import unittest
from types import SimpleNamespace
from pic2gtk.server.guided import choose_dynamic
from pic2gtk.optimization.dynamic_budget import initial,grant,verify
from pic2gtk.optimization.optimize import fit_workspace
from pic2gtk.reconstruction.overlay import bind
from pic2gtk.core.models import import_css
from pic2gtk.storage.store import png_decode
from tests.unit.test_overlay import fixture


def replay(last=84000,seconds=4.9):
    rows=[dict(strategy=mode,workers=n,seconds=t,l1=score,physical=2048,
          budget=2048,seed=127,chains=24,family='overlay',frontier_complete=True,
          frontier_seconds=[2,5,10,20],frontier_l1=[None,None,score,score])
          for mode,n,t,score in [('independent',24,3.3,108000),('dynamic',6,7.2,79000),
          ('dynamic',12,4.3,85000),('dynamic',24,seconds,last)]]
    server=SimpleNamespace(worker_limit=24,performance=dict(topology=dict(physical=12),rows=rows))
    return choose_dynamic(server,rows[0],rows[1])


class Workload(unittest.TestCase):
    def test_efficiency(self):
        choice,_=replay()
        self.assertEqual(choice['dynamic_workers'],12)
        self.assertEqual(choice['efficiency']['leader'],24)

    def test_large_quality_difference(self):
        self.assertEqual(replay(70000)[0]['dynamic_workers'],24)

    def test_fast_smt(self):
        self.assertEqual(replay(seconds=3.5)[0]['dynamic_workers'],24)

    def test_workspace_identity(self):
        raw,p,anchor=fixture()
        t=bind(png_decode(raw),p,png_decode)
        m=import_css(p['seed_css'],anchor.shape)
        start=fit_workspace(m,t,anchor)
        self.assertIs(fit_workspace(m,t,anchor.copy()),start)
        anchor[0,0,0]^=1
        self.assertIsNot(fit_workspace(m,t,anchor),start)
        before=fit_workspace(m,t,anchor)
        m['bg'][0]+=1
        self.assertIsNot(fit_workspace(m,t,anchor),before)

    def test_feedback(self):
        for score,expected in [(100,'balanced'),(75,'explore'),(125,'exchange')]:
            caps,state=initial(32768,8,2)
            rows=[dict(idx=i,physical=c,cap=c,seconds=1.,l1=score if i%4==0 else 100,
                       status='running',stop=None) for i,c in enumerate(caps)]
            feedback=dict(pilot=[None]*8,by_mode=dict(explore=0,exchange=0,balanced=0))
            for i,r in enumerate(rows):
                r['cap']+=grant(state,rows,i,2,feedback=feedback)
                feedback['pilot'][i]=state['samples'][i]
                if i<6:self.assertNotIn('last',feedback)
            rows[1].update(l1=60,seconds=2.,physical=rows[1]['cap'])
            rows[1]['cap']+=grant(state,rows,1,2,feedback=feedback)
            self.assertEqual(feedback['last']['mode'],expected)
            self.assertEqual(feedback['last']['gain_per_second'],40)
            self.assertEqual(feedback['last']['weight'],1.5)
            verify(state,rows,32768,2)

    def test_persistent_grants(self):
        from tests.unit.test_dynamic import DynamicTests,RT
        from tests.unit.test_storage import FakeScreen
        from pic2gtk.server.jobs import run_chain
        from pic2gtk.storage.audit import audit
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            plan=dict(profile='auto',budget=2048,chains=8,workers=4,dynamic_budget=True)
            store,jid=DynamicTests().make(d,2048,8,initial_plan=plan,worker_limit=4)
            for _ in range(60):
                t=store.claim('worker',RT)
                if not t:break
                run_chain(store,FakeScreen(),RT,jid,t[2],'worker')
            j=store.job(jid)
            self.assertEqual(j['physical'],2048)
            self.assertEqual(j['status'],'done')
            self.assertGreater(j['workload']['decisions'],0)
            self.assertEqual(audit(store,jid)['status'],'PASS')

    def test_difference_columns(self):
        import numpy as np
        from pic2gtk.rendering import numeric
        if numeric.library() is None:self.skipTest('no compiled helper')
        mask=np.random.default_rng(42).integers(0,3,size=(40,36),dtype=np.uint8)
        rng=np.random.default_rng(82)
        obj=SimpleNamespace(mask=mask,valid_bg=rng.random(((mask>0).sum(),3)),
                            anchor_alpha=rng.random((mask==2).sum()))
        for n in (1,3,10):
            out,write=numeric.column_writer(obj,n)
            full=np.empty(mask.shape+(4,n))
            for i in range(n):
                b,a=rng.random((2,40,36,4))
                write(i,b,a,.004)
                full[...,i]=(b-a)/.004
            self.assertEqual(out.tobytes(),numeric.project(obj,full,True).tobytes())
            with self.assertRaises(ValueError):write(n,b,a,.004)

    def test_tail_rate(self):
        from pic2gtk.server.runtime_scaling import Observation
        o=Observation()
        for i in range(5):
            o.update(2*i,[dict(id='x',running=12,physical=200*i)])
        self.assertEqual(o.get('x')['rate'],100)
        for i in range(4):
            o.update(10+2*i,[dict(id='x',running=1,physical=1000+20*i)])
            if not i:self.assertIsNone(o.get('x')['rate'])
        self.assertEqual(o.get('x')['rate'],10)
        self.assertEqual(o.get('x')['observed_seconds'],16)
