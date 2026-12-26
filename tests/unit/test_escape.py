"""Offline tests of new search boundaries, exact fingerprint retention and migration."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from pic2gtk.core.integrity import sha,encode
from pic2gtk.core.models import emit
from pic2gtk.storage.state import Session,Paused
from pic2gtk.storage.audit import check_state,audit
from pic2gtk.storage.store import Store,png_decode,unseal,sealed
from pic2gtk.server.jobs import run_chain
from pic2gtk.server.workers import exclusive
from pic2gtk.reconstruction.search import search
from tests.unit.test_storage import FakeScreen,fixture
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.storage.frame_codec import pack_frame

class EscapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _,cls.target=fixture();cls.raw=png_bytes(cls.target);cls.target=png_decode(cls.raw);cls.cap=256
        c=[]
        def save(s,k):
            c.append((json.loads(encode(s)),set(k)))
            if len(c)==2:raise Paused()
        with unittest.TestCase().assertRaises(Paused):search(FakeScreen(),cls.target,cls.cap,127,session=Session(cls.target,commit=save),alpha_aware=True)
        cls.state,cls.keys=c[-1]
    def test_default_path_parity(self):
        a,f=search(FakeScreen(),self.target,256,127,alpha_aware=True)
        s=Session(self.target);b,g=search(FakeScreen(),self.target,256,127,session=s,alpha_aware=True,continuous=True)
        self.assertFalse(s.last['policy']['escape']['active']);self.assertEqual((a['css_sha256'],a['frame_sha256'],a['physical']),(b['css_sha256'],b['frame_sha256'],b['physical']));self.assertTrue(np.array_equal(f,g))
    def legacy_idle(self):
        s=copy.deepcopy(self.state);s['policy']['exit_reason']='idle-limit';s['policy']['idle']=12
        return s
    def test_legacy_idle_escape(self):
        s=Session(self.target,self.keys,self.legacy_idle());n=FakeScreen();r,_=search(n,self.target,512,127,session=s,continuous=True,alpha_aware=True)
        x=s.last['policy']['escape'];self.assertTrue(x['active']);self.assertGreater(x['spent'],0);self.assertEqual(x['start_physical'],self.state['search']['physical']);self.assertEqual(n.physical,r['physical']-x['start_physical']);self.assertTrue(self.keys<=s.seen);self.assertLessEqual(r['l1'],self.state['search']['best']['l1'])
        self.assertEqual(len(s.seen)-len(self.keys),n.physical)
        check_state(s.last,self.target,s.seen,512,127,1)
    def test_escape_pause_reopen(self):
        base=self.legacy_idle();full=Session(self.target,self.keys,base)
        r,_=search(FakeScreen(),self.target,512,127,session=full,continuous=True,alpha_aware=True)
        captured=[]
        def save(s,k):
            captured.append((json.loads(encode(s)),set(k)))
            raise Paused()
        with self.assertRaises(Paused):search(FakeScreen(),self.target,512,127,session=Session(self.target,self.keys,base,save),continuous=True,alpha_aware=True)
        state,keys=captured[0];self.assertTrue(state['policy']['escape']['active'])
        continued=Session(self.target,keys,state);v,_=search(FakeScreen(),self.target,512,127,session=continued,continuous=True,alpha_aware=True)
        self.assertEqual((r['css_sha256'],r['frame_sha256'],r['physical']),(v['css_sha256'],v['frame_sha256'],v['physical']))
        self.assertEqual(full.seen,continued.seen);self.assertEqual([(x['physical'],x['l1']) for x in r['history']],[(x['physical'],x['l1']) for x in v['history']])
        check_state(continued.last,self.target,continued.seen,512,127,1)
    def test_escape_audit_tamper(self):
        s=Session(self.target,self.keys,self.legacy_idle());search(FakeScreen(),self.target,256,127,session=s,continuous=True,alpha_aware=True)
        v=copy.deepcopy(s.last);v['policy']['escape']['spent']+=1
        with self.assertRaises(ValueError):check_state(v,self.target,s.seen,256,127,1)
    def test_exact_exit(self):
        t=np.zeros((4,4,4),np.uint8);t[:]=[20,40,60,255];s=Session(t);r,_=search(FakeScreen(),t,128,127,session=s,continuous=True)
        self.assertEqual(r['l1'],0);self.assertFalse(s.last['policy']['escape']['active']);self.assertLess(r['physical'],128)
