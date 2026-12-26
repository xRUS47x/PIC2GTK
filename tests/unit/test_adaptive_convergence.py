import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace
import numpy as np
from pic2gtk.core import timing
from pic2gtk.core.model_builders import model,linear
from pic2gtk.optimization.optimize import axis_data,axis_move
from pic2gtk.optimization.parameters import blocks
from pic2gtk.rendering.isolation import IsolatedDraws,geometry,LIMIT
from pic2gtk.server.guided import matrix_choice


class P11(unittest.TestCase):
    def setUp(self):
        self.m=model([0,0,0,0],[linear(180,[[p,[100,100,100,255]] for p in (0,25,50,75,100)])])
        self.b=next(b for b in blocks(self.m) if b.name=='layer0-stop2')
        self.f=np.full((24,32,4),100,np.uint8)
        self.f[...,3]=255

    def test_signed(self):
        for angle in (0,90,180,270):
            self.m['layers'][0]['geometry'][0]=angle
            goal=self.f.copy()
            goal[...,0]+=1
            goal[...,1]-=1
            move,color=axis_move(axis_data(self.m,goal,self.f),self.b,.1)
            self.assertTrue(0<=move[0]<=1)
            self.assertGreater(color[0],100)
            self.assertLess(color[1],100)
            self.assertEqual(color[2],100)
            self.assertIsNone(axis_move(axis_data(self.m,self.f,self.f),self.b,.1))

    def test_mask(self):
        goal=self.f.copy()
        goal[:,:10,0]+=1
        mask=np.ones(goal.shape[:2],bool)
        mask[:,:10]=False
        obj=SimpleNamespace(observed_rgb=goal[...,:3].astype(int),valid=mask,composite=lambda x:x)
        with patch('pic2gtk.optimization.optimize.objective',return_value=obj):
            self.assertIsNone(axis_move(axis_data(self.m,goal,self.f),self.b,.1))

    def test_scope(self):
        layer=self.m['layers'][0]
        layer['geometry'][0]=45
        self.assertIsNone(axis_data(self.m,self.f,self.f))
        layer['geometry'][0]=180
        layer['stops'][0][1][3]=180
        self.assertIsNone(axis_data(self.m,self.f,self.f))

    def test_lifecycle(self):
        pool=IsolatedDraws(None,'gtk','cairo')
        pool._new=Mock(side_effect=lambda:Mock())
        self.addCleanup(pool.close)
        for key in 'ABCDEFA':
            pool.draw(key,16,16)
            pool.draw(key,16,16)
        self.assertIn((16,16,geometry('A')),pool.hot)
        self.assertEqual(len(pool.children),LIMIT)
        self.assertEqual(pool.bursts[(16,16,geometry('A'))],1)
        pool.quarantine()
        self.assertFalse(pool.bursts)
        self.assertFalse(pool.hot)

    def test_legacy(self):
        old=dict.fromkeys(timing.P10_STAGES,0)
        data=dict(schema=timing.SCHEMA,physical=1,covered=1,ns=old,calls=old,total_ns=0)
        self.assertEqual(timing.valid(data,1)['calls']['axis_wins'],0)

    def test_seed_outlier(self):
        plan=dict(budget=1024,chains=8,workers=4,seed=73)
        report=dict(schema='rc6p11-matrix-v1',status='PASS',input='diagnostic',
                    strategy='dynamic',runtime={},topology={},target_sha256='a',objective_sha256='b',
                    chains=8,budget=1024,workers=[2,4],seeds=[73,127],rows=[
                    dict(workers=n,seed=s,physical=1024,budget=1024,chains=8,strategy='dynamic',
                         peer_rejected=0,frontier_complete=True,seconds=t,l1=q)
                    for n,t,loss in [(2,8,[100,100]),(4,4,[99,103])]
                    for s,q in zip([73,127],loss)])
        pick=lambda:matrix_choice(report,plan,{}, {},'a','b',4)
        self.assertEqual(pick()['workers'],2)
        report['rows'][2]['l1']=90
        self.assertIsNone(pick())

    def test_pilot_efficiency(self):
        from pic2gtk.server.guided import choose_dynamic
        rows=[dict(family='overlay',strategy=s,workers=n,seconds=t,l1=q,seed=127,
                   physical=2048,budget=2048,chains=24,frontier_complete=True,
                   frontier_seconds=[5],frontier_l1=[q])
              for s,n,t,q in [('independent',12,3.4,10000),
                              ('dynamic',12,5.15,8100),('dynamic',24,4.5,8100)]]
        srv=SimpleNamespace(worker_limit=24,performance=dict(rows=rows,topology=dict(physical=12)))
        self.assertEqual(choose_dynamic(srv,rows[0],rows[1])[0]['dynamic_workers'],12)
        rows[1]['seconds']=6
        self.assertEqual(choose_dynamic(srv,rows[0],rows[1])[0]['dynamic_workers'],24)
