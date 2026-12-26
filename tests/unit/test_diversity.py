import json,tempfile,unittest
from pathlib import Path
from pic2gtk.optimization.diversity import settings,due,select,upper
from pic2gtk.storage.store import Store
from pic2gtk.storage.audit import audit
from pic2gtk.server.jobs import run_chain,runtime_of
from pic2gtk.core.integrity import sha
from pic2gtk.rendering.pixels import png_bytes
from tests.unit.test_peer_replay import fixture,FakeScreen

class DiversityTests(unittest.TestCase):
    def test_persistent_cooldown_and_roles(self):
        cfg=settings(2)
        def state(physical,dispatch,last):
            return dict(search=dict(physical=physical),policy=dict(dispatch_count=dispatch,peer_exchange=dict(last=last)))
        self.assertFalse(due(cfg,0,state(1200,4,None)))
        self.assertTrue(due(cfg,1,state(1200,3,None)))
        self.assertFalse(due(cfg,1,state(1200,4,None)))
        self.assertFalse(due(cfg,1,state(1511,7,dict(local_physical=1000))))
        self.assertTrue(due(cfg,1,state(1512,7,dict(local_physical=1000))))
        self.assertEqual(upper(cfg,1000),1025);self.assertEqual(upper(cfg,0),0)
    def test_scarcity_order(self):
        def row(i,h,l1):return dict(source_idx=i,member=dict(css_sha256=h,l1=l1))
        a,b,c=row(0,'a',100),row(1,'a',100),row(2,'b',102)
        self.assertEqual(select([a,b,c]),c)
        self.assertEqual(select([a,c]),a)
        self.assertIsNone(select([]))
    def test_new_four_chain_job(self):
        with tempfile.TemporaryDirectory() as d:
            m,t=fixture();s=Store(Path(d)/'memory.sqlite3','source-only');rt=runtime_of(FakeScreen())
            jid=s.create(png_bytes(t),'diversity',1024,4,127,rt,remember=False,async_cooperation=True)
            s.claim('explorer',rt);s.claim('donor',rt)
            with s.tx(True) as c:
                cfg=json.loads(s._job(c,jid)['config']);self.assertEqual(cfg['peer_diversity'],settings(1))
                cfg['chain_warm']={'1':dict(model=m,frame_sha256=sha(t.tobytes()))}
                c.execute('UPDATE jobs SET config=? WHERE id=?',(json.dumps(cfg),jid))
            run_chain(s,FakeScreen(),rt,jid,1,'donor')
            _,_,target,_,_=s.load_chain(jid,0,'explorer',rt)
            self.assertIsNone(s.peer_candidate(jid,0,'explorer',target,rt,2**30,set()))
            s.claim('receiver',rt)
            self.assertEqual(s.peer_candidate(jid,2,'receiver',target,rt,2**30,set())['member']['l1'],0)
            s.pause(jid);run_chain(s,FakeScreen(),rt,jid,0,'explorer');run_chain(s,FakeScreen(),rt,jid,2,'receiver')
            s.resume(jid,rt)
            while task:=s.claim('resume',rt):run_chain(s,FakeScreen(),rt,jid,task[2],'resume')
            r=audit(s,jid)['jobs'][0]
            self.assertEqual(r['search_diversity']['protected_chains'],1)
            self.assertEqual(r['chains'][0]['peer_exchange']['received'],0)
            self.assertEqual(s.job(jid)['status'],'done')
