"""Scheduling, concurrent ownership, interruption and conservation tests."""
import json,tempfile,unittest,threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tests.unit.test_storage import FakeScreen,fixture
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.storage.store import Store,unseal
from pic2gtk.storage.audit import audit
from pic2gtk.server.jobs import run_chain
from pic2gtk.optimization.dynamic_budget import initial,grant,verify

RT={'mode':'source-only','gtk':'fake-offline'}
class DynamicTests(unittest.TestCase):
    def make(self,d,budget=512,n=4,**kw):
        _,target=fixture()
        s=Store(Path(d)/'db','source-only')
        j=s.create(png_bytes(target),'dynamic',budget,n,127,RT,remember=False,dynamic_budget=True,**kw)
        return s,j

    def test_quality_throughput_gate(self):
        from pic2gtk.validation.schedule_study import gate
        plan=dict(cases=['overlay'],workers=[4],repeats=3,mode='canonical-pair')
        row=dict(case='overlay',workers=4,status='MEASURED',median_draws_per_second=1000,full_budget=True,median_l1=100,time_frontier=[dict(median_l1=200)])
        a=row|{'arm':'independent'};b=row|{'arm':'dynamic','median_draws_per_second':950,'median_l1':90}
        self.assertEqual(gate(plan,[a,b])[0]['status'],'PASS')
        self.assertEqual(gate(plan,[a,b|{'median_draws_per_second':899}])[0]['status'],'FAIL')
        self.assertEqual(gate(plan,[a,b|{'time_frontier':[dict(median_l1=None)]}])[0]['status'],'FAIL')
        self.assertEqual(gate(plan|{'mode':'source-only'},[a,b])[0]['status'],'INCOMPLETE')

    def test_priority_and_conservation(self):
        caps,z=initial(1_000_000,12,2)
        rows=[dict(idx=i,cap=cap,physical=cap-2,status='running',l1=100+100*i,seconds=1.,stop=None) for i,cap in enumerate(caps)]
        a=grant(z,rows,0,2);rows[0]['cap']+=a
        b=grant(z,rows,11,2);rows[11]['cap']+=b
        self.assertGreater(a,b);self.assertGreater(b,0)
        verify(z,rows,1_000_000,2)
        z['granted'][0]+=2
        with self.assertRaises(ValueError):verify(z,rows,1_000_000,2)

    def test_in_place_and_concurrent_claims(self):
        with tempfile.TemporaryDirectory() as d:
            s,j=self.make(d,768,4)
            barrier=threading.Barrier(4)
            def run(i):
                owner='worker-'+str(i);t=s.claim(owner,RT);self.assertIsNotNone(t)
                barrier.wait(timeout=15)
                results=[]
                while t:
                    results.append(run_chain(s,FakeScreen(),RT,j,t[2],owner));t=s.claim(owner,RT)
                return results
            with ThreadPoolExecutor(max_workers=4) as ex:results=list(ex.map(run,range(4)))
            q=s.job(j);self.assertEqual(q['status'],'done');self.assertEqual(q['physical'],768);self.assertEqual(q['dynamic_budget']['reserve'],0)
            self.assertTrue(all(c['validation']==1 for c in q['chains']))
            self.assertEqual(sum(map(len,results)),4)
            self.assertGreater(sum(q['dynamic_budget']['grants']),0)
            self.assertEqual(audit(s,j)['status'],'PASS')

    def test_pause_resume_after_grant_and_extension(self):
        with tempfile.TemporaryDirectory() as d:
            s,j=self.make(d,512,2);owner='x';t=s.claim(owner,RT)
            commit=s.commit
            def pause_after_lease(*args,**kw):
                result=commit(*args,**kw)
                if result[1]>args[3]['search']['budget']:
                    s.pause(j)
                    return (True,result[1])
                return result
            s.commit=pause_after_lease
            self.assertIsNone(run_chain(s,FakeScreen(),RT,j,t[2],owner))
            before=s.job(j)
            self.assertGreater(sum(before['dynamic_budget']['grants']),0)
            self.assertEqual(before['status'],'paused')
            self.assertEqual(audit(s,j)['status'],'PASS')
            with s.tx() as c:
                r=s._chain(c,j,t[2]);self.assertLess(unseal(r['checkpoint'],r['checkpoint_sha'])['search']['budget'],r['cap'])
            s=Store(s.path,'source-only');s.resume(j,RT,128)
            while t:=s.claim(owner,RT):run_chain(s,FakeScreen(),RT,j,t[2],owner)
            q=s.job(j);self.assertEqual(q['status'],'done');self.assertEqual(q['physical'],640)
            self.assertLessEqual(q['best']['l1'],before['best']['l1']);self.assertEqual(audit(s,j)['status'],'PASS')
            s.resume(j,RT,64)
            while t:=s.claim(owner,RT):run_chain(s,FakeScreen(),RT,j,t[2],owner)
            self.assertEqual(s.job(j)['physical'],704)
            self.assertEqual(audit(s,j)['status'],'PASS')

    def test_interruption_after_atomic_lease(self):
        with tempfile.TemporaryDirectory() as d:
            s,j=self.make(d,640,2);owner='lost';task=s.claim(owner,RT)
            commit=s.commit
            def interrupted(*args,**kw):
                result=commit(*args,**kw)
                if result[1]>args[3]['search']['budget']:
                    raise RuntimeError('simulated worker loss after SQL commit')
                return result
            s.commit=interrupted
            with self.assertRaisesRegex(RuntimeError,'simulated worker loss'):
                run_chain(s,FakeScreen(),RT,j,task[2],owner)
            s.abandoned(owner);before=s.job(j)
            self.assertEqual(before['chains'][task[2]]['status'],'interrupted')
            self.assertGreater(sum(before['dynamic_budget']['grants']),0)
            self.assertEqual(audit(s,j)['status'],'PASS')
            s=Store(s.path,'source-only');s.pause(j);s.resume(j,RT)
            while t:=s.claim('recovered',RT):
                run_chain(s,FakeScreen(),RT,j,t[2],'recovered')
            q=s.job(j);self.assertEqual(q['physical'],640)
            self.assertGreaterEqual(q['chains'][task[2]]['seen_count'],before['chains'][task[2]]['seen_count'])
            self.assertLessEqual(q['best']['l1'],before['best']['l1'])
            self.assertEqual(audit(s,j)['status'],'PASS')

    def test_exact_reserve_and_incompatible(self):
        from pic2gtk.core.models import emit
        model,target=fixture()
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'db','source-only')
            with self.assertRaises(ValueError):s.create(png_bytes(target),'bad',128,2,127,RT,dynamic_budget=True,quality_depth=True)
            j=s.create(png_bytes(target),'exact',256,2,127,RT,remember=False,dynamic_budget=True,seed_css=emit(model))
            while t:=s.claim('x',RT):run_chain(s,FakeScreen(),RT,j,t[2],'x')
            q=s.job(j);self.assertEqual(q['best']['l1'],0);self.assertGreater(q['dynamic_budget']['reserve'],0)
            self.assertEqual(sum(c['cap'] for c in q['chains'])+q['dynamic_budget']['reserve'],256)
            self.assertEqual(audit(s,j)['status'],'PASS')
            with self.assertRaises(ValueError):s.resume(j,RT,32)

if __name__=='__main__':unittest.main()
