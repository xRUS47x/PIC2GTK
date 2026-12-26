"""General image-derived optical components; all stops keep the P1 grammar.
A discontinuity is approximated with a bounded relative transition, not a
pixel mask. Region detection uses robust channel contrasts between strips.
"""
from copy import deepcopy
import numpy as np
from pic2gtk.reconstruction.infer import base,rgba,positions,fit_linear_system
from pic2gtk.rendering.forward import render,coordinate,stop_weights,effective_knots


def boundaries(e):
    out=[]
    for axis,angle in ((1,90),(0,180)):
        length=e.w if axis==1 else e.h
        if length<4:continue
        diff=np.mean(np.abs(np.diff(e.y,axis=axis)),axis=(0,2) if axis==1 else (1,2))
        median=float(np.median(diff));threshold=max(.025,2.4*median)
        for k in sorted(range(len(diff)),key=lambda k:(-diff[k],k))[:2]:
            fraction=(k+1)/length
            if diff[k]>=threshold and .12<=fraction<=.88:
                out.append((float(diff[k]),angle,100*fraction))
    return sorted(out,reverse=True)[:3]


def region_models(e):
    """Two optical areas, one transition band, fitted from both half-regions.
    Only full-box linear gradients; no raster patches or narrow stop lists.
    """
    for strength,angle,split in boundaries(e):
        for reverse in (False,True):
            direction=(angle+180)%360 if reverse else angle
            b=100-split if reverse else split
            coord=coordinate(dict(type='linear',geometry=[direction]),e.w,e.h,e.rect)
            low=coord<b/100;high=~low
            if not low.any() or not high.any():continue
            for r in e.radii[:2]:
                cover=e.coverage(r);alpha=np.divide(e.alpha,cover,out=np.zeros_like(cover),where=cover>.05).clip(0,1)
                for along in (angle,(angle+90)%360):
                    for n in (2,3,5):
                        p=positions('linear',n);g=dict(type='linear',geometry=[along],stops=[[s,[0,0,0,0]] for s in p]);basis=stop_weights(coordinate(g,e.w,e.h,e.rect),effective_knots(g));weight=cover*low
                        al=fit_linear_system(basis,alpha[...,None],weight)[:,0]
                        colors=fit_linear_system(basis,e.rgb,weight*e.alpha)
                        g['stops']=[[s,rgba(np.r_[c,a])] for s,c,a in zip(p,colors,al)]
                        # The overlay is transparent in one region and colored
                        # in the other. Alpha is estimated separately from RGB.
                        c=e._color(high);c[3]=np.median(alpha[high]);lo=max(0,b-4);hi=min(100,b+4)
                        if hi-lo<7.9999:continue
                        top=dict(type='linear',geometry=[direction],stops=[[round(lo,4),rgba(np.r_[c[:3],0])],[round(hi,4),rgba(c)]])
                        m=base([0,0,0,0],r);m['layers']=[top,g];yield 'region-linear',m


def optical_models(e):
    """Residual-independent alternative starts: neutral body and separate
    spatial light/dark lobes. Centers are derived by residual fitting, not
    widget-specific templates. Include an almost identity split for escape.
    """
    yield from region_models(e)
    for r in e.radii[:2]:
        # Start with a visible body but let alpha remain adjustable.
        m=base(e.color,r)
        for i in range(3):
            u=render(m,e.w,e.h);res=e.y-u
            # Pick the strongest fitted radial or linear correction, and
            # retain intermediate depths rather than just the last stack.
            pool=[]
            for kind,g in e.geometries(res,wide=True):
                n=3;layer=e.layer(kind,g,positions(kind,n),r,under=u,opacity=None)
                x=deepcopy(m);x['layers'].insert(0,layer)
                err=float(np.mean(np.abs(e.y-render(x,e.w,e.h))))
                pool.append((err,kind,x))
            if not pool:break
            _,_,m=min(pool,key=lambda z:z[0]);yield 'optical-stack',deepcopy(m)
