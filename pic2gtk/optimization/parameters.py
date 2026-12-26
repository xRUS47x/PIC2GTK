"""Normalized bounded parameter blocks with explicit CSS projection."""
from dataclasses import dataclass
from copy import deepcopy
import numpy as np
from pic2gtk.core.models import validate

@dataclass(frozen=True)
class Block:
    name: str
    paths: tuple
    limits: tuple
    color_key: tuple|None=None
    linked: tuple=()
    def vector(self,m):
        values=[]
        for path,(lo,hi) in zip(self.paths,self.limits):
            v=m
            for key in path:v=v[key]
            values.append((v-lo)/(hi-lo))
        return np.asarray(values,float)
    def apply(self,m,x,discrete=False):
        m=deepcopy(m)
        for path,(lo,hi),value in zip(self.paths,self.limits,np.clip(x,0,1)):
            v=m
            for key in path[:-1]:v=v[key]
            q=float(lo+value*(hi-lo))
            v[path[-1]]=int(np.floor(q+.5)) if discrete and self.color_key is not None else round(q,4) if discrete else q
        # A hard edge is one spatial coordinate with two independent colors.
        # Move both positions together in every optimizer path.
        for source,dest in self.linked:
            v=m
            for key in source:v=v[key]
            parent=m
            for key in dest[:-1]:parent=parent[key]
            parent[dest[-1]]=v
        if discrete:validate(m)
        return m


def blocks(m):
    def color(name,paths,key):
        p=tuple((*path,c) for path in paths for c in range(4))
        return Block(name,p,((0.,255.),)*len(p),key)
    yield color('bg',[('bg',)],('bg',))
    yield Block('radius',(('radius',0),('radius',1)),((0.,50.),)*2)
    if m['border']['width']>0:
        yield color('border-color',[('border','color')],('border',))
        yield Block('border-width',(('border','width'),),((.01,16.),))
    for i,l in enumerate(m['layers']):
        prefix=('layers',i)
        yield color(f'layer{i}-rgba',[prefix+('stops',j,1) for j in range(len(l['stops']))],('layer',i))
        limits=((0.,360.),) if l['type']=='linear' else ((8.,150.),(8.,150.),(0.,100.),(0.,100.))
        yield Block(f'layer{i}-geometry',tuple(prefix+('geometry',k) for k in range(len(limits))),limits)
        for j,(p,_) in enumerate(l['stops']):
            if j and l['stops'][j-1][0]==p:continue
            end=j+1 if j+1<len(l['stops']) and l['stops'][j+1][0]==p else j
            lo=l['stops'][j-1][0]+8 if j else 0.
            hi=l['stops'][end+1][0]-8 if end+1<len(l['stops']) else 100.
            # Serialized 4-decimal stops can lie a few ulps outside
            # arithmetic neighbour +/- 8 bounds; do not make a valid
            # native anchor infeasible. Only the grammar's existing 1e-4
            # tolerance is admitted, never a new dense-stop interval.
            if lo-p>0.00010000001 or p-hi>0.00010000001:
                raise ValueError('infeasible stop spacing')
            lo=min(lo,p);hi=max(hi,p)
            if hi-lo>1e-5:
                path=prefix+('stops',j,0)
                linked=((path,prefix+('stops',end,0)),) if end!=j else ()
                yield Block(f'layer{i}-stop{j}',(path,),((lo,hi),),linked=linked)
    for i,s in enumerate(m['shadows']):
        yield color(f'shadow{i}-rgba',[('shadows',i,'color')],('shadow',i))
        yield Block(f'shadow{i}-geometry',tuple(('shadows',i,'geometry',k) for k in range(4)),((-8.,8.),(-8.,8.),(0.,12.),(-8.,8.)))
