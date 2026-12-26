from collections import Counter
from types import SimpleNamespace
import unittest
import numpy as np
from pic2gtk.optimization.optimize import active_rows,constant_soft_l1,fit_block
from pic2gtk.optimization.parameters import blocks
from pic2gtk.optimization.diversity import select
from pic2gtk.optimization.escape import alternate
from pic2gtk.core.models import import_css,emit
from pic2gtk.rendering.forward import render
from tests.unit.test_workload import replay


class Restructuring(unittest.TestCase):
    def test_constant_cost(self):
        for v in (np.zeros(1), np.linspace(-1,1,128),np.array([.01,.05])):
            def cost(x):return np.sum(np.sqrt(1+(x*255)**2)-1)
            self.assertAlmostEqual(cost(v),cost(constant_soft_l1(v)),places=8)

    def test_layout(self):
        m=np.array([[True,False],[False,True]])
        obj=SimpleNamespace(valid=np.array([[True,True],[False,True]]),anchor=m)
        self.assertEqual(active_rows(m,obj).tolist(),[True]*3+[False]*3+[True]*5)
        self.assertEqual(active_rows(m,None).sum(),8)

    def test_sparse_border(self):
        m=import_css('ABC { background-color: #445566; border: 1px solid #337799; }',(70,76,4))
        b=next(b for b in blocks(m) if b.name=='border-color')
        a=np.rint(255*render(m,76,70)).astype('u1')
        t=a.copy()
        t[...,0]+=3
        profile=Counter()
        fast=fit_block(m,b,t,a,.1,profile=profile)
        full=fit_block(m,b,t,a,.1,reduce_rows=False)
        self.assertGreater(profile['rows_saved'],15000)
        self.assertEqual(emit(fast[0]),emit(full[0]))
        self.assertAlmostEqual(fast[1],full[1])

    def test_majority(self):
        rows=[dict(source_idx=i,member=dict(l1=90,css_sha256='a')) for i in range(4)]
        self.assertIsNone(select(rows,population=8))
        self.assertIsNotNone(select(rows,population=9))
        rows[1]['breakthrough']=True
        self.assertIs(select(rows,population=8),rows[1])

    def test_alternate(self):
        def member(w):
            return SimpleNamespace(model=dict(border=dict(width=w),layers=[],shadows=[],radius=[0,0]))
        a,b,c=member(0),member(0),member(1)
        self.assertIs(alternate([a,b,c],a,0,0),c)
        self.assertIs(alternate([],a,0,0),a)

    def test_physical_efficiency(self):
        self.assertEqual(replay(seconds=3.88)[0]['dynamic_workers'],12)
        self.assertEqual(replay(seconds=3.7)[0]['dynamic_workers'],24)
