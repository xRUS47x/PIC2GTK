"""Synthetic hard-stop grammar, coupled positions and final selection.
The simulated draw adapter exercises code paths only, not native evidence.
"""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
import numpy as np
from pic2gtk.core.models import import_css,emit,qualify,validate
from pic2gtk.optimization.parameters import blocks
from pic2gtk.optimization.optimize import fit_block,l1
from pic2gtk.rendering.forward import render,stop_weights
from pic2gtk.reconstruction.infer import ImageEvidence,axis_breaks,hard_models,structure
from pic2gtk.reconstruction.search import Member
from pic2gtk.export.compact import build_presentation
from pic2gtk.export.recommendation import build_recommendation,check_recommendation,score
from pic2gtk.storage.state import member_out
from pic2gtk.storage.store import make_winner,Store,check_winner
from pic2gtk.rendering.pixels import png_bytes
from pic2gtk.server.jobs import run_chain
from tests.unit.test_storage import FakeScreen

SOURCE='''button {
background-image: linear-gradient(to bottom,
  #b4c8a0 0%, #aabe96 42%, #78965a 42%, #6e8c50 100%);
}'''

def hard():
    return import_css(SOURCE,(24,32,4),normalize_seed=True)

class SimulatedDraws(FakeScreen):
    def __init__(self):
        super().__init__()
        self.widgets=SimpleNamespace(direct=SimpleNamespace(render=self.draw))
    def draw(self,css,w,h):
        # The last rule overrides the neutral baseline; the surrogate
        # defaults are also neutral. Never used as a production renderer.
        css=css[css.rfind('button.pic2gtk {'):]
        return render(import_css(css,(h,w,4),normalize_seed=True),w,h,quantized=True)
    def replay_frame(self,m,w,h):
        return self.frame(m,w,h)

def winner(m,f,target):
    return make_winner(target,member_out(Member(m,f,l1(target,f),emit(m),0)),None,'source-only',True)

class HardStopTests(unittest.TestCase):
    def test_seed_and_production_roundtrip(self):
        m=hard();self.assertEqual([p for p,c in m['layers'][0]['stops']],[0,42,42,100])
        self.assertTrue(qualify(emit(m)))
        self.assertEqual(import_css(emit(m),None),m)
        smooth=deepcopy(m);smooth['layers'][0]['stops'][2][0]=50
        self.assertNotEqual(structure(m),structure(smooth))
    def test_guardrails(self):
        m=hard()
        for ps in ([0,42,42.01,100],[0,0,42,100],[0,42,42,42,100],[0,42,42,93,100]):
            n=deepcopy(m);n['layers'][0]['stops']=[[p,[100,100,100,255]] for p in ps]
            with self.assertRaises(ValueError):validate(n)
        m['layers'][0].update(type='radial',geometry=[50,50,50,50])
        with self.assertRaises(ValueError):validate(m)
    def test_long_seed_preserves_dominant_step(self):
        rows=[(10,20,30),(11,21,31),(12,22,32),(60,70,80),(61,71,81),(62,72,82)]
        stops=', '.join(f'rgb({r},{g},{b}) {100*i/6:.8f}%' for j,(r,g,b) in enumerate(rows) for i in (j,j+1))
        m=import_css('a {background-image:linear-gradient(to bottom,'+stops+');}',(30,40,4),normalize_seed=True)
        s=m['layers'][0]['stops']
        self.assertLessEqual(len(s),5);self.assertEqual([c[:3] for p,c in s if p==50],[[12,22,32],[60,70,80]])
        self.assertTrue(qualify(emit(m)))
    def test_coupled_block_and_solver(self):
        m=hard();b=next(b for b in blocks(m) if b.linked)
        for x in (0.,.25,.5,1.):
            q=b.apply(m,[x],True);ss=q['layers'][0]['stops'];self.assertEqual(ss[1][0],ss[2][0])
        target=render(b.apply(m,[.6],True),32,24,quantized=True)
        anchor=render(m,32,24,quantized=True)
        q,_,_=fit_block(m,b,target,anchor,.4,max_nfev=5)
        self.assertTrue(qualify(emit(q)));self.assertEqual(q['layers'][0]['stops'][1][0],q['layers'][0]['stops'][2][0])
    def test_weight_discontinuity(self):
        t=np.array([.419999,.42,.420001])
        x=stop_weights(t,np.array([0,.42,.42,1.]))
        self.assertGreater(x[0,1],.999);self.assertEqual(x[1,2],1);self.assertGreater(x[2,2],.999)
        self.assertTrue(np.allclose(x.sum(axis=1),1))
    def test_image_only_horizontal_and_vertical(self):
        m=hard();f=render(m,32,24,quantized=True)
        e=ImageEvidence(f);edges=list(axis_breaks(e));self.assertTrue(any(g==[180] and abs(p-42)<3 for g,p in edges))
        self.assertTrue(any(qualify(emit(q)) for q in hard_models(e,m)))
        e2=ImageEvidence(f.transpose(1,0,2).copy());self.assertTrue(any(g==[90] for g,p in axis_breaks(e2)))

