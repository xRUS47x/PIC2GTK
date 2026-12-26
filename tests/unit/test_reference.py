"""Consolidation tests: numeric parity and fail-closed protocol mechanics.
Synthetic ledgers below are unit-test data, never native benchmark evidence.
"""
import tempfile,unittest,time,io,copy
from pathlib import Path
import numpy as np
from PIL import Image
from pic2gtk.rendering.forward import render,prepare_layer,mask
from pic2gtk.validation.synthetic_corpus import make_cases,perturb,model
from pic2gtk.optimization.parameters import blocks
from pic2gtk.optimization.optimize import optimize,fit_block,l1
from pic2gtk.core.paths import ROOT
from pic2gtk.storage.frame_codec import pack_frame
from pic2gtk.storage.frame_codec import unpack_frame
from pic2gtk.validation.reference_study import audit_reference,request
from pic2gtk.core.models import emit
from pic2gtk.core.integrity import sha,load,digest
from pic2gtk.rendering.pixels import premultiply

class ConsolidationTests(unittest.TestCase):
    def test_prepared_layer_exact_for_perturbations(self):
        n=0
        for c in make_cases():
            m=perturb(c['truth'],73,.08,True)
            for b in blocks(m):
                if b.color_key is not None or b.paths[0][0]!='layers':continue
                idx=b.paths[0][1];fn=prepare_layer(m,19,18,idx)
                for x in (b.vector(m),np.clip(b.vector(m)+.031,0,1)):
                    q=b.apply(m,x);np.testing.assert_array_equal(fn(q['layers'][idx]),render(q,19,18));n+=1
        self.assertGreater(n,100)
    def test_mask_direct_formula(self):
        # Independent straightforward pre-consolidation quadrature.
        w,h=19,18;x,y=np.meshgrid(np.arange(w)+.5,np.arange(h)+.5)
        for rect,rad in [((0.,0.,19.,18.),(3.2,5.1)),((1.7,.3,17.4,16.9),(7.7,6.1)),((0.,0.,19.,18.),(.00001,7.))]:
            l,t,r,b=rect;rx=min(rad[0],(r-l)/2);ry=min(rad[1],(b-t)/2);acc=np.zeros((h,w))
            for sy in range(4):
                yy=y+(sy+.5)/4-.5
                for sx in range(4):
                    xx=x+(sx+.5)/4-.5;d=np.minimum.reduce([xx-l,r-xx,yy-t,b-yy]);dx=np.maximum(np.maximum(l+rx-xx,xx-(r-rx)),0);dy=np.maximum(np.maximum(t+ry-yy,yy-(b-ry)),0);q=np.hypot(dx/rx,dy/ry);den=np.hypot(dx/(rx*rx),dy/(ry*ry));e=(1-q)*np.divide(q,den,out=np.full_like(q,min(rx,ry)),where=den>1e-12);d=np.where((dx>0)&(dy>0),np.minimum(d,e),d);acc+=np.clip(.5+d*4,0,1)
            np.testing.assert_array_equal(mask(w,h,rect,rad),acc/16)
    def test_fit_counters(self):
        m=perturb(make_cases()[-1]['truth'],73,.05,True);t=render(make_cases()[-1]['truth'],19,18,quantized=True);anchor=render(m,19,18,quantized=True)
        from collections import Counter
        b=next(b for b in blocks(m) if b.name=='layer0-geometry');p=Counter();q,g,n=fit_block(m,b,t,anchor,.10,profile=p)
        self.assertEqual(p['full_predictions']+p['partial_predictions'],n);self.assertEqual(p['full_predictions'],2);self.assertGreater(p['partial_predictions'],0);self.assertEqual(p['layer_calls'],1)
    def test_deadline_rejects_late_native_measurement(self):
        # Pure simulated transport; deliberately slow second measurement.
        class Fake:
            physical=0;cost=1
            def frame(self,m,w,h):
                self.physical+=1
                if self.physical>1:time.sleep(.06)
                return render(m,w,h,quantized=True)
        start=model([10,20,30,255]);target=render(model([90,120,160,255]),8,8,quantized=True)
        r,f=optimize(Fake(),target,start,8,'poll',0,time_limit=.04)
        self.assertEqual(r['final_l1'],r['initial_l1']);self.assertEqual(r['stop'],'time');self.assertTrue(any(x.get('late') for x in r['probes']));self.assertEqual(len(r['history']),1)
    def ledger_fixture(self):
        target=np.zeros((2,2,4),np.uint8);m=model([1,1,1,255]);frame=render(m,2,2,quantized=True);css=emit(m);c=dict(target_sha256=sha(target.tobytes()),start=m,seed=127);rt=dict(gtk='3.24.41',numpy='1.26.4',python='3.12.3',scope='native');cfg=dict(runtime=rt,bootstrap=512,additional=1024)
        def stage(cap,index,lane,attempt):
            row=['%064x'%attempt,attempt,lane,2,True,True,None];return dict(cap=cap,physical=2*(index+1),reserved=2*(index+1),seconds=.1,stop='budget',mae=l1(target,frame)/target.size,l1=l1(target,frame),css=css,css_sha256=sha(css.encode()),frame=pack_frame(frame),phases=[dict(name=f'phase_{index:06d}',record_sha256='0'*64,physical=2,reserved=2,ledger=[row])],profile=dict(sealed=True,optimizer={'mode':'adaptive-v4'},physical_delta=2,reserved=2*(index+1),measured={lane:1},gains={lane:1}))
        return target,c,cfg,dict(target_sha256=c['target_sha256'],optimizer='adaptive-v4',request=request(c,cfg,'adaptive-v4'),execution=rt,stages=[stage(512,0,'seed',1),stage(1536,1,'poll:local_poll',2)])
    def test_ledger_seed_not_adaptive(self):
        t,c,p,r=self.ledger_fixture();z=audit_reference(r,t,c,p,'adaptive-v4');self.assertEqual(z[0]['adaptive_pairs'],0);self.assertEqual(z[1]['adaptive_pairs'],1)
    def test_ledger_rejected_not_adaptive(self):
        t,c,p,r=self.ledger_fixture();s=r['stages'][1];s['phases'][0]['ledger'][0][4:]=[False,False,'rejected'];s['profile']['gains']={};z=audit_reference(r,t,c,p,'adaptive-v4');self.assertEqual(z[1]['adaptive_pairs'],0)
    def test_ledger_profile_forgery_rejected(self):
        t,c,p,r=self.ledger_fixture();r['stages'][1]['profile']['measured']={'poll:local_poll':65}
        with self.assertRaises(ValueError):audit_reference(r,t,c,p,'adaptive-v4')
    def test_ledger_duplicate_rejected(self):
        t,c,p,r=self.ledger_fixture();r['stages'][1]['phases'][0]['ledger'][0][0]=r['stages'][0]['phases'][0]['ledger'][0][0]
        with self.assertRaises(ValueError):audit_reference(r,t,c,p,'adaptive-v4')
    def test_ledger_wrong_frame_rejected(self):
        t,c,p,r=self.ledger_fixture();r['stages'][1]['frame']['sha256']='0'*64
        with self.assertRaises(ValueError):audit_reference(r,t,c,p,'adaptive-v4')
    def test_ledger_wrong_request_rejected(self):
        t,c,p,r=self.ledger_fixture();r['request']['memory']=True
        with self.assertRaises(ValueError):audit_reference(r,t,c,p,'adaptive-v4')
    def test_real_cohort_freeze_and_tamper(self):
        from pic2gtk.validation.holdout import freeze,read_cohort
        from pic2gtk.core.atomic_io import atomic
        runtime=ROOT/'data/runtime';runtime.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=runtime) as tmp:
            base=Path(tmp);source=base/'input';source.mkdir()
            for i in range(10):
                d=source/f'family{i}';d.mkdir();Image.new('RGBA',(3,3),(20+i,40,60,255)).save(d/'a.png')
            out=base/'sealed';freeze(source,out,'UNIT TEST synthetic stand-ins, not real holdout');p,_=read_cohort(out/'cohort.json');self.assertEqual(len(p['cases']),10)
            doc=load(out/'cohort.json');doc['plan']['cases'][0]['target_sha256']='0'*64;atomic(out/'cohort.json',doc)
            with self.assertRaises(ValueError):read_cohort(out/'cohort.json')
    def test_real_cohort_duplicate_rejected(self):
        from pic2gtk.validation.holdout import freeze
        runtime=ROOT/'data/runtime';runtime.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=runtime) as tmp:
            base=Path(tmp);source=base/'input';source.mkdir()
            for i in range(10):
                d=source/f'family{i}';d.mkdir();Image.new('RGBA',(3,3),(20,40,60,255)).save(d/'a.png')
            with self.assertRaises(ValueError):freeze(source,base/'sealed','UNIT TEST')

if __name__=='__main__':unittest.main(verbosity=2)
