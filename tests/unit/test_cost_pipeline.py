"""Experimental scheduling, peer provenance and bounded exporter protocol."""
import json, tempfile, time, sys, socket, unittest
from pathlib import Path
import numpy as np
from tests.unit.test_storage import FakeScreen,fixture
from pic2gtk.core.integrity import sha
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.rendering.forward import premul_covered
from pic2gtk.storage.store import Store
from pic2gtk.storage.audit import audit
from pic2gtk.server.jobs import run_chain
from pic2gtk.server.http import check_port
from pic2gtk.export.process_io import PipeProcess
from pic2gtk.optimization.cost import next_cost_lane

RT={'mode':'source-only','gtk':'fake-offline'}
class CostPipelineTests(unittest.TestCase):
    def test_premul_parity(self):
        r=np.random.default_rng(42);c=r.random((76,70,4));cov=r.random((76,70,1))
        np.testing.assert_array_equal(premul_covered(c,cov),np.concatenate((c[...,:3]*c[...,3:4],c[...,3:4]),axis=-1)*cov)
    def test_cost_choice(self):
        s=dict(compact=100,growth=100);g=dict(compact=100,growth=100);a=dict(compact=2,growth=2)
        self.assertEqual(next_cost_lane(s,g,a,dict(compact=1000,growth=10),2,5320),'growth')
    def test_peer_exact_and_pause(self):
        m,target=fixture()
        for escape in (False,True):
            with self.subTest(escape=escape),tempfile.TemporaryDirectory() as d:
                s=Store(Path(d)/'db.sqlite3','source-only');jid=s.create(png_bytes(target),'async',256,2,127,RT,remember=False,async_cooperation=True,cost_aware=True)
                self.assertEqual(s.claim('one',RT),('chain',jid,0))
                self.assertEqual(s.claim('two',RT),('chain',jid,1))
                self.assertIsNone(s.peer_candidate(jid,0,'one',target,RT,10**9,set()))
                with s.tx(True) as c:
                    row=c.execute('SELECT config FROM jobs WHERE id=?',(jid,)).fetchone()
                    cfg=json.loads(row[0]);cfg['chain_warm']={'1':dict(model=m,frame_sha256=sha(target.tobytes()))}
                    c.execute('UPDATE jobs SET config=? WHERE id=?',(json.dumps(cfg),jid))
                run_chain(s,FakeScreen(),RT,jid,1,'two')
                q=s.peer_candidate(jid,0,'one',target,RT,10**9,set());self.assertEqual(q['member']['l1'],0)
                self.assertIsNone(s.peer_candidate(jid,0,'one',target,RT,10**9,{q['member']['css_sha256']}))
                s.pause(jid);self.assertIsNone(run_chain(s,FakeScreen(),RT,jid,0,'one'))
                self.assertEqual(audit(s,jid)['status'],'PASS')
                s.resume(jid,RT);self.assertEqual(s.claim('three',RT),('chain',jid,0))
                run_chain(s,FakeScreen(),RT,jid,0,'three',benchmark_escape=escape)
                report=audit(s,jid)['jobs'][0]['chains'][0]
                self.assertEqual(report['peer_exchange']['received'],1);self.assertEqual(report['l1'],0)
                self.assertEqual(report['peer_exchange']['physical'],1)
                self.assertIn('cost_policy',report)
    def test_duplex_large_frames(self):
        code="""import sys,struct
r=sys.stdin.buffer;w=sys.stdout.buffer
while True:
 h=r.read(4)
 if not h:break
 n=struct.unpack('<I',h)[0];b=r.read(n)
 w.write(struct.pack('<BI',int(b[0]==3),len(b))+b[::-1]);w.flush()
"""
        p=PipeProcess([sys.executable,'-u','-c',code])
        try:
            rows=[bytes([i])*100_000 for i in range(8)]
            self.assertEqual(p.exchange_frames(rows,time.monotonic()+10,100_000),[(int(i==3),b[::-1]) for i,b in enumerate(rows)])
            with self.assertRaises(ValueError):p.exchange_frames(rows+rows,time.monotonic()+10,100_000)
        finally:p.close()
    def test_export_prefetch_cache_and_error(self):
        from pic2gtk.export.exporter import Export
        code="""import sys,struct
r=sys.stdin.buffer;w=sys.stdout.buffer
w.write(b'P2GX1');w.flush()
while True:
 h=r.read(4)
 if not h:break
 n=struct.unpack('<I',h)[0];b=r.read(n)
 status=int(b==b'bad');payload=b'error' if status else b.upper()
 w.write(struct.pack('<BI',status,len(payload))+payload);w.flush()
"""
        with tempfile.TemporaryDirectory() as d:
            cli=Path(d)/'fake';cli.write_text('#!'+sys.executable+'\n'+code);cli.chmod(0o700)
            with Export(cli) as exp:
                exp.prefetch(['one','two','one','bad'])
                self.assertEqual(exp.calls,3)
                self.assertEqual(exp('one'),('ONE',None))
                self.assertEqual(exp('two'),('TWO',None))
                self.assertEqual(exp.calls,3)
                self.assertEqual(exp('bad'),(None,'export: error'))
                self.assertEqual(exp.calls,4)
                self.assertEqual(exp.requests,exp.calls+exp.hits)
                self.assertEqual(exp.starts,1)
    def test_port_preflight(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));sock.listen()
            with self.assertRaisesRegex(SystemExit,'Port .* unavailable'):check_port(dict(host='127.0.0.1',port=sock.getsockname()[1]))

if __name__=='__main__':unittest.main()
