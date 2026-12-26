import base64,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from pic2gtk.server.strategy_profile import pick,recommendation,strategy
from pic2gtk.storage.store import Store,WinnerChanged
from pic2gtk.storage.audit import audit
from pic2gtk.server.jobs import run_chain
from pic2gtk.rendering.pixels import png_bytes
from tests.unit.test_storage import fixture,FakeScreen

RT={'mode':'source-only','gtk':'fake','manifest':'test'}

class StrategyTests(unittest.TestCase):
    def test_quality_and_fixed_work(self):
        def row(n,t,l1,s='dynamic'):return dict(family='overlay-escape',strategy=s,workers=n,chains=12,budget=4096,physical=4096,seconds=t,l1=l1,rate=4096/t)
        rows=[row(4,4,100),row(8,3,101),row(12,2,130)]
        rec=pick(rows);self.assertEqual(rec['overlay-escape/dynamic']['workers'],8)
        with patch('pic2gtk.server.strategy_profile.conservative',return_value=6):
            r=recommendation({'strategies':rec},76,70,True,1000000,12,{'dynamic_budget':True})
            self.assertEqual((r['chains'],r['workers']),(12,8))
            self.assertFalse(recommendation({'strategies':rec},76,70,True,1000000,12,{})['measured'])
            self.assertEqual(recommendation(None,76,70,True,1000000,12,{})['workers'],6)
        self.assertEqual(strategy({'dynamic_budget':True,'cost_aware':True}),'dynamic-cost')
        self.assertEqual(pick(rows[:1]),{})
        with self.assertRaises(ValueError):pick(rows+[row(4,2,100)|{'budget':8192}])

    def test_live_limit_preserves_checkpoint_and_budget(self):
        _,f=fixture()
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'db','source-only');jid=s.create(png_bytes(f),'elastic',512,3,127,RT,remember=False,worker_limit=2)
            a=s.claim('a',RT);b=s.claim('b',RT);self.assertIsNotNone(b);self.assertIsNone(s.claim('c',RT))
            s.set_worker_limit(jid,RT,1)
            self.assertIsNone(run_chain(s,FakeScreen(),RT,jid,a[2],'a'))
            snap=s.job(jid);self.assertEqual(snap['chains'][a[2]]['status'],'queued')
            self.assertGreater(snap['physical'],0);self.assertEqual(snap['running_workers'],1)
            self.assertIsNone(s.claim('c',RT));self.assertEqual(audit(s,jid)['status'],'PASS')
            s.set_worker_limit(jid,RT,2);c=s.claim('c',RT);self.assertEqual(c[2],2)
            run_chain(s,FakeScreen(),RT,jid,c[2],'c')
            run_chain(s,FakeScreen(),RT,jid,b[2],'b')
            while t:=s.claim('d',RT):run_chain(s,FakeScreen(),RT,jid,t[2],'d')
            end=s.job(jid);self.assertEqual(end['status'],'done');self.assertLessEqual(end['physical'],512)
            self.assertEqual(sum(x['cap'] for x in end['chains']),512)
            self.assertLessEqual(end['best']['l1'],snap['best']['l1']);self.assertEqual(audit(s,jid)['status'],'PASS')
            self.assertEqual(end['chains'][a[2]]['validation'],2)

    def test_dynamic_pilot_rotation(self):
        _,f=fixture()
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'db','source-only');jid=s.create(png_bytes(f),'rotation',768,3,127,RT,remember=False,worker_limit=1,dynamic_budget=True)
            task=s.claim('a',RT);self.assertEqual(task[2],0)
            self.assertIsNone(run_chain(s,FakeScreen(),RT,jid,0,'a'))
            snap=s.job(jid);self.assertGreater(snap['dynamic_budget']['reserve'],0)
            self.assertEqual(snap['chains'][0]['status'],'queued')
            task=s.claim('a',RT);self.assertEqual(task[2],1)
            run_chain(s,FakeScreen(),RT,jid,task[2],'a')
            task=s.claim('a',RT);self.assertEqual(task[2],2)
            run_chain(s,FakeScreen(),RT,jid,task[2],'a')
            counter=0
            while task:=s.claim('a',RT):
                counter+=1;self.assertLess(counter,30)
                run_chain(s,FakeScreen(),RT,jid,task[2],'a')
            done=s.job(jid);self.assertEqual(done['status'],'done');self.assertEqual(done['physical'],768);self.assertEqual(audit(s,jid)['status'],'PASS')

    def test_preview_snapshot_and_conflict(self):
        _,f=fixture()
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'db','source-only');jid=s.create(png_bytes(f),'preview',128,1,127,RT,remember=False)
            t=s.claim('a',RT);run_chain(s,FakeScreen(),RT,jid,t[2],'a')
            g=s.job(jid)['best']['generation'];bundle=s.preview(jid,g)
            self.assertEqual(bundle['generation'],g)
            self.assertIn('full.css',bundle['assets'])
            for name,a in bundle['assets'].items():self.assertEqual((base64.b64decode(a['data']),a['mime']),s.artifact(jid,name,g))
            with self.assertRaises(WinnerChanged):s.preview(jid,'0'*64)
            with self.assertRaises(WinnerChanged):s.artifact(jid,'best.png','0'*64)

if __name__=='__main__':unittest.main()
