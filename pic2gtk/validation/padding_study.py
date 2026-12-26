"""Compare full-frame and padded-region reconstruction errors."""
import numpy as np
from pic2gtk.core.integrity import require

def aligned(t,f,b):
    x,y,w,h=b
    require(t.shape==f.shape and 0<=x<x+w<=t.shape[1] and 0<=y<y+h<=t.shape[0],'aligned geometry')
    d=np.abs(t.astype(np.int16)-f.astype(np.int16));inside=int(d[y:y+h,x:x+w].sum());total=int(d.sum());return dict(full_l1=total,full_mae=total/t.size,aligned_l1=inside,aligned_mae=inside/(w*h*4),padding_l1=total-inside,aligned_alpha_l1=int(d[y:y+h,x:x+w,3].sum()),channels_l1=[int(v) for v in d.sum(axis=(0,1))])
