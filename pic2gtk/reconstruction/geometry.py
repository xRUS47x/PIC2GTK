"""Alpha-support geometry. Only proposal generation uses a smaller coordinate box.
Every candidate is a regular full-canvas optical model and is scored natively
against the original full target. No hidden crop, resampling, or CSS patch size.
"""
from copy import deepcopy
from dataclasses import dataclass
import numpy as np
from pic2gtk.core.models import validate, emit, MAX_LAYERS
from pic2gtk.reconstruction.infer import ImageEvidence, base, positions, seed_models, edits, shortlist
from pic2gtk.reconstruction.regions import optical_models
from pic2gtk.rendering.forward import render

@dataclass(frozen=True)
class Box:
    x: int; y: int; w: int; h: int; W: int; H: int
    @classmethod
    def of(cls, target):
        H,W=target.shape[:2]; ys,xs=np.nonzero(target[...,3])
        if not len(xs):raise ValueError('empty alpha support')
        x,y=int(xs.min()),int(ys.min())
        return cls(x,y,int(xs.max())-x+1,int(ys.max())-y+1,W,H)
    @property
    def active(self):return (self.w,self.h)!=(self.W,self.H) and min(self.w,self.h)>=2
    def crop(self,a):return a[self.y:self.y+self.h,self.x:self.x+self.w]
    def descriptor(self):return dict(x=self.x,y=self.y,w=self.w,h=self.h,W=self.W,H=self.H,active=self.active)
    def radial(self,g):
        rx,ry,cx,cy=g
        # Radii are lengths; centers are positions. Map independently, not
        # by a uniform scale. Refuse out-of-grammar projections, never clamp.
        q=[rx*self.w/self.W,ry*self.h/self.H,(100*self.x+cx*self.w)/self.W,(100*self.y+cy*self.h)/self.H]
        if not (all(8<=v<=150 for v in q[:2]) and all(0<=v<=100 for v in q[2:])):return None
        # Retain exact absolute radius even in the native minimum-radius regime
        # by refusing transformed values outside the allowed domain above.
        return [round(v,4) for v in q]
    def lift(self,m):
        # Whole-box clipping, background colors, borders and shadows do not
        # transform as a translated content rectangle in the existing grammar.
        # Never silently approximate those modules as an exact transform.
        if m['bg'][3] or any(m['radius']) or m['border']['width'] or m['shadows'] or any(l['type']!='radial' for l in m['layers']):return None
        out=deepcopy(m)
        for l in out['layers']:
            g=self.radial(l['geometry'])
            if g is None:return None
            l['geometry']=g
        return validate(out)

