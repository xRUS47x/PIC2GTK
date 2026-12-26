"""Experimental fixed-background native objective.

The recovered RGBA is a proposal scaffold, not ground truth. Every native
candidate is composited over the fixed local background before scoring.
Mask 0 excludes occlusions/unknowns; 1 measures RGB only; 2 additionally
anchors alpha to the independently fitted spatial profile (weak regularizer).
No background pixels become part of the output CSS or winner PNG.
"""
import base64
import numpy as np
from pic2gtk.core.integrity import require, sha, encode

SCHEMA = 'overlay-objective-v1'


def decode(value, max_bytes):
    require(isinstance(value, str) and len(value) <= 4*((max_bytes+2)//3), 'Overlay: data size')
    return base64.b64decode(value, validate=True)


class OverlayTarget(np.ndarray):
    """Only the full, explicitly bound target carries an objective.
    Derived arrays (slices, numeric operations, forward model inputs) do not."""
    def __array_finalize__(self, obj):
        self.overlay = None


def objective(target):
    return getattr(target, 'overlay', None)


class OverlayObjective:
    def __init__(self, target, payload, png_decode):
        require(type(payload) is dict and set(payload)=={'schema','source','background','mask','box','kind','seed_css'}, 'Overlay: input fields')
        require(payload['schema']==SCHEMA and payload['kind'] in ('tile','stripes','reference'), 'Overlay: background cannot be determined reliably')
        require(isinstance(payload['seed_css'],str) and len(payload['seed_css'].encode())<=8192, 'Overlay: seed model')
        box=payload['box'];h,w=target.shape[:2]
        require(type(box) is dict and set(box)=={'x','y','w','h'} and all(type(v) is int for v in box.values()), 'Overlay: region')
        x,y=box['x'],box['y']
        require(box['w']==w and box['h']==h and min(x,y)>=0, 'Overlay: region size')
        self.source_bytes=decode(payload['source'],4*1024*1024)
        src=png_decode(self.source_bytes)
        require(np.all(src[...,3]==255) and x+w<=src.shape[1] and y+h<=src.shape[0], 'Overlay: opaque screenshot and valid region required')
        self.observed=np.ascontiguousarray(src[y:y+h,x:x+w])
        self.observed_rgb=self.observed[...,:3].astype(np.int32)
        bg=decode(payload['background'],w*h*3)
        mask=decode(payload['mask'],w*h)
        require(len(bg)==w*h*3 and len(mask)==w*h, 'Overlay: background/mask size')
        self.background=np.frombuffer(bg,np.uint8).reshape(h,w,3)
        self.mask=np.frombuffer(mask,np.uint8).reshape(h,w)
        require(np.all(self.mask<=2), 'Overlay: mask values')
        self.valid=self.mask>0;self.anchor=self.mask==2
        n=int(self.valid.sum());a=int(self.anchor.sum())
        require(n>=max(12,(w*h+1)//2) and a>=max(8,(w*h+1)//2), 'Overlay: too few reliable measurement pixels')
        self.bg=self.background.astype(np.int32)
        self.bg_float=self.bg.astype(float)/255
        # Bounded 8-bit loss kernel; product + 127 <= 65152 (uint16).
        self.loss_bg=self.background.astype(np.uint16)
        self.loss_observed=self.observed_rgb.astype(np.int16)
        self.alpha=np.asarray(target[...,3],dtype=np.int32)
        self.loss_alpha=self.alpha.astype(np.int16)
        self.valid_bg=self.bg_float[self.valid]
        self.valid_observed=self.observed_rgb[self.valid]/255
        self.anchor_alpha=self.alpha[self.anchor]/255
        self.digest=sha(encode(payload))
        self.info=dict(schema=SCHEMA, background=payload['kind'], box=box, measured=n, anchored=a, excluded=w*h-n, objective_sha256=self.digest)

    def composite(self, frame):
        f=np.asarray(frame,dtype=np.int32)
        rgb=f[...,:3]+((255-f[...,3:4])*self.bg+127)//255
        return np.concatenate([np.clip(rgb,0,255),np.full((*self.mask.shape,1),255)],axis=2).astype(np.uint8)

    def errors(self, frame):
        c=self.composite(frame)
        rgb=np.abs(c[...,:3].astype(np.int32)-self.observed_rgb)
        alpha=np.abs(np.asarray(frame[...,3],dtype=np.int32)-self.alpha)
        return rgb,alpha

    def loss(self, frame):
        # No diagnostic RGBA construction, 32-bit conversion, or large
        # advanced-index copies in the hot path. The report remains the
        # independent reference implementation and uses the same rounding.
        f=np.asarray(frame)
        if f.dtype!=np.uint8:
            rgb,alpha=self.errors(frame)
            return int(4*rgb[self.valid].sum()+alpha[self.anchor].sum())
        x=f.astype(np.uint16)
        c=x[...,:3]+((255-x[...,3:4])*self.loss_bg+127)//255
        rgb=np.abs(np.minimum(c,255).astype(np.int16)-self.loss_observed)
        alpha=np.abs(f[...,3].astype(np.int16)-self.loss_alpha)
        return int(4*(rgb*self.valid[...,None]).sum()+(alpha*self.anchor).sum())

    def report(self, frame):
        rgb,alpha=self.errors(frame)
        r=rgb[self.valid];a=alpha[self.anchor]
        return dict(score=int(4*r.sum()+a.sum()), rgb_mae=float(r.mean()), exact_pixels=int((r.max(axis=1)==0).sum()), measured=int(len(r)), max_channel_error=int(r.max()), alpha_mae=float(a.mean()), excluded=int(self.mask.size-len(r)))

    def residual(self, frame):
        # Continuous native-anchored surrogate in the same observation space.
        f=np.asarray(frame)
        from pic2gtk.rendering.numeric import project
        fast=project(self,f,False)
        if fast is not None:return fast
        q=f[self.valid]
        rgb=q[:,:3]+(1-q[:,3:4])*self.valid_bg-self.valid_observed
        alpha=f[...,3][self.anchor]-self.anchor_alpha
        return np.concatenate([rgb.ravel(), .25*alpha])

    def jacobian(self, jac):
        j=np.asarray(jac)
        from pic2gtk.rendering.numeric import project
        fast=project(self,j,True)
        if fast is not None:return fast
        q=j[self.valid]
        n=len(q)*3
        out=np.empty((n+int(self.anchor.sum()),j.shape[-1]),dtype=np.result_type(j,self.valid_bg))
        rgb=out[:n].reshape(len(q),3,j.shape[-1])
        np.multiply(self.valid_bg[...,None],q[:,3:4,:],out=rgb)
        np.subtract(q[:,:3,:],rgb,out=rgb)
        out[n:]=.25*j[...,3,:][self.anchor]
        return out

    def background_frame(self):
        return np.concatenate([self.background,np.full((*self.mask.shape,1),255,np.uint8)],axis=2)

    def mask_frame(self):
        colors=np.array([[45,95,210,255],[255,185,40,255],[45,188,115,255]],np.uint8)
        return colors[self.mask]

    def diff_frame(self, frame):
        rgb,_=self.errors(frame)
        out=np.zeros_like(self.observed)
        out[...,0]=np.minimum(255,5*rgb.max(axis=2))
        out[...,3]=255
        out[~self.valid]=[45,95,210,255]
        return out


def bind(target,payload,png_decode):
    if payload is None:return target
    a=np.asarray(target).view(OverlayTarget)
    a.overlay=OverlayObjective(a,payload,png_decode)
    return a


def target_identity(target):
    obj=objective(target)
    return sha(target.tobytes()) if obj is None else sha(target.tobytes()+bytes.fromhex(obj.digest))
