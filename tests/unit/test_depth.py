import json,tempfile,unittest
from pathlib import Path
from tests.unit.test_storage import FakeScreen,fixture
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.storage.store import Store
from pic2gtk.storage.audit import audit
from pic2gtk.server.jobs import run_chain
from pic2gtk.optimization.depth import initial,plan,recommend

RT={'mode':'source-only','gtk':'fake-offline'}
class DepthTests(unittest.TestCase):
    def test_pilot(self):
        caps,q=initial(1_000_000,12,2)
        self.assertEqual(sum(caps),250000)
        self.assertEqual(q['reserve'],750000)
        self.assertEqual(recommend(12,8192,True),1)
        self.assertEqual(recommend(12,1_000_000,True),12)
        with self.assertRaises(ValueError):initial(257,2,2)
    def test_stages_pause_extend_and_tamper(self):
        _,target=fixture()
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';s=Store(path,'source-only');jid=s.create(png_bytes(target),'depth',512,4,127,RT,remember=False,quality_depth=True)
            self.assertEqual(s.job(jid)['quality_depth'],dict(stage=1,reserve=384))
            owner='test';task=s.claim(owner,RT);s.pause(jid)
            self.assertIsNone(run_chain(s,FakeScreen(),RT,jid,task[2],owner))
            self.assertEqual(audit(s,jid)['status'],'PASS')
            s=Store(path,'source-only');s.resume(jid,RT)
            best=10**30;physical=0;stages=set()
            while task:=s.claim(owner,RT):
                run_chain(s,FakeScreen(),RT,jid,task[2],owner)
                j=s.job(jid);stages.add(j['quality_depth']['stage'])
                self.assertLessEqual(j['best']['l1'],best);best=j['best']['l1']
                self.assertGreaterEqual(j['physical'],physical);physical=j['physical']
                self.assertEqual(sum(r['cap'] for r in j['chains'])+j['quality_depth']['reserve'],j['budget'])
                self.assertEqual(audit(s,jid)['status'],'PASS')
            self.assertEqual(stages,{1,2,3});self.assertEqual(j['status'],'done');self.assertEqual(j['physical'],512)
            self.assertEqual(j['quality_depth']['reserve'],0)
            s.resume(jid,RT,64)
            while task:=s.claim(owner,RT):run_chain(s,FakeScreen(),RT,jid,task[2],owner)
            j=s.job(jid);self.assertEqual(j['physical'],576);self.assertLessEqual(j['best']['l1'],best)
            self.assertEqual(audit(s,jid)['status'],'PASS')
            with s.tx(True) as c:
                cfg=json.loads(s._job(c,jid)['config']);cfg['quality_depth']['events'][0]['grants'][0]+=1
                c.execute('UPDATE jobs SET config=? WHERE id=?',(json.dumps(cfg),jid))
            with self.assertRaises(ValueError):audit(s,jid)
    def test_pause_between_stages_and_peer(self):
        _,target=fixture()
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'db','source-only');jid=s.create(png_bytes(target),'depth',256,2,127,RT,remember=False,quality_depth=True,async_cooperation=True,cost_aware=True)
            owner='test'
            task=s.claim(owner,RT);run_chain(s,FakeScreen(),RT,jid,task[2],owner)
            task=s.claim(owner,RT)
            finish=s.finish
            def pause_at_finish(*args,**kw):
                s.pause(jid);return finish(*args,**kw)
            s.finish=pause_at_finish
            run_chain(s,FakeScreen(),RT,jid,task[2],owner)
            j=s.job(jid);self.assertEqual(j['status'],'paused')
            self.assertEqual(j['quality_depth']['stage'],2);self.assertIsNone(s.claim(owner,RT))
            self.assertEqual(audit(s,jid)['status'],'PASS')
            with self.assertRaisesRegex(ValueError,'quality-oriented search'):s.expand_chains(jid,RT,3)
            s=Store(s.path,'source-only');s.resume(jid,RT,64)
            while task:=s.claim(owner,RT):run_chain(s,FakeScreen(),RT,jid,task[2],owner)
            self.assertEqual(s.job(jid)['physical'],320)
            self.assertEqual(audit(s,jid)['status'],'PASS')
    def test_exact_reserve_and_incompatible(self):
        m,target=fixture()
        from pic2gtk.core.models import emit
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'db','source-only')
            with self.assertRaises(ValueError):s.create(png_bytes(target),'bad',256,2,127,RT,quality_depth=True,cooperative=True)
            jid=s.create(png_bytes(target),'exact',256,2,127,RT,quality_depth=True,remember=False,seed_css=emit(m))
            while task:=s.claim('x',RT):run_chain(s,FakeScreen(),RT,jid,task[2],'x')
            self.assertEqual(s.job(jid)['best']['l1'],0);self.assertGreater(s.job(jid)['quality_depth']['reserve'],0)
            self.assertEqual(audit(s,jid)['status'],'PASS')

if __name__=='__main__':unittest.main()
