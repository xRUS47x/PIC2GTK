"""Performance invariants: caching parity, profile guards, pause-time chain growth."""
import copy,json,tempfile,unittest
from pathlib import Path
import numpy as np
from pic2gtk.rendering.forward import coordinate,effective_knots,stop_weights,layer_basis
from pic2gtk.storage.audit import audit
from pic2gtk.storage.store import Store,unseal
from pic2gtk.server.jobs import run_chain
from pic2gtk.server.profile import select_rows,preferred_chains,effective_cpus,hardware,load_adaptive,save,ADAPTIVE_SCHEMA,FAMILIES,cpu_count
from tests.unit.test_storage import fixture,FakeScreen
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.core.integrity import encode

class PerformanceTests(unittest.TestCase):
    def test_basis_cache_parity(self):
        m,_=fixture();rect=(1.,1.,18.,17.)
        for l in m['layers']:
            expected=stop_weights(coordinate(l,19,18,rect),effective_knots(l))
            got=layer_basis(l,19,18,rect);self.assertTrue(np.array_equal(expected,got));self.assertFalse(got.flags.writeable)
            l2=copy.deepcopy(l);l2['stops'][0][1][0]=42
            self.assertIs(got,layer_basis(l2,19,18,rect))
    def test_profile(self):
        rows=[dict(family=f,workers=1,physical=64,seconds=1.,rate=64.,best_l1=3) for f in FAMILIES]
        if effective_cpus()>=2:rows.extend(dict(family=f,workers=2,physical=128,seconds=1.1,rate=128/1.1,best_l1=3) for f in FAMILIES)
        rec=select_rows(rows);self.assertEqual(rec['overlay'],min(2,effective_cpus()))
        p=dict(schema=ADAPTIVE_SCHEMA,runtime={'mode':'source-only'},hardware=hardware(),cpu_count=cpu_count(),rows=rows,recommendations=rec,selected=max(rec.values()))
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'profile.json';save(path,p)
            self.assertEqual(load_adaptive(path,p['runtime']),p);self.assertIsNone(load_adaptive(path,{'mode':'canonical-pair'}))
        self.assertEqual(preferred_chains(p,76,70,True,32,8),1)
    def test_paused_expansion(self):
        _,f=fixture();rt={'mode':'source-only','gtk':'fake','manifest':'test'}
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'memory.sqlite3','source-only');jid=s.create(png_bytes(f),'expand',256,1,127,rt,remember=False)
            with self.assertRaises(ValueError):s.expand_chains(jid,rt,2)
            s.claim('owner',rt);s.pause(jid);run_chain(s,FakeScreen(),rt,jid,0,'owner')
            old=s.job(jid);self.assertEqual(old['status'],'paused')
            with s.tx() as c:
                r=s._chain(c,jid,0);prev=unseal(r['checkpoint'],r['checkpoint_sha']);keys=list(c.execute('SELECT hash FROM seen WHERE job=?',(jid,)))
            with self.assertRaises(ValueError):s.expand_chains(jid,rt,32)
            self.assertEqual(s.job(jid),old)
            s.expand_chains(jid,rt,2,64);new=s.job(jid)
            self.assertEqual(new['status'],'paused');self.assertEqual(new['physical'],old['physical']);self.assertEqual(new['best'],old['best']);self.assertEqual(new['budget'],320)
            self.assertEqual(sum(r['cap'] for r in new['chains']),320);self.assertEqual(len(new['chains']),2)
            with s.tx() as c:
                r=s._chain(c,jid,0);state=unseal(r['checkpoint'],r['checkpoint_sha']);self.assertEqual(keys,list(c.execute('SELECT hash FROM seen WHERE job=?',(jid,))))
                prev['search']['budget']=state['search']['budget'];self.assertEqual(state,prev)
                cfg=json.loads(s._job(c,jid)['config']);self.assertEqual(cfg['chain_warm']['1']['frame_sha256'],old['best']['frame_sha256'])
            self.assertEqual(audit(s,jid)['status'],'PASS')
            s.resume(jid,rt)
            while task:=s.claim('owner',rt):run_chain(s,FakeScreen(),rt,jid,task[2],'owner')
            new=s.job(jid);self.assertEqual(new['status'],'done');self.assertLessEqual(new['best']['l1'],old['best']['l1']);self.assertLessEqual(new['physical'],320)
            self.assertEqual(audit(s,jid)['status'],'PASS')
