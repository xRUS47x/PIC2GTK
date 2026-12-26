"""Guided policy and actual POST dispatch with an isolated job store."""
import base64
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from pic2gtk.server.http import Handler, Server, STRATEGY_SCHEMA
from pic2gtk.server.guided import resolve
from pic2gtk.storage.store import Store
from pic2gtk.rendering.pixels import png_bytes
from tests.unit.test_storage import fixture


class Guided(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        server = SimpleNamespace(settings={'workers': 'auto'}, worker_limit=12,
            performance={'schema': STRATEGY_SCHEMA, 'strategies': {
                family+'/'+strategy: dict(workers=12, chains=24)
                for family in ('small', 'medium', 'overlay', 'overlay-escape')
                for strategy in ('independent', 'dynamic')}},
            store=Store(Path(tmp.name)/'db', 'canonical-pair'),
            pool=SimpleNamespace(info=dict(mode='canonical-pair')),
            mutations=nullcontext(), ensure_workers=lambda n: None)
        server.execution = Server.execution.__get__(server)
        self.server = server
        self.png = base64.b64encode(png_bytes(fixture()[1])).decode()

    def post(self, url, **data):
        result = []
        handler = object.__new__(Handler)
        handler.server = self.server
        handler.guard = lambda _: True
        handler.route = lambda: (url, {})
        handler.body_json = lambda: data
        handler.reply = lambda status, value: result.extend((status, value))
        handler.do_POST()
        return result

    def test_auto(self):
        for side, overlay, budget, dynamic in [(32,False,8192,True),(33,False,16384,True),
                (64,False,16384,True),(65,False,32768,False),(76,True,32768,True)]:
            p = resolve(self.server,'auto',side,side,overlay)
            self.assertEqual((p['budget'],p['dynamic_budget']),(budget,dynamic))
        self.server.worker_limit = 4
        self.assertFalse(resolve(self.server,'auto',76,70,True)['dynamic_budget'])
        self.assertTrue(resolve(self.server,'auto',32,32,False)['dynamic_budget'])

    def test_partial_and_manual(self):
        del self.server.performance['strategies']['small/dynamic']
        self.assertFalse(resolve(self.server,'auto',32,32,False)['dynamic_budget'])
        self.server.performance = None
        self.assertFalse(resolve(self.server,'auto',32,32,False)['dynamic_budget'])
        self.server.settings['workers'] = 1
        self.server.worker_limit = 1
        self.assertFalse(resolve(self.server,'quality',32,32,False)['dynamic_budget'])

    def test_profiles_and_store(self):
        h,w = map(int,fixture()[1].shape[:2])
        for name,budget in [('auto',8192),('fast',4096),('balanced',16384),('quality',65536)]:
            code,plan = self.post('/api/plan',profile=name,w=w,h=h,overlay=False)
            self.assertEqual(code,200)
            code,result = self.post('/api/jobs',profile=name,png=self.png)
            self.assertEqual(code,201,result)
            self.assertEqual(result['plan'],plan)
            job = self.server.store.job(result['id'])
            self.assertEqual((job['budget'],len(job['chains']),job['worker_limit']),
                             (budget,plan['chains'],plan['workers']))
            self.assertEqual(bool(job['dynamic_budget']),name in ('auto','quality'))
            self.assertEqual(job['async_cooperation'],plan['dynamic_budget'])

    def test_no_injection(self):
        for bad in (None, '', 'custom', [], 'auto '):
            self.assertEqual(self.post('/api/jobs',profile=bad,png=self.png)[0],400)
        for key in ('budget','seed','chains','dynamic_budget','adaptive_math','workers','quality_depth'):
            self.assertEqual(self.post('/api/jobs',profile='auto',png=self.png,**{key:1})[0],400)
        for w,h,o in [(True,2,True),(512,512,True),(0,5,False),(5,5,1)]:
            self.assertEqual(self.post('/api/plan',profile='fast',w=w,h=h,overlay=o)[0],400)

    def test_manual_legacy(self):
        code,res = self.post('/api/jobs',png=self.png,budget=128,chains=2,seed=73)
        self.assertEqual(code,201,res)
        self.assertNotIn('plan',res)
        self.assertEqual(self.server.store.job(res['id'])['budget'],128)

    def test_wire_preview_without_job(self):
        import io
        import json
        self.server.allowed_hosts = {'localhost:8787'}
        class Request:
            def settimeout(self, seconds): pass
            def makefile(self, mode, size): return io.BytesIO(self.data)
            def sendall(self, buf): self.out.extend(buf)
        req = Request()
        payload = b'{"profile":"fast","w":80,"h":40,"overlay":false}'
        for origin, expected in [('http://localhost:8787',200), ('https://invalid.invalid',403)]:
            req.out = bytearray()
            req.data = (f'POST /api/plan HTTP/1.1\r\nHost: localhost:8787\r\nOrigin: {origin}\r\n'
                        'X-PIC2GTK-Client: rc4-p3\r\nContent-Type: application/json\r\n'
                        f'Content-Length: {len(payload)}\r\n\r\n').encode()+payload
            Handler(req, ('127.0.0.1',4444), self.server)
            head, body = req.out.split(b'\r\n\r\n')
            self.assertEqual(int(head.split()[1]),expected)
            if expected==200:
                self.assertEqual(json.loads(body)['budget'],4096)
        self.assertFalse(self.server.store.job_index())
