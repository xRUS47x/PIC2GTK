"""Small actual GTK probe with explicit source-only or canonical mode."""
import argparse
import numpy as np
from pic2gtk.validation.synthetic_corpus import model,linear,radial
from pic2gtk.rendering.forward import render
from pic2gtk.rendering.native import Native
from pic2gtk.optimization.optimize import l1
from pic2gtk.core.integrity import require

p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--source-only',action='store_true');g.add_argument('--cli');a=p.parse_args()
with Native(a.cli) as n:
    print(n.info)
    cases=[('flat',model([67,112,190,173])),('straight-alpha',model([0,0,0,0],[linear(90,[[0,[255,0,0,255]],[100,[0,0,255,0]]])])),('radial',model([0,0,0,0],[radial([75,48,37,44],[[0,[210,70,20,255]],[100,[10,20,80,30]]])]))]
    for name,m in cases:
        f=n.frame(m,19,18);s=render(m,19,18,quantized=True);e=np.abs(f.astype(int)-s.astype(int))
        require(e.mean()<1 and e.max()<=3,'primitive native discrepancy: '+name)
        require(np.array_equal(f,n.frame(m,19,18)),'native repeat')
        print('PASS',name,'mae',e.mean(),'max',e.max())
    m=model([0,0,0,0],[radial([35,18.75,49.754,53.5261],[[s,[255*(i%2)]*3+[255]] for i,s in enumerate([31,39,51,67,96])])]);f=n.frame(m,19,18);new=render(m,19,18,quantized=True);old=render(m,19,18,quantized=True,semantics='nominal');require(l1(f,new)<l1(f,old)*.1,'GTK radial stop ablation');print('PASS explicit radial stop offsets',l1(f,old)/f.size,l1(f,new)/f.size)
    m=model([255,0,0,255],radius=(0,7.5));f=n.frame(m,19,18);require(l1(f,render(m,19,18,quantized=True))/f.size<.5,'degenerate radius');print('PASS degenerate radius')
    require(n.physical==8*n.cost,'primitive physical accounting')
    print('PASS native physical accounting',n.physical,'mode',n.info['mode'])
