"""Full-range native RGB basis calibration plus a bounded L1 linear program.
A native basis is an approximation to GTK's quantized color map, not an exact
claim about internal compositing. All calibration renders consume search cap.
"""
import numpy as np
from scipy.optimize import linprog
from scipy.sparse import csr_matrix,eye,hstack,vstack
from pic2gtk.optimization.mathfit import colors,rgb,apply
from pic2gtk.core.integrity import require


class NumericalFailure(ArithmeticError):
    """The solver could not return a finite feasible direction."""

def l1_lp(A,r,x,radius):
    """min ||A*d-r||_1 + 0.002||d||_1, subject to RGB/trust bounds.
    Auxiliary variables encode the two absolute values; no integer-grid CSS.
    """
    n,k=A.shape;mat=csr_matrix(A);I=eye(n,format='csr');J=eye(k,format='csr')
    Z=csr_matrix((n,k));Q=csr_matrix((k,n))
    lhs=vstack([hstack([mat,-I,Z]),hstack([-mat,-I,Z]),hstack([J,Q,-J]),hstack([-J,Q,-J])],format='csr')
    bounds=list(zip(np.maximum(-radius,-x),np.minimum(radius,255-x)))+[(0,None)]*(n+k)
    sol=linprog(np.r_[np.zeros(k),np.ones(n),np.full(k,.002)],A_ub=lhs,b_ub=np.r_[r,-r,np.zeros(2*k)],bounds=bounds,method='highs')
    if not sol.success or sol.x is None or not np.isfinite(sol.x).all():raise NumericalFailure('bounded L1 program failed')
    return sol.x[:k]


def calibrate(parent,frame,target,probe,room):
    h,w=target.shape[:2];A,paths=colors(parent,w,h);x=rgb(parent,paths)
    # Render a shared black stack, then independently illuminate each color
    # stop. Alpha, geometry, masks and optical compositing remain fixed.
    zero=np.zeros_like(x);base=probe(apply(parent,paths,zero),'basis-black')
    if base is None:return None
    require(np.array_equal(base[...,3],frame[...,3]),'basis alpha drift')
    cols=[];keys=[]
    for i in range(len(paths)):
        if not room():break
        v=zero.copy();v[i]=255;f=probe(apply(parent,paths,v),'basis-white')
        if f is None:continue
        require(np.array_equal(f[...,3],frame[...,3]),'basis alpha drift')
        response=(f.astype(float)-base.astype(float)).reshape(-1,4)[:,:3]/255
        if np.any(response):cols.append(response);keys.append(i)
    return (paths,np.asarray(keys,int),np.stack(cols,axis=1),base) if keys else None


def optimize_basis(parent,frame,target,calibrated,radius,probe,room):
    paths,ix,A,_=calibrated;x=rgb(parent,paths);r=(target.astype(float)-frame.astype(float)).reshape(-1,4)[:,:3]
    d=np.stack([l1_lp(A[:,:,c],r[:,c],x[ix,c],radius) for c in range(3)],axis=1)
    for scale in (1.,.5,.25,1.5):
        if not room():break
        v=x.copy();v[ix]+=d*scale;probe(apply(parent,paths,v),'basis-l1',float(np.abs(r-np.einsum('nkc,kc->nc',A,d*scale)).sum()+np.abs(target[...,3].astype(float)-frame[...,3]).sum()))
    # Integer-neighbor proposals in the predicted descent direction. Native
    # acceptance, rather than fractional LP optimality, is authoritative.
    cand=[]
    for j,k in enumerate(ix):
        for c in range(3):
            for step in (-1,1,-2,2):
                if 0<=x[k,c]+step<=255:
                    gain=float(np.abs(r[:,c]).sum()-np.abs(r[:,c]-A[:,j,c]*step).sum());cand.append((gain,int(k),c,step))
    for gain,k,c,step in sorted(cand,reverse=True)[:8]:
        if not room() or gain<=0:break
        v=x.copy();v[k,c]+=step;probe(apply(parent,paths,v),'basis-integer')
    return 3