class AlphaGeometry:
    def __init__(self,e):
        self.full=e;self.box=Box.of(e.target);self.crop=ImageEvidence(np.ascontiguousarray(self.box.crop(e.target))) if self.box.active else None
    def contour_geometries(self):
        """Axis-aligned alpha moments. No orientation or hard-ellipse claim.
        An opaque ellipse has variance R²/4, so 2 sigma is a useful scale
        hypothesis; also retain the extent-based ellipse for diffuse alpha.
        """
        e=self.crop
        z=e.alpha;mass=z.sum()
        cx=float((e.x*z).sum()/mass);cy=float((e.yy*z).sum()/mass)
        sx=float(np.sqrt(((e.x-cx)**2*z).sum()/mass));sy=float(np.sqrt(((e.yy-cy)**2*z).sum()/mass))
        for rx,ry,x,y in [(200*sx/e.w,200*sy/e.h,100*cx/e.w,100*cy/e.h),(50.,50.,50.,50.)]:
            if 8<=rx<=150 and 8<=ry<=150:yield [round(v,4) for v in (rx,ry,x,y)]
    def radial_layers(self,under=None,residual=None,wide=False):
        if self.crop is None:return
        e=self.crop
        hypotheses=list(self.contour_geometries())+[g for kind,g in e.geometries(residual,wide=wide) if kind=='radial']
        for key in dict.fromkeys(tuple(g) for g in hypotheses):
            g=list(key);kind='radial'
            if self.box.radial(g) is None:continue
            for n in ((3,5) if wide else (3,)):
                for opacity in ((None,) if under is None else (None,np.linspace(.8,0,n))):
                    l=e.layer(kind,g,positions(kind,n),[0,0],under=under,opacity=opacity)
                    # Test the inferred tail and compact-support hypothesis.
                    # The latter is not assumed correct: native full L1 decides.
                    yield l
                    if l['stops'][-1][1][3]:
                        z=deepcopy(l);z['stops'][-1][1][3]=0;yield z
    def seeds(self):
        if self.crop is None:return
        for l in self.radial_layers(wide=True):
            m=base([0,0,0,0]);m['layers']=[l];q=self.box.lift(m)
            if q is not None:yield 'seed-alpha-radial',q
    def optical(self):
        if self.crop is None:return
        e=self.crop;m=base([0,0,0,0]);
        # Greedy residual decomposition in the alpha support. Independent
        # optical proposals, never a native winner until measured on full PNG.
        for i in range(3):
            u=render(m,e.w,e.h);r=e.y-u;pool=[]
            for l in self.radial_layers(u,r,wide=True):
                x=deepcopy(m);x['layers'].insert(0,l);q=self.box.lift(x)
                if q is None:continue
                # The full image (including transparent margins) ranks lifts.
                err=float(np.mean(np.abs(self.full.y-render(q,self.full.w,self.full.h))))
                pool.append((err,emit(q),x,q))
            if not pool:break
            _,_,m,q=min(pool,key=lambda z:z[:2]);yield 'alpha-optical-stack',q
    def edits(self,m,frame):
        if self.crop is None:return
        # Optional compact support / background hypotheses are still full-box
        # models. A nonzero radial tail may paint the transparent margin.
        if m['bg'][3]:
            x=deepcopy(m);x['bg'][3]=0;yield 'alpha-clear-bg',validate(x)
        for i,l in enumerate(m['layers']):
            if l['type']=='radial' and l['stops'][-1][1][3]:
                x=deepcopy(m);x['layers'][i]['stops'][-1][1][3]=0;yield 'alpha-compact-tail',validate(x)
        if len(m['layers'])>=MAX_LAYERS:return
        # Fit an optical layer in the crop using the residual of the actual
        # full-box parent. Existing box-dependent modules are NOT transported.
        e=self.crop;u=self.box.crop(render(m,self.full.w,self.full.h));r=e.y-self.box.crop(frame).astype(float)/255
        if m['border']['width']:return # radial basis uses inner box; not equivalent
        for l in self.radial_layers(u,r):
            x=deepcopy(m);l=deepcopy(l);l['geometry']=self.box.radial(l['geometry']);x['layers'].insert(0,l)
            yield 'alpha-add-radial',validate(x)

    def seed_shortlist(self,seen,limit):
        # One shared native budget, no independent full searches. Preserve
        # baseline hypotheses and at least one normalized seed when possible.
        if limit<3:return shortlist(self.full,seed_models(self.full),seen,limit)
        quota=max(1,limit//3)
        original,n=shortlist(self.full,seed_models(self.full),seen,limit)
        normalized,k=shortlist(self.full,self.seeds(),seen,limit)
        chosen=[];keys=set()
        def add(row):
            if row[2] not in keys:chosen.append(row);keys.add(row[2])
        for row in original[:limit-quota]:add(row)
        for row in normalized:
            if len(chosen)>=limit:break
            add(row)
        for row in original:
            if len(chosen)>=limit:break
            add(row)
        # Preserve source order on ties; native winner is still pure L1.
        return chosen,n+k

    def optical_proposals(self):
        yield from optical_models(self.full);yield from self.optical()
    def edit_proposals(self,m,frame):
        yield from edits(self.full,m,frame);yield from self.edits(m,frame)
