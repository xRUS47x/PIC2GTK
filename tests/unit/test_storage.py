"""Production boundary tests without GTK; FakeNative is never production evidence."""
import copy,io,json,tempfile,unittest,sqlite3
from pathlib import Path
import numpy as np
from PIL import Image
from pic2gtk.core.integrity import sha,encode,require
from pic2gtk.core.models import emit
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.validation.synthetic_corpus import model,linear,radial
from pic2gtk.rendering.forward import render
from pic2gtk.reconstruction.search import search
from pic2gtk.storage.state import Session,Paused,Seen
from pic2gtk.storage.store import Store,allocation,png_decode,sealed,unseal,MAX_BUDGET
from pic2gtk.server.jobs import run_chain,run_scale
from pic2gtk.storage.audit import check_state,audit,diagnostic
from pic2gtk.server.workers import exclusive
from pic2gtk.server.profile import choose,save,cpu_count

class FakeScreen:
    cost=1;exporter=None;last_canonical=None
    def __init__(self):self.physical=0;self.info={'mode':'source-only','gtk':'fake-offline'}
    def frame(self,m,w,h):self.physical+=1;return render(m,w,h,quantized=True)


def fixture():
    m=model([40,90,120,255],[linear(180,[[0,[240,230,200,190]],[100,[10,20,50,5]]]),radial([60,45,24,71],[[0,[20,200,240,180]],[100,[120,0,20,0]]])],(20,30),dict(width=1,color=[34,48,72,220]));return m,render(m,19,18,quantized=True)

class ProductionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model,cls.target=fixture();cls.raw=png_bytes(cls.target);cls.runtime={'mode':'source-only','gtk':'fake-offline','manifest':'test-only'}
        cls.base,_=search(FakeScreen(),cls.target,256,127)
        captured=[]
        def save_boundary(s,seen):
            captured.append((json.loads(encode(s)),set(seen)))
            if len(captured)==2:raise Paused()
        with cls.assertRaisesContext():search(FakeScreen(),cls.target,256,127,session=Session(cls.target,commit=save_boundary))
        cls.state,cls.keys=captured[-1]
    @classmethod
    def assertRaisesContext(cls):return unittest.TestCase().assertRaises(Paused)
    def new(self,d):return Store(Path(d)/'memory.sqlite3','source-only')
    def test_budget_partition(self):
        self.assertEqual(allocation(1540,3,2),[514,514,512]);self.assertEqual(sum(allocation(MAX_BUDGET,21,2)),MAX_BUDGET)
        with self.assertRaises(ValueError):allocation(1535,3,2)
    def test_png_policy(self):
        self.assertTrue(np.array_equal(png_decode(self.raw),self.target))
        for a in [np.zeros((2,2,4),np.uint8),np.full((257,256,4),255,np.uint8),np.full((1,2,4),255,np.uint8)]:
            with self.assertRaises(ValueError):png_decode(png_bytes(a))
    def test_checkpoint_roundtrip(self):
        a,_=search(FakeScreen(),self.target,256,127,session=Session(self.target,self.keys,self.state));self.assertEqual((a['css_sha256'],a['frame_sha256'],a['physical'],a['policy_stats']['lane_physical']),(self.base['css_sha256'],self.base['frame_sha256'],self.base['physical'],self.base['policy_stats']['lane_physical']));self.assertEqual([(h['physical'],h['l1']) for h in a['history']],[(h['physical'],h['l1']) for h in self.base['history']])
    def test_seen_tamper(self):
        keys=set(self.keys);keys.pop();keys.add('0'*64)
        with self.assertRaises(ValueError):Session(self.target,keys,self.state)
    def test_lane_tamper(self):
        v=copy.deepcopy(self.state);v['policy']['spent']['compact']+=1
        with self.assertRaises(ValueError):check_state(v,self.target,self.keys,256,127,1)
    def test_member_tamper(self):
        v=copy.deepcopy(self.state);v['search']['best']['l1']+=1
        with self.assertRaises(ValueError):check_state(v,self.target,self.keys,256,127,1)
    def test_seal_tamper(self):
        b,k=sealed(self.state);self.assertEqual(unseal(b,k),self.state)
        with self.assertRaises(ValueError):unseal(b,'0'*64)
    def test_database_mode(self):
        with tempfile.TemporaryDirectory() as d:
            s=self.new(d)
            with self.assertRaises(ValueError):Store(s.path,'canonical-pair')
    def test_foreign_db(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'memory.sqlite3';c=sqlite3.connect(p);c.execute('CREATE TABLE optical(x)');c.commit();c.close()
            with self.assertRaises(ValueError):self.new(d)
    def test_exclusive_lock(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'instance.lock'
            with exclusive(p):
                with self.assertRaises(RuntimeError):
                    with exclusive(p):pass
    def test_invalid_seed_css(self):
        with tempfile.TemporaryDirectory() as d:
            s=self.new(d)
            with self.assertRaises(ValueError):s.create(self.raw,'bad',256,1,127,self.runtime,seed_css='button.pic2gtk { background-image: url(test.png); }')
            self.assertEqual(s.jobs(),[])
    def test_store_pause_resume_extension_memory_scale(self):
        with tempfile.TemporaryDirectory() as d:
            s=self.new(d);jid=s.create(self.raw,'test',256,1,127,self.runtime);owner='unit';self.assertEqual(s.claim(owner,self.runtime),('chain',jid,0));s.pause(jid)
            self.assertIsNone(run_chain(s,FakeScreen(),self.runtime,jid,0,owner));old=s.job(jid);self.assertEqual(old['status'],'paused');self.assertGreater(old['physical'],0);self.assertLess(old['physical'],256)
            # Reopen actual SQLite file, resume without changing cap.
            s=self.new(d);s.resume(jid,self.runtime);self.assertEqual(s.claim(owner,self.runtime),('chain',jid,0));a=run_chain(s,FakeScreen(),self.runtime,jid,0,owner);j=s.job(jid)
            self.assertEqual(j['status'],'done');self.assertEqual((a['css_sha256'],a['frame_sha256'],a['physical']),(self.base['css_sha256'],self.base['frame_sha256'],256));self.assertEqual(j['validation'],2);self.assertEqual(s.memory_count(),1)
            if j['best']['l1'] and j['chains'][0]['stop']=='budget':
                s.resume(jid,self.runtime,128);self.assertEqual(s.claim(owner,self.runtime),('chain',jid,0));b=run_chain(s,FakeScreen(),self.runtime,jid,0,owner);q=s.job(jid);self.assertGreaterEqual(q['physical'],256);self.assertLessEqual(q['physical'],384);self.assertLessEqual(q['best']['l1'],j['best']['l1']);self.assertGreaterEqual(q['chains'][0]['seen_count'],j['chains'][0]['seen_count']);self.assertEqual(q['budget'],384);self.assertEqual(s.memory_count(),1);j=q
            sid=s.scale_create(jid,64,32,None,j['best']['generation'],self.runtime);self.assertEqual(s.claim(owner,self.runtime),('scale',sid,None));x=run_scale(s,FakeScreen(),self.runtime,sid,owner);self.assertIsNone(x['metrics']);self.assertEqual(x['physical'],1)
            warm=s.create(self.raw,'warm',64,1,127,self.runtime,reuse=True,remember=False);self.assertIsNotNone(s.job(warm)['warm_provenance']);self.assertEqual(s.claim(owner,self.runtime),('chain',warm,0));run_chain(s,FakeScreen(),self.runtime,warm,0,owner);self.assertEqual(s.memory_count(),1)
            a=audit(s);self.assertEqual(a['status'],'PASS');self.assertEqual(a['totals']['jobs'],2);self.assertEqual(a['totals']['scale_results'],1);self.assertGreater(len(diagnostic(s,jid)),1000)
            s.delete(warm);self.assertEqual(s.memory_count(),1);self.assertEqual(audit(s)['totals']['jobs'],1)
    def test_runtime_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            s=self.new(d);j=s.create(self.raw,'test',64,1,127,self.runtime);s.pause(j)
            with self.assertRaises(ValueError):s.resume(j,self.runtime|{'gtk':'changed'})
    def test_profile_selection(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'profile.json';rows=[dict(workers=1,physical=100,seconds=1.,rate=100.)]
            if cpu_count()>1:rows.append(dict(workers=2,physical=200,seconds=2.02,rate=200/2.02))
            r=dict(schema='p3-native-profile-v1',runtime=self.runtime,cpu_count=cpu_count(),samples=100,rows=rows,selected=1);save(p,r);self.assertEqual(choose(p,self.runtime)[0],1);self.assertEqual(choose(p,self.runtime|{'gtk':'changed'})[1],'conservative default (no matching profile)')
