import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from pic2gtk.core.timing import collect,span,valid
from pic2gtk.server.runtime_scaling import Controller,Observation
from pic2gtk.server.jobs import run_chain
from pic2gtk.storage.store import Store
from pic2gtk.storage.audit import audit
from pic2gtk.rendering.pixels import png_bytes
from tests.unit.test_storage import FakeScreen,fixture

RT={'mode':'source-only','gtk':'fake-offline'}
class RuntimeTests(unittest.TestCase):
    def row(self,cap=8,physical=0,mode='auto'):
        return dict(id='x',worker_limit=cap,chains=24,running=cap,queued=24-cap,physical=physical,l1=100,budget=1000000,desired='run',mode=mode,depth=None,cooperative=None)
    def test_exclusive_time(self):
        with patch('pic2gtk.core.timing.perf_counter_ns',side_effect=[0,10,20,30,40,50,60]):
            with collect() as p:
                p.bind('x',0,100,None)
                with span('proposals'):
                    with span('css'):pass
                x=p.snapshot('x',0,200,True)
        self.assertEqual(x['covered'],100);self.assertEqual(x['ns']['css'],10)
        self.assertEqual(x['ns']['proposals'],20)
        self.assertEqual(x['total_ns'],50)
        valid(x,200)
    def test_runtime_accept_and_rollback(self):
        for speed,expect in ((2000,True),(700,False)):
            c=Controller(24,12)
            self.assertIsNone(c.step(0,[self.row()]))
            self.assertIsNone(c.step(5,[self.row(8,5000)]))
            self.assertIsNone(c.step(15,[self.row(8,15000)]))  # long sample gap resets
            p=15000
            for t in (20,25,30,35):
                p+=5000;a=c.step(t,[self.row(8,p)])
            self.assertEqual(a,('x',8,10))
            for t in (40,45,50,55,60):
                p+=5*speed;a=c.step(t,[self.row(10,p)])
            self.assertEqual(a,None if expect else ('x',10,8))
            self.assertEqual(c.events[-1]['kind'],'accepted' if expect else 'rejected')
    def test_manual_override(self):
        c=Controller(24,12);c.job='x';c.cap=10;c.trial=dict(base=8,rate=100,gain=0)
        self.assertIsNone(c.step(100,[self.row(10,10000,'manual')]))
        self.assertIsNone(c.trial)
    def test_unsaturated_trial_timeout(self):
        c=Controller(24,12);c.job='x';c.cap=10;c.trial=dict(base=8,rate=100,gain=0,expires=100)
        r=self.row(10,10000);r['running']=8
        self.assertIsNone(c.step(99,[r]))
        self.assertEqual(c.step(100,[r]),('x',10,8))
        self.assertEqual(c.events[-1]['kind'],'timeout')
    def test_paused_conversion(self):
        with tempfile.TemporaryDirectory() as d:
            _,f=fixture();s=Store(Path(d)/'db','source-only')
            j=s.create(png_bytes(f),'paused',512,2,127,RT,remember=False,worker_limit=1)
            t=s.claim('x',RT);commit=s.commit
            def pause_after(*a,**kw):
                result=commit(*a,**kw);s.pause(j);return True
            s.commit=pause_after
            run_chain(s,FakeScreen(),RT,j,t[2],'x');s.commit=commit
            before=s.job(j);self.assertEqual(before['status'],'paused')
            s.enable_dynamic(j,RT);self.assertEqual(s.job(j)['physical'],before['physical'])
            s.resume(j,RT,128)
            while t:=s.claim('x',RT):run_chain(s,FakeScreen(),RT,j,t[2],'x')
            self.assertEqual(s.job(j)['physical'],640)
            self.assertEqual(audit(s,j)['status'],'PASS')
    def test_observation(self):
        o=Observation()
        for t in range(0,12,2):o.update(t,[self.row(8,t*100)])
        self.assertEqual(o.get('x')['average'],100)
        o.update(12,[]);o.update(100,[self.row(8,2000)])
        self.assertEqual(o.get('x')['observed_seconds'],10)
    def test_conversion_and_profile(self):
        with tempfile.TemporaryDirectory() as d:
            _,f=fixture();s=Store(Path(d)/'db','source-only')
            j=s.create(png_bytes(f),'conversion',256,2,127,RT,remember=False,worker_limit=1,worker_mode='auto')
            self.assertFalse(s.set_worker_limit(j,RT,2,expected=2))
            with self.assertRaises(ValueError):s.enable_dynamic(j,RT)
            while t:=s.claim('x',RT):run_chain(s,FakeScreen(),RT,j,t[2],'x')
            before=s.job(j);self.assertEqual(before['pipeline']['covered'],before['physical'])
            with s.tx() as c:hashes=[tuple(r) for r in c.execute('SELECT checkpoint_sha,winner_sha,seen_count FROM chains ORDER BY idx')]
            s.enable_dynamic(j,RT)
            with s.tx() as c:self.assertEqual(hashes,[tuple(r) for r in c.execute('SELECT checkpoint_sha,winner_sha,seen_count FROM chains ORDER BY idx')])
            self.assertTrue(s.job(j)['dynamic_budget']);self.assertFalse(s.job(j)['async_cooperation'])
            with patch.object(s,'_best',side_effect=AssertionError('job index decoded winner')):
                self.assertEqual(s.job_index()[0]['status'],'done')
            s.resume(j,RT,128)
            while t:=s.claim('x',RT):run_chain(s,FakeScreen(),RT,j,t[2],'x')
            after=s.job(j);self.assertEqual(after['physical'],384);self.assertEqual(after['pipeline']['covered'],384)
            self.assertLessEqual(after['best']['l1'],before['best']['l1'])
            self.assertEqual(audit(s,j)['status'],'PASS')

if __name__=='__main__':unittest.main()
