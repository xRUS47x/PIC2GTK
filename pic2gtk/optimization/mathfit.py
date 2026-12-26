"""Shared optical RGB basis and color-stop access for Basis and Coupled.
All coordinates are optical model parameters, never pixels in exported CSS.
Fixed geometry and alpha imply a linear RGB map for source-over composition.
"""
from copy import deepcopy
import numpy as np
from pic2gtk.rendering.forward import components
from pic2gtk.core.models import validate


def colors(model,w,h):
    """Return the RGB design matrix in byte units and color-stop paths.
    Each column is coverage * interpolated alpha * stop basis * suffix
    transmittance. RGB is affine with zero intercept (all components included).
    """
    trans=np.ones((h,w));cols=[];paths=[]
    for key,c,basis,m in reversed(list(components(model,w,h))):
        a=c[...,3]*m
        if key[0]=='layer': pp=[('layers',key[1],'stops',j,1) for j in range(basis.shape[-1])]
        elif key[0]=='shadow': pp=[('shadows',key[1],'color')]
        elif key[0]=='border': pp=[('border','color')]
        else: pp=[('bg',)]
        for j,p in enumerate(pp):
            cols.append((trans*a*basis[...,j]).ravel());paths.append(p)
        trans*=1-a
    return np.stack(cols,axis=1),paths


def get(m,p):
    for k in p:m=m[k]
    return m


def rgb(m,paths):return np.array([get(m,p)[:3] for p in paths],float)

def apply(m,paths,x):
    y=deepcopy(m)
    for p,c in zip(paths,np.clip(np.floor(x+.5),0,255).astype(int)):
        get(y,p)[:3]=c.tolist()
    return validate(y)
