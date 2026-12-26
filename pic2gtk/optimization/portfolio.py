"""Bounded mathematical grants using the production ledger, not a second search.
The wall-clock estimates are observations, not reproducible native costs.
"""
from copy import deepcopy
from time import perf_counter
import math
import warnings
import numpy as np
from pic2gtk.core.integrity import require,sha
from pic2gtk.core.models import emit
from pic2gtk.optimization.basis import calibrate,optimize_basis,NumericalFailure
from pic2gtk.optimization.coupled import dispatch

ARMS=('structural','basis','coupled')
MAX_PIXELS=4096

def eligible(target):
    h,w=target.shape[:2]
    return h*w<=MAX_PIXELS and max(h,w)<=256

def fresh():
    return {k:dict(calls=0,physical=0,gain=0,seconds=0.,failures=0,scale_rejected=0) for k in ARMS}

def check_stats(stats):
    require(isinstance(stats,dict) and set(stats)==set(ARMS),'mathematical arms')
    for k,v in stats.items():
        require(set(v)=={'calls','physical','gain','seconds','failures','scale_rejected'},'mathematical stats fields')
        require(all(type(v[x]) is int and v[x]>=0 for x in ('calls','physical','gain','failures','scale_rejected')) and type(v['seconds']) in (int,float) and math.isfinite(v['seconds']) and v['seconds']>=0,'mathematical counters')
        require(v['failures']<=v['calls'] and (v['calls'] or not any(v.values())),'mathematical counter bounds')

def choose(stats,index):
    # Half of grants reserved for the original strategy; bounded exploration
    # of each mathematical arm even if another arm has a strong early result.
    if index%2==0:return 'structural'
    if index%16==1:return 'basis'
    if index%16==3:return 'coupled'
    # No fictitious gain for an arm that produces no work. When every
    # arm is stagnant, explore coupled directions; Basis still has its
    # bounded periodic calibration slot.
    if not any(stats[k]['gain'] for k in ARMS):return 'coupled'
    return max(ARMS,key=lambda k:(stats[k]['gain']/(stats[k]['seconds']+.10+stats[k]['calls']*.002),-ARMS.index(k)))

class Portfolio:
    def __init__(self,target,seed,saved=None,clock=perf_counter):
        self.target=target;self.seed=seed;self.stats=deepcopy(saved) if saved is not None else fresh();check_stats(self.stats);self.clock=clock
    def snapshot(self):return deepcopy(self.stats)
    def run(self,arm,best,measure,seen,room,used,cap,cost,add_analytical,scale_risk):
        """Measure through P2's sole ledger; return even nonwinning probe frames
        to the solvers. A surrogate guard can veto a native improvement, but
        never promote a worse native result. No scale-reference PNG is assumed.
        """
        s=self.stats[arm];s['calls']+=1;tick=used();old=best().l1;start=self.clock();h,w=self.target.shape[:2];risk={}
        def ready():return room() and used()-tick+cost<=cap and best().l1>0
        def risk_of(model):
            key=emit(model)
            if key not in risk:risk[key]=scale_risk(model,w,h)
            return risk[key]
        def accept(member):
            anchor=best()
            if member.l1>=anchor.l1:return False
            a,b=risk_of(anchor.model),risk_of(member.model)
            ok=a is not None and b is not None and math.isfinite(a) and math.isfinite(b) and b<=a+max(.05,.05*a)
            if not ok:s['scale_rejected']+=1
            return ok
        def probe(model,op,pred=None):
            css=emit(model)
            if not ready() or sha(css.encode()) in seen:return None
            p=measure(op,css,model,None,sha(best().css.encode()),accept=accept)
            return p.frame if p is not None else None
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error',RuntimeWarning)
                parent=best()
                if arm=='basis':
                    calibration=calibrate(parent.model,parent.frame,self.target,probe,ready)
                    if calibration is not None:
                        for radius in (8,32,2,64):
                            if not ready():break
                            parent=best();add_analytical(optimize_basis(parent.model,parent.frame,self.target,calibration,radius,probe,ready))
                else:
                    # Cycle continuously across direction blocks, including
                    # across pauses; at most two bounded sweeps per grant.
                    for i in range(2):
                        if not ready():break
                        parent=best();add_analytical(dispatch(parent.model,parent.frame,self.target,self.seed,2*(s['calls']-1)+i+1,probe,ready))
        except (RuntimeWarning,FloatingPointError,np.linalg.LinAlgError,NumericalFailure):
            s['failures']+=1
        finally:
            s['physical']+=used()-tick;s['gain']+=old-best().l1;s['seconds']+=max(0.,self.clock()-start)
    def structural(self,fn,best,used):
        s=self.stats['structural'];s['calls']+=1;tick=used();old=best().l1;start=self.clock()
        try:return fn()
        finally:s['physical']+=used()-tick;s['gain']+=old-best().l1;s['seconds']+=max(0.,self.clock()-start)
