"""Numerical, concurrency, and cooperative release boundary tests."""
import json, tempfile, threading, unittest, os, queue, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
import numpy as np
from tests.unit.test_storage import FakeScreen, fixture
from tests.unit.test_overlay import fixture as overlay_fixture
from pic2gtk.storage.store import Store,check_database_path,png_decode
from pic2gtk.storage.audit import audit
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.server.jobs import run_chain
from pic2gtk.reconstruction.overlay import bind
from pic2gtk.validation.regression_worker import wait_message

RT={'mode':'source-only','gtk':'fake-offline'}
class PipelineTests(unittest.TestCase):
    def test_worker_start_failure(self):
        ready=queue.Queue();ready.put(dict(error="test startup failure",index=0))
        with self.assertRaisesRegex(RuntimeError,"test startup failure"):
            wait_message(ready,[],time.monotonic()+3)
    def test_sidecar_single_observation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'data.sqlite3'
            p.touch()
            calls=[]
            orig=Path.lstat
            def observe(path):
                calls.append(path)
                return orig(path)
            with patch.object(Path,'lstat',observe):check_database_path(p)
            self.assertEqual(len(calls),4)
            self.assertEqual(len(set(calls)),4)
            q=Path(str(p)+'-wal')
            q.symlink_to(p)
            with self.assertRaises(ValueError):check_database_path(p)
            q.unlink();q.mkdir()
            with self.assertRaises(ValueError):check_database_path(p)
            q.rmdir();os.mkfifo(q)
            with self.assertRaises(ValueError):check_database_path(p)
    def test_concurrent_initialization_and_churn(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'memory.sqlite3';n=12;barrier=threading.Barrier(n)
            def churn(i):
                barrier.wait(timeout=10)
                for _ in range(25):
                    s=Store(path,'source-only')
                    with s.tx(True) as c:
                        c.execute("INSERT OR REPLACE INTO meta VALUES(?,?)",(f'test-{i}',str(_)))
                return i
            with ThreadPoolExecutor(max_workers=n) as pool:
                self.assertEqual(sorted(pool.map(churn,range(n))),list(range(n)))
            with Store(path,'source-only').tx() as c:
                self.assertEqual(c.execute("SELECT count(*) FROM meta WHERE k LIKE 'test-%'").fetchone()[0],n)
    def test_cooperative_pause_replay_and_release(self):
        _,target=fixture()
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'memory.sqlite3','source-only')
            jid=s.create(png_bytes(target),'cooperative',144,3,127,RT,remember=False,cooperative=True)
            self.assertEqual(s.job(jid)['cooperation'],'pioneer')
            self.assertEqual(s.claim('pioneer',RT),('chain',jid,0))
            self.assertIsNone(s.claim('other',RT))
            s.pause(jid);run_chain(s,FakeScreen(),RT,jid,0,'pioneer')
            self.assertEqual(s.job(jid)['status'],'paused')
            self.assertEqual(audit(s,jid)['status'],'PASS')
            s.resume(jid,RT);self.assertEqual(s.claim('pioneer',RT),('chain',jid,0))
            run_chain(s,FakeScreen(),RT,jid,0,'pioneer')
            j=s.job(jid);self.assertEqual(j['cooperation'],'released')
            self.assertEqual(audit(s,jid)['status'],'PASS')
            for i in (1,2):
                self.assertEqual(s.claim('other',RT),('chain',jid,i))
                run_chain(s,FakeScreen(),RT,jid,i,'other')
            j=s.job(jid);self.assertEqual(j['status'],'done')
            self.assertLessEqual(j['physical'],144)
            self.assertTrue(all(c['l1']<=j['chains'][0]['l1'] for c in j['chains']))
            self.assertEqual(audit(s,jid)['status'],'PASS')
            with s.tx(True) as c:
                cfg=json.loads(c.execute('SELECT config FROM jobs WHERE id=?',(jid,)).fetchone()[0])
                cfg['chain_warm']['1']['frame_sha256']='0'*64
                c.execute('UPDATE jobs SET config=? WHERE id=?',(json.dumps(cfg),jid))
            with self.assertRaises(ValueError):audit(s,jid)
    def test_cooperative_abandoned(self):
        _,target=fixture()
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'memory.sqlite3','source-only')
            jid=s.create(png_bytes(target),'cooperative',128,2,127,RT,remember=False,cooperative=True)
            s.claim('lost',RT);s.abandoned('lost')
            self.assertIsNone(s.claim('other',RT))
            self.assertEqual(s.job(jid)['desired'],'pause')
            self.assertEqual(audit(s,jid)['status'],'PASS')
            s.resume(jid,RT)
            self.assertEqual(s.claim('new',RT),('chain',jid,0))
    def test_overlay_jacobian_parity(self):
        raw,p,truth=overlay_fixture();o=bind(png_decode(raw),p,png_decode).overlay
        j=np.random.default_rng(42).normal(size=(*truth.shape,5))
        q=j[o.valid];rgb=q[:,:3,:]-o.valid_bg[...,None]*q[:,3:4,:]
        old=np.concatenate((rgb.reshape(-1,j.shape[-1]),.25*j[...,3,:][o.anchor]),axis=0)
        np.testing.assert_array_equal(o.jacobian(j),old)

if __name__=='__main__':unittest.main()