class CompactSelectionTests(unittest.TestCase):
    def test_occluded_layers_removed_exactly(self):
        n=SimulatedDraws();m=hard();m['bg']=[2,3,4,255]
        m['layers'] += [dict(type='linear',geometry=[170],stops=[[0,[20,10,5,255]],[100,[10,20,30,255]]])]
        f=n.frame(m,32,24)
        proof,draws=build_presentation(n,m,f)
        self.assertIsNotNone(proof);self.assertGreater(draws,3)
        self.assertEqual(len(proof['model']['layers']),1);self.assertEqual(proof['model']['bg'][3],0)
        self.assertEqual(len(m['layers']),2)
    def faint_model(self):
        m=hard()
        m['layers'].insert(0,dict(type='linear',geometry=[90],stops=[[0,[220,190,160,2]],[100,[225,192,161,2]]]))
        return m
    def test_recommendation_tolerance_and_integrity(self):
        n=SimulatedDraws();m=self.faint_model();f=n.frame(m,32,24);w=winner(m,f,f)
        simple=deepcopy(m);simple['layers'].pop(0)
        p,draws=build_recommendation(n,w,f,f,[simple])
        self.assertIsNotNone(p);self.assertGreater(draws,0)
        self.assertLess(p['complexity'],score(m))
        self.assertGreater(p['metrics']['mae'],0);self.assertLessEqual(p['metrics']['mae'],.25)
        self.assertTrue(check_recommendation(p,w,f,f))
        for key in ('metrics','checks','full_css'):
            bad=deepcopy(p)
            if key=='metrics':bad[key]['mae']=0
            elif key=='checks':bad[key][1]['absolute_difference']=10**9
            else:bad[key]+=' '
            with self.assertRaises(ValueError):check_recommendation(bad,w,f,f)
        self.assertEqual(w['source_css'],emit(m));self.assertEqual(w['metrics']['mae'],0)
    def test_persistence_preview_and_download(self):
        n=SimulatedDraws();m=self.faint_model();target=n.frame(m,32,24)
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'jobs.sqlite3','source-only');rt=dict(mode='source-only',manifest='test')
            jid=store.create(png_bytes(target),'synthetic',32,1,127,rt,seed_css=emit(m),remember=False)
            self.assertEqual(store.claim('test',rt),('chain',jid,0))
            run_chain(store,n,rt,jid,0,'test')
            state=store.job(jid);best=state['best'];self.assertEqual(state['status'],'done')
            self.assertIsNotNone(best['recommendation']);self.assertEqual(best['metrics']['mae'],0)
            preview=store.preview(jid,best['generation'],recommended=True)
            self.assertEqual(set(preview['assets']),{'target.png','recommended.png','recommended-diff.png','recommended-full.css','recommended-compact.css'})
            self.assertNotEqual(store.artifact(jid,'best.png')[0],store.artifact(jid,'recommended.png')[0])
            self.assertNotEqual(store.artifact(jid,'full.css')[0],store.artifact(jid,'recommended-full.css')[0])
            from pic2gtk.storage.audit import audit
            self.assertEqual(audit(store)['status'],'PASS')

if __name__=='__main__':unittest.main()
