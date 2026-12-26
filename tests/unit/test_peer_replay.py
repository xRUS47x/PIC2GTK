"""Inject isolated peer faults and prove commit, resume, and replay isolation."""
import copy,json,tempfile,unittest
from pathlib import Path
import numpy as np
from tests.unit.test_storage import FakeScreen,fixture
from pic2gtk.core.models import emit
from pic2gtk.core.integrity import sha
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.rendering.native import Rejected
from pic2gtk.storage.store import Store,unseal
from pic2gtk.storage.audit import audit,check_state
from pic2gtk.server.jobs import run_chain,runtime_of

class ReplayTests(unittest.TestCase):
    def setup_job(self,d,*,dynamic=False,parent=False):
        m,t=fixture()
        s=Store(Path(d)/'memory.sqlite3','source-only')
        rt=runtime_of(FakeScreen())
        if parent:rt['manifest']=FINAL_17_PARENT
        jid=s.create(png_bytes(t),'peer fault test',512,2,127,rt,remember=False,async_cooperation=True,dynamic_budget=dynamic)
        s.claim('recipient',rt);s.claim('donor',rt)
        with s.tx(True) as c:
            j=s._job(c,jid);cfg=json.loads(j['config'])
            cfg['chain_warm']={'1':dict(model=m,frame_sha256=sha(t.tobytes()))}
            c.execute('UPDATE jobs SET config=? WHERE id=?',(json.dumps(cfg),jid))
        run_chain(s,FakeScreen(),rt,jid,1,'donor')
        self.assertEqual(s.job(jid)['chains'][1]['l1'],0)
        return s,jid,rt,m

    def fault(self,m,kind):
        css=emit(m)
        class Fault(FakeScreen):
            def frame(self,model,w,h):
                frame=super().frame(model,w,h)
                if emit(model)!=css:return frame
                if kind=='rejected':raise Rejected('injected candidate rejection')
                if kind=='fatal':raise RuntimeError('injected native-pair drift')
                frame=frame.copy();frame[0,0]=[0,0,0,255] if not np.array_equal(frame[0,0],[0,0,0,255]) else [255,255,255,255]
                return frame
        return Fault()

    def test_isolated_pixel_and_parser_fault(self):
        for kind in ('pixels','rejected'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as d:
                s,jid,rt,m=self.setup_job(d)
                # First recipient checkpoint includes real native-like seed.
                s.pause(jid);run_chain(s,FakeScreen(),rt,jid,0,'recipient')
                s.resume(jid,rt);s.claim('again',rt)
                # Commit rejection and pause to force an ownership/reload boundary.
                commit=s.commit
                def boundary(*a,**kw):
                    if a[3]['policy'].get('peer_rejected'):s.pause(jid)
                    return commit(*a,**kw)
                s.commit=boundary
                run_chain(s,self.fault(m,kind),rt,jid,0,'again')
                a=audit(s,jid);x=a['jobs'][0]['chains'][0]
                self.assertEqual(x['status'],'paused')
                self.assertEqual(len(x['peer_rejected']),1)
                self.assertEqual(x['peer_exchange']['received'],0)
                self.assertEqual(a['totals']['peer_rejected_physical'],1)
                q=x['peer_rejected'][0]
                self.assertEqual(q['expected']['css_sha256'],sha(emit(m).encode()))
                self.assertNotEqual(q['actual_frame'] and q['actual_frame']['sha256'],q['expected']['frame']['sha256'])
                before=s.job(jid);s=Store(s.path,'source-only');s.resume(jid,rt)
                while task:=s.claim('recovered',rt):run_chain(s,FakeScreen(),rt,jid,task[2],'recovered')
                after=s.job(jid)
                self.assertEqual(after['status'],'done');self.assertEqual(after['physical'],512- (256-before['chains'][1]['physical']))
                self.assertLessEqual(after['chains'][0]['l1'],before['chains'][0]['l1'])
                self.assertEqual(audit(s,jid)['totals']['peer_rejected'],1)
                # Tampered actual loss is rejected by an independent audit.
                with s.tx() as c:
                    row=s._chain(c,jid,0);state=unseal(row['checkpoint'],row['checkpoint_sha']);keys=[bytes(r[0]).hex() for r in c.execute('SELECT hash FROM seen WHERE job=? AND idx=0',(jid,))];_,target=s._job_target(c,s._job(c,jid))
                state['policy']['peer_rejected'][0]['actual_l1']=123456789
                with self.assertRaises(ValueError):check_state(state,target,keys,row['cap'],row['seed'],1)

    def test_equal_score_drift_and_persistent_circuit_breaker(self):
        from pic2gtk.reconstruction.search import Member,search
        from pic2gtk.storage.state import Session,Paused,member_out
        from pic2gtk.core.integrity import encode
        m,target=fixture()
        # Same integer objective, different pixel bytes: score equality alone
        # must never qualify a peer. Distinct models simulate three donors.
        f=target.copy();g=target.copy()
        for frame,x in ((f,3),(g,4)):
            old=int(frame[5,x,0]);frame[5,x,0]=old-1 if old else old+1
        self.assertNotEqual(sha(f.tobytes()),sha(g.tobytes()))
        candidates=[]
        for i in range(3):
            a=copy.deepcopy(m);a['bg'][0]+=10+i
            entry=member_out(Member(a,f,1,emit(a),0))
            candidates.append(dict(source_idx=i+1,source_physical=10,
                                   source_checkpoint_sha256=str(i+1)*64,member=entry))
        blocked={emit(x['member']['model']) for x in candidates}
        class Fault(FakeScreen):
            def frame(self,model,w,h):
                if emit(model) in blocked:self.physical+=1;return g.copy()
                return super().frame(model,w,h)
        def peer(score,seen):
            return next((x for x in candidates if x['member']['css_sha256'] not in seen and score>1),None)
        captured=[]
        def commit(state,seen):
            if len(state['policy'].get('peer_rejected',[]))==3:
                captured.append((json.loads(encode(state)),set(seen)))
                raise Paused()
        with self.assertRaises(Paused):
            search(Fault(),target,1024,127,session=Session(target,commit=commit,peer=peer),continuous=True)
        state,keys=captured[0]
        self.assertEqual(len(state['policy']['peer_rejected']),3)
        for q in state['policy']['peer_rejected']:
            self.assertEqual(q['actual_l1'],q['expected']['l1'])
            self.assertNotEqual(q['actual_frame']['sha256'],q['expected']['frame']['sha256'])
        check_state(state,target,keys,1024,127,1)
        def forbidden(*args):self.fail('circuit breaker reopened after restart')
        saved=Session(target,keys,state,peer=forbidden)
        self.assertEqual(saved.peer_blocked,blocked)
        result,_=search(FakeScreen(),target,1024,127,session=saved,continuous=True)
        self.assertEqual(result['physical'],1024)
        self.assertEqual(len(saved.last['policy']['peer_rejected']),3)
        self.assertNotIn(result['css_sha256'],{sha(x.encode()) for x in blocked})
        check_state(saved.last,target,saved.seen,1024,127,1)

    def test_fatal_native_pair_not_swallowed(self):
        with tempfile.TemporaryDirectory() as d:
            s,jid,rt,m=self.setup_job(d)
            with self.assertRaisesRegex(RuntimeError,'native-pair drift'):run_chain(s,self.fault(m,'fatal'),rt,jid,0,'recipient')


if __name__=='__main__':unittest.main()
