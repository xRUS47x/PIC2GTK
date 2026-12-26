"""Deterministic, family-separated synthetic validation corpus. No hidden target
parameters are passed to optimizers: only fixed structure/start and native pixels.
The tests distinguish local recovery from blind inference."""
from copy import deepcopy
import numpy as np
from pic2gtk.optimization.parameters import blocks


from pic2gtk.core.model_builders import linear, radial, model

def make_cases():
    # These are deliberately distinct fixed families. Holdout is sealed for
    # the protocol, not a claim that the developer has never seen these fixtures.
    a=[[0,[25,50,90,255]],[100,[200,220,245,255]]]
    b=[[0,[245,245,255,170]],[45,[95,160,230,110]],[100,[10,20,50,0]]]
    c=[[0,[170,80,40,230]],[35,[245,150,60,180]],[100,[50,20,20,30]]]
    families=[
      ('flat','dev',model([67,112,190,173])),
      ('linear','dev',model([0,0,0,0],[linear(37,a)])),
      ('radial','dev',model([45,70,100,150],[radial([72,35,34,65],b)])),
      ('alpha-stack','dev',model([30,50,80,100],[radial([61,42,45,20],b),linear(135,c)])),
      ('rounded','dev',model([40,90,155,255],[linear(180,b)],(42,35))),
      ('border','dev',model([140,165,190,255],[linear(90,c)],(28,38),dict(width=2,color=[10,20,45,185]))),
      ('inset-shadow','dev',model([150,180,200,255],[linear(180,b)],(25,40),shadows=[dict(geometry=[1,1,3,1],color=[5,20,45,140],inset=True)])),
      ('outer-shadow','dev',model([110,145,185,170],[],(40,40),shadows=[dict(geometry=[2,2,4,0],color=[10,15,20,150],inset=False)])),
      ('oblique-translucent','holdout',model([100,45,80,110],[linear(231,[[8,[20,200,180,12]],[51,[210,70,80,192]],[91,[250,240,100,100]]])],(0,0))),
      ('elliptic-gloss','holdout',model([85,65,110,220],[radial([37,76,78,27],c),linear(14,a)],(50,22))),
      ('four-layer','holdout',model([25,30,40,190],[radial([33,22,55,14],b),linear(254,c),radial([105,80,70,80],b),linear(180,a)],(35,40))),
      ('frame-and-gloss','holdout',model([55,95,135,210],[radial([60,25,48,13],b),linear(180,c)],(20,35),dict(width=1,color=[22,38,65,220]),[dict(geometry=[0,1,2,0],color=[10,15,25,100],inset=True)])),
      ('six-layer','holdout',model([25,30,40,150],[radial([33+i*7,25+i*4,20+i*11,14+i*10],b if i%2 else c) for i in range(6)],(16,25))),
      ('eight-layer','holdout',model([12,36,64,100],[linear((i*47+12)%360,b if i%2 else c) if i%3==0 else radial([28+i*8,22+i*6,10+i*11,8+i*12],c if i%2 else b) for i in range(8)],(22,18))),
      ('ten-layer','holdout',model([22,30,48,170],[radial([20+i*8,15+i*8,5+i*10,8+i*9],b if i%2 else c) for i in range(10)],(40,25))),
    ]
    return [dict(id=name,split=split,truth=m,sizes=[[19,18],[64,32],[128,64]]) for name,split,m in families]


def perturb(m,seed,amount=.06,all_blocks=False):
    rng=np.random.default_rng(seed);out=deepcopy(m)
    names=[b.name for b in blocks(out)]
    if not all_blocks:names=[names[int(rng.integers(len(names)))]]
    for name in names:
        b=next((b for b in blocks(out) if b.name==name),None)
        if b is None:continue
        x=b.vector(out);delta=rng.uniform(-amount,amount,len(x))
        if not all_blocks:
            j=int(rng.integers(len(x)));z=np.zeros_like(delta);z[j]=delta[j];delta=z
        out=b.apply(out,x+delta,True)
    return out
