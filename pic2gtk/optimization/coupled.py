"""Native directional secants over the full optical parameter space.
The linearization is empirical and local, not an exact GTK derivative.
"""
from copy import deepcopy
import numpy as np
from scipy.optimize import lsq_linear
from pic2gtk.optimization.parameters import blocks
from pic2gtk.core.models import validate,emit
from pic2gtk.optimization.mathfit import get
from pic2gtk.optimization.basis import NumericalFailure


def directions(model):
    return [(b,i) for b in blocks(model) for i in range(len(b.paths))]


def combine(parent,changes,weights):
    """Apply measured scalar displacements. Sequential stop projection keeps
    neighbor-dependent spacing feasible even when adjacent stops are selected.
    """
    m=deepcopy(parent)
    for (name,path,delta),weight in zip(changes,weights):
        b=next((v for v in blocks(m) if v.name==name and path in v.paths),None)
        if b is None:continue
        i=b.paths.index(path);v=b.vector(m);lo,hi=b.limits[i]
        v[i]+=float(delta*weight)/(hi-lo);m=b.apply(m,v,True)
    return validate(m)


def solve_directional(A,r,iterations=5):
    """Bounded L1 IRLS in measured native pixel-difference coordinates."""
    z=np.zeros(A.shape[1]);k=len(z)
    for _ in range(iterations):
        wt=1/np.sqrt(np.maximum(.75,np.abs(r-A@z)))
        aug=np.vstack([A*wt[:,None],np.eye(k)*.06]);v=np.r_[r*wt,np.zeros(k)]
        sol=lsq_linear(aug,v,bounds=(np.zeros(k),np.full(k,1.5)),method='bvls',max_iter=40)
        if not sol.success or not np.isfinite(sol.x).all():raise NumericalFailure('bounded directional solve failed')
        z=sol.x
    return z


def dispatch(parent,frame,target,seed,round_no,probe,room):
    ds=directions(parent);width=16;sweep=max(1,(len(ds)+width-1)//width);cycle=(round_no-1)//sweep;part=(round_no-1)%sweep
    rng=np.random.default_rng(np.random.SeedSequence([seed,cycle,4405]));ix=rng.permutation(len(ds))[part*width:(part+1)*width]
    amp=(1/255,2/255,4/255,.002,.02,.05)[cycle%6]
    residual=(target.astype(float)-frame.astype(float)).ravel();old=float(np.abs(residual).sum());cols=[];changes=[];quality=[]
    for j in ix:
        if not room():break
        b,i=ds[int(j)];path=b.paths[i];v=b.vector(parent);lo,hi=b.limits[i];d=max(amp,1/255) if b.color_key is not None else amp
        options=[]
        for sign in (-1,1):
            if not room():break
            q=v.copy();q[i]+=sign*d;m=b.apply(parent,q,True)
            if emit(m)==emit(parent):continue
            nf=probe(m,'coupled-probe')
            if nf is None:continue
            df=(nf.astype(float)-frame.astype(float)).ravel()
            if not np.any(df):continue
            delta=get(m,path)-get(parent,path);merit=old-float(np.abs(residual-df).sum());options.append((merit,float(np.linalg.norm(df)),df,delta))
        if options:
            merit,_,df,delta=max(options,key=lambda a:(a[0],a[1]));cols.append(df);changes.append((b.name,path,delta));quality.append(merit)
    if not cols or not room():return 0
    A=np.stack(cols,axis=1);z=solve_directional(A,residual)
    for scale in (1.,.5,1.5,.25):
        if not room():break
        v=z*scale;m=combine(parent,changes,v);probe(m,'coupled-joint',float(np.abs(residual-A@v).sum()))
    # Native-informed discrete subset: joint directions can improve where a
    # single rounded parameter cannot. Test sparse pairs and top directions.
    ix=sorted(range(len(quality)),key=lambda i:(-quality[i],i))[:5]
    for a,b in zip(ix,ix[1:]):
        if not room():break
        v=np.zeros(len(cols));v[[a,b]]=1.;probe(combine(parent,changes,v),'coupled-pair',float(np.abs(residual-A@v).sum()))
    return 5
