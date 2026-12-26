import copy,tempfile,unittest
from pathlib import Path
from pic2gtk.rendering.isolation import geometry
from pic2gtk.core.models import emit
from pic2gtk.rendering.gtk_context import body
from pic2gtk.validation.replay_study import cases
from pic2gtk.optimization.tail import plan,verify,settings
from pic2gtk.optimization.dynamic_budget import convert,verify as verify_dynamic

class Determinism(unittest.TestCase):
    def test_namespace(self):
        m=cases()[0]['model']
        css=lambda m:'button.pic2gtk { '+body(emit(m))+' }'
        x=geometry(css(m));self.assertEqual(x[0],'geometry')
        q=copy.deepcopy(m);q['shadows'][-1]['color']=[45,99,150,12]
        self.assertEqual(geometry(css(q)),x)
        q['shadows'][-1]['color'][-1]=0;self.assertNotEqual(geometry(css(q)),x)
        q=copy.deepcopy(m);q['shadows'][-1]['geometry'][2]+=.01
        self.assertNotEqual(geometry(css(q)),x)
        q=copy.deepcopy(m);q['shadows']=[]
        self.assertIsNone(geometry(css(q)))
        self.assertEqual(geometry('button {box-shadow: none;}')[0],'exact')

    def test_tail_conserves_and_reopens_only_finished(self):
        rows=[dict(idx=i,cap=cap,physical=p,status=status,l1=400-i,seconds=1.,stop='budget' if status=='done' else None)
              for i,(cap,p,status) in enumerate([(12000,2000,'running'),(2000,2000,'done'),(2000,2000,'done'),(2000,2000,'done')])]
        z=convert(rows,18000,2,True);s=settings()
        e=plan(s,rows,0,2,4,z['quantum'],0);self.assertIsNotNone(e)
        rows[0]['cap']=e['new_cap'];z['returned'][0]+=e['old_cap']-e['new_cap']
        for idx,a,p in e['grants']:
            r=rows[idx];r['cap']+=a;r['status']='queued';z['granted'][idx]+=a;z['grants'][idx]+=1;z['samples'][idx]=dict(physical=p,l1=r['l1'],seconds=r['seconds'])
        s['events'].append(e);verify_dynamic(z,rows,18000,2);verify(s,rows,z,2)
        self.assertIsNone(plan(s,rows,0,2,4,z['quantum'],0))
        bad=copy.deepcopy(s);bad['events'][0]['new_cap']+=2
        with self.assertRaises(ValueError):verify(bad,rows,z,2)

    def test_tail_atomic_checkpoint(self):
        import json
        from tests.unit.test_storage import FakeScreen,fixture
        from pic2gtk.rendering.pixels import png_bytes
        from pic2gtk.storage.store import Store,text,unseal
        from pic2gtk.storage.audit import audit
        from pic2gtk.server.jobs import run_chain
        from pic2gtk.optimization.dynamic_budget import convert
        rt={'mode':'source-only','gtk':'fake-offline'}
        with tempfile.TemporaryDirectory() as d:
            _,f=fixture();s=Store(Path(d)/'db','source-only')
            jid=s.create(png_bytes(f),'tail fixture',4032,2,127,rt,remember=False,worker_limit=2)
            # Construct a converted, deliberately asymmetric lease fixture.
            with s.tx(True) as c:
                c.execute('UPDATE chains SET cap=CASE idx WHEN 0 THEN 4000 ELSE 32 END WHERE job=?',(jid,))
                j=s._job(c,jid);cfg=json.loads(j['config']);cfg['dynamic_budget']=convert(s._dynamic_rows(c,jid),4032,1,False);cfg['tail_donation']=settings();c.execute('UPDATE jobs SET config=? WHERE id=?',(text(cfg),jid))
            s.claim('donor',rt);s.claim('recipient',rt)
            run_chain(s,FakeScreen(),rt,jid,1,'recipient')
            prior=s.job(jid);self.assertEqual(prior['chains'][1]['status'],'done')
            commit=s.commit
            def stop_after_transfer(*a,**kw):
                result=commit(*a,**kw)
                if s.job(jid)['tail_donations']:
                    s.pause(jid);return True,result[1]
                return result
            s.commit=stop_after_transfer
            run_chain(s,FakeScreen(),rt,jid,0,'donor')
            after=s.job(jid);self.assertEqual(after['tail_donations'],1)
            self.assertEqual(sum(r['cap'] for r in after['chains']),4032)
            self.assertGreater(after['chains'][1]['cap'],32)
            with s.tx() as c:
                r=s._chain(c,jid,0);self.assertEqual(unseal(r['checkpoint'],r['checkpoint_sha'])['search']['budget'],r['cap'])
            self.assertEqual(audit(s,jid)['status'],'PASS')
