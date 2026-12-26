import copy,tempfile,unittest,warnings
from collections import Counter
from pathlib import Path
from unittest.mock import patch
import numpy as np
from pic2gtk.storage.state import Session,Paused
from pic2gtk.storage.audit import check_state,audit
from pic2gtk.storage.store import Store,png_decode,unseal
from pic2gtk.server.jobs import run_chain
from pic2gtk.reconstruction.search import search
from pic2gtk.optimization.portfolio import fresh,choose,Portfolio
from pic2gtk.optimization.basis import l1_lp,NumericalFailure
from pic2gtk.optimization.optimize import fit_block
from pic2gtk.optimization.parameters import blocks
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.core.models import emit
from tests.unit.test_storage import FakeScreen,fixture

class FinalTests(unittest.TestCase):
    def test_schedule(self):
        x=fresh();self.assertEqual(choose(x,5),'coupled');x['coupled'].update(calls=1,physical=20,gain=99,seconds=.1)
        self.assertEqual([choose(x,i) for i in (0,1,2,3,5,16,17,19)],['structural','basis','structural','coupled','coupled','structural','basis','coupled'])
    def test_numerical_warning_fallback(self):
        m,t=fixture();p=Counter()
        def warn(*a,**k):warnings.warn('degenerate solve',RuntimeWarning)
        with patch('pic2gtk.optimization.optimize.least_squares',side_effect=warn):q,g,n=fit_block(m,next(iter(blocks(m))),t,t,.1,profile=p)
        self.assertEqual(q,m);self.assertEqual(g,0);self.assertEqual(p['numerical_fit_failures'],1);self.assertGreater(n,0)
    def test_solver_failure(self):
        from types import SimpleNamespace
        with patch('pic2gtk.optimization.basis.linprog',return_value=SimpleNamespace(success=False,x=None)):
            with self.assertRaises(NumericalFailure):l1_lp(np.eye(2),np.ones(2),np.ones(2)*100,4)
    def test_scale_veto(self):
        from pic2gtk.reconstruction.search import Member
        from pic2gtk.core.integrity import sha
        m,t=fixture();q=copy.deepcopy(m);q['bg'][0]+=1
        incumbent=Member(m,t,100,emit(m),0);candidate=Member(q,t,90,emit(q),1);seen=set();physical=[0];current=[incumbent]
        def measure(op,css,model,pred,parent,*,accept):
            physical[0]+=1;seen.add(sha(css.encode()))
            if accept(candidate):current[0]=candidate
            return candidate
        def dispatch(parent,frame,target,seed,round_no,probe,room):probe(q,'coupled-probe');return 1
        with patch('pic2gtk.optimization.portfolio.dispatch',side_effect=dispatch):
            p=Portfolio(t,127);p.run('coupled',lambda:current[0],measure,seen,lambda:True,lambda:physical[0],8,1,lambda n:None,lambda model,*_:0 if model==m else 1)
        self.assertIs(current[0],incumbent);self.assertEqual(p.stats['coupled']['scale_rejected'],1);self.assertEqual(p.stats['coupled']['physical'],1)
    def test_escape_ledger_resume_tamper(self):
        _,t=fixture();captured=[]
        def commit(state,seen):
            if state['policy']['mathematical']['coupled']['calls']:
                captured.append((copy.deepcopy(state),set(seen)));raise Paused()
        with self.assertRaises(Paused):search(FakeScreen(),t,768,127,session=Session(t,commit=commit),continuous=True,alpha_aware=True,escape_start=True,adaptive_math=True)
        state,keys=captured[0];check_state(state,t,keys,768,127,1);self.assertTrue(state['policy']['escape']['active']);self.assertGreater(state['policy']['mathematical']['coupled']['physical'],0)
        s=Session(t,keys,state);r,_=search(FakeScreen(),t,768,127,session=s,continuous=True,alpha_aware=True,adaptive_math=True)
        check_state(s.last,t,s.seen,768,127,1);self.assertLessEqual(r['l1'],state['search']['best']['l1']);self.assertTrue(keys<=s.seen)
        tamper=copy.deepcopy(s.last);tamper['policy']['mathematical']['basis']['physical']+=1
        with self.assertRaises(ValueError):check_state(tamper,t,s.seen,768,127,1)
    def test_store_math(self):
        _,t=fixture();raw=png_bytes(t);n=FakeScreen();rt=n.info|{'manifest':'offline'}
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/'data.sqlite3';store=Store(db,'source-only');jid=store.create(raw,'math',768,1,127,rt,adaptive_math=True)
            store.claim('unit',rt);original=store.commit
            def commit(*args,**kwargs):
                pause=original(*args,**kwargs)
                if args[3]['policy']['mathematical']['basis']['calls']:
                    store.pause(jid);return True
                return pause
            store.commit=commit;self.assertIsNone(run_chain(store,n,rt,jid,0,'unit'));before=store.job(jid)
            store=Store(db,'source-only');store.resume(jid,rt);store.claim('unit',rt);r=run_chain(store,FakeScreen(),rt,jid,0,'unit');self.assertLessEqual(r['l1'],before['best']['l1']);self.assertEqual(audit(store)['status'],'PASS');self.assertTrue(store.job(jid)['adaptive_math']);self.assertEqual(store.memory_count(),1)
if __name__=='__main__':unittest.main()
