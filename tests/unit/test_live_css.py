"""Generated hard-stop seed, large render budget and nonmutating native preview contracts."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import base64
import urllib.request
import numpy as np
from pic2gtk.core.limits import MAX_BUDGET
from pic2gtk.core.models import import_css,emit,qualify
from pic2gtk.core.atomic_io import atomic
from pic2gtk.rendering.css_preview import neutral_rule
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.server.live_preview import compare
from pic2gtk.server.http import Server,read_settings
from pic2gtk.server.preferences import validate_form
from pic2gtk.storage.store import Store,png_decode
from pic2gtk.reconstruction.search import search
from pic2gtk.storage.state import Session
from tests.unit.test_storage import FakeScreen,fixture
from tests.unit.test_overlay import fixture as overlay_fixture


def sample_css():
    # Entirely generated unrelated test colors, no historical image data.
    stops=',\n'.join(f'#{i+30:02x}{i+60:02x}{i+90:02x} {n*100/21:.9f}%'
         for i in range(21) for n in (i,i+1))
    return f'widget.example {{ background-image: linear-gradient(to bottom, {stops}); border-radius: 3px; box-shadow: inset 0 0 0 2px rgba(90,180,120,.5), inset 0 0 0 1px #abc; }}'


class LiveCSS(unittest.TestCase):
    def test_seed_color_keywords_and_hard_stops(self):
        css=sample_css();notes=[]
        m=import_css(css,(23,25,4),normalize_seed=True,notes=notes)
        self.assertEqual(m['layers'][0]['geometry'],[180])
        self.assertTrue(qualify(emit(m)))
        self.assertLessEqual(len(m['layers'][0]['stops']),5)
        self.assertEqual(m['shadows'][1]['color'],[170,187,204,255])
        self.assertTrue(any('42 →' in n for n in notes))
        rule=neutral_rule(css)
        self.assertIn('linear-gradient(to bottom,',rule)
        self.assertEqual(rule.count('#'),43)
        self.assertIn('border-radius: 3px;',rule)
        self.assertNotIn('widget.example',rule)
        for bad in ['a {background-image:url(file.png);}', '@import "x"; a {border: none;}', 'a {border: none;} b {border: none;}']:
            with self.assertRaises(ValueError):neutral_rule(bad)

    def test_preserve_seed_and_large_budget(self):
        _,f=fixture();raw=png_bytes(f);css=sample_css()
        rt={'mode':'source-only','gtk':'fake-offline'}
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'db','source-only')
            for n in (10_000_002,16_777_216,2**32,MAX_BUDGET):
                jid=store.create(raw,'synthetic',n,2,127,rt,seed_css=css,remember=False)
                j=store.job(jid)
                self.assertEqual(j['budget'],n)
                self.assertEqual(sum(r['cap'] for r in j['chains']),n)
                self.assertEqual(j['seed_source'],css)
                self.assertEqual(j['physical'],0)
                self.assertEqual(j['warm_provenance'].count('42 →'),1)
            with self.assertRaises(ValueError):
                store.create(raw,'synthetic',MAX_BUDGET+2,1,127,rt)
            # Test a bounded session with a huge declared cap: pause after a
            # committed boundary rather than attempting billions of draws.
            from pic2gtk.storage.state import Paused
            m,t=fixture();t=t.copy();t[0,0,0]=min(int(t[0,0,3]),int(t[0,0,0])+1)
            def stop(*args):raise Paused()
            with self.assertRaises(Paused):
                search(FakeScreen(),t,16_777_216,session=Session(t,commit=stop,warm={'model':m}),continuous=True)

    def test_explicit_seed_no_cold_replacement(self):
        from pic2gtk.core.integrity import sha
        from pic2gtk.rendering.native import Rejected
        m,target=fixture();target=target.copy()
        source=import_css(sample_css(),target.shape,normalize_seed=True)
        snapshots=[]
        from pic2gtk.storage.state import Paused
        def boundary(state,seen):snapshots.append(state);raise Paused()
        session=Session(target,commit=boundary,warm={'model':source,'user_seed':True})
        with self.assertRaises(Paused):
            search(FakeScreen(),target,128,session=session,continuous=True)
        self.assertEqual(snapshots[0]['search']['initial_css_sha256'],sha(emit(source).encode()))
        self.assertEqual(snapshots[0]['search']['initial_physical'],1)
        class Rejecting(FakeScreen):
            def frame(self,*_):raise Rejected('synthetic native rejection')
        with self.assertRaisesRegex(ValueError,'no automatic replacement'):
            search(Rejecting(),target,128,session=Session(target,warm={'model':source,'user_seed':True}),continuous=True)

    def test_preview_metrics_and_raw_rule(self):
        target=np.full((3,4,4),255,np.uint8);frame=target.copy();frame[1,2,:3]=0
        css=sample_css()
        def draw(rule,w,h):
            self.assertEqual(rule,css);self.assertEqual((w,h),(4,3));return frame
        r=compare(target,css,draw)
        self.assertEqual(r['metrics']['mae'],765/48)
        self.assertEqual(r['metrics']['visible_exact_pixels'],11)
        self.assertEqual(png_decode(base64.b64decode(r['images']['render'])).tolist(),frame.tolist())
        self.assertEqual(r['mode'],'native-source-preview')
        self.assertIsNone(r['overlay_metrics'])

    def test_overlay_scope(self):
        from pic2gtk.reconstruction.overlay import bind
        raw,p,frame=overlay_fixture()
        target=bind(png_decode(raw),p,png_decode)
        r=compare(target,sample_css(),lambda *args:frame)
        self.assertEqual(r['overlay_metrics']['rgb_mae'],0)
        self.assertIn('isolated',r['images'])

    def test_prefs_and_http_preview_does_not_mutate_job(self):
        _,f=fixture();raw=png_bytes(f);rt={'mode':'source-only','gtk':'fake-offline'}
        prefs={'updated':123,'values':{'profile':'custom','budget':16_777_216,'seed':127,'reuse':False,'seedcss':sample_css(),'theme':'light'}}
        self.assertEqual(validate_form(prefs),prefs)
        with self.assertRaises(ValueError):validate_form({'updated':1,'values':{'budget':MAX_BUDGET+2}})
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);store=Store(root/'db','source-only');jid=store.create(raw,'unit',32,1,127,rt,remember=False)
            class Pool:
                info=rt
                def status(self):return []
            settings=read_settings(root);settings['port']=0
            srv=Server(root,store,Pool(),settings,'test')
            thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
            def post(path,data):
                req=urllib.request.Request(srv.url+path,data=json.dumps(data).encode(),headers={'Content-Type':'application/json','Origin':srv.url.rstrip('/'),'X-PIC2GTK-Client':'rc4-p3'})
                with urllib.request.urlopen(req,timeout=10) as res:return json.load(res)
            try:
                self.assertEqual(post('api/settings',{'form':prefs,'theme':'light'})['form'],prefs)
                self.assertEqual(read_settings(root)['form'],prefs)
                post('api/settings',{'form':{'updated':1,'values':{'budget':64}}})
                self.assertEqual(read_settings(root)['form'],prefs)
                with patch('pic2gtk.server.live_preview.render_external',return_value=png_decode(raw)):
                    a=post('api/css-preview',{'job':jid,'css':sample_css()})
                    b=post('api/css-preview',{'png':base64.b64encode(raw).decode(),'css':sample_css()})
                self.assertEqual(a['metrics']['mae'],0)
                self.assertEqual(a,b)
                j=store.job(jid)
                self.assertEqual(j['physical'],0)
                self.assertIsNone(j['best'])
                self.assertEqual(store.memory_count(),0)
                self.assertEqual(len(store.jobs()),1)
            finally:srv.shutdown();srv.server_close();thread.join(2)
