import copy
import unittest
from unittest.mock import Mock
from pic2gtk.rendering.isolation import IsolatedDraws,LIMIT
from pic2gtk.optimization.dynamic_budget import rotate
from pic2gtk.server.guided import matrix_choice


class P8(unittest.TestCase):
    def test_hot_survives_scan_and_quarantine(self):
        pool=IsolatedDraws(None,'gtk','cairo')
        created=[]
        def start():
            c=Mock()
            created.append(c)
            return c
        pool._new=start
        for css in ['A','B','A']+[str(i) for i in range(13)]:
            pool.draw(css,5,5)
            self.assertLessEqual(len(pool.children),LIMIT)
        pool.draw('A',5,5)
        self.assertEqual(created[0].render.call_count,3)
        pool.draw('A',6,5)
        pool.draw('A',5,5,cold=True)
        self.assertEqual(created[0].render.call_count,3)
        pool.quarantine()
        count=len(created)
        for _ in range(2):pool.draw('A',5,5)
        self.assertEqual(len(created),count+2)
        for c in created:c.close.assert_called_once()

    def test_mid_budget(self):
        from pic2gtk.optimization.dynamic_budget import initial,fair_share
        caps,state=initial(32768,24,2)
        rows=[dict(idx=i,status='queued') for i in range(24)]
        self.assertEqual(fair_share(state,rows,0,2,0),768)
        self.assertEqual(fair_share(state,rows,0,2,99999),state['reserve']-23*768)

    def test_rotation(self):
        state=dict(quantum=512,reserve=120)
        self.assertTrue(rotate(state,854,342,2))
        self.assertFalse(rotate(state,852,342,2))
        self.assertFalse(rotate(state,854,None,2))
        self.assertFalse(rotate(dict(state,reserve=0),854,342,2))

    def setUp(self):
        self.plan=dict(budget=32768,chains=24,workers=24,seed=127)
        counts=[8,12,24]
        self.report=dict(schema='rc6p11-matrix-v1',status='PASS',input='diagnostic',
             strategy='dynamic',runtime={},topology={},target_sha256='a',objective_sha256='b',
             chains=24,budget=32768,workers=counts,seeds=[73,127],rows=[
             dict(workers=n,seed=s,physical=32768,budget=32768,chains=24,strategy='dynamic',
                  peer_rejected=0,frontier_complete=True,seconds=t,l1=q)
             for n,t,q in zip(counts,[53,40.83,37.26],[8053,8115,8135]) for s in [73,127]])

    def pick(self,r):
        return matrix_choice(r,self.plan,{}, {},'a','b',24)

    def test_paired(self):
        self.assertEqual(self.pick(self.report)['workers'],12)
        self.report['rows'].reverse()
        self.assertEqual(self.pick(self.report)['workers'],12)

    def test_incomplete(self):
        for k,v in [('runtime',{'a':0}),('topology',{'b':2}),('objective_sha256','x'),
                    ('status','INCOMPLETE'),('chains',12),('budget',32770)]:
            self.assertIsNone(self.pick(dict(self.report,**{k:v})))
        for k,v in [('physical',8),('seconds',float('nan')),('peer_rejected',1),('seed',127)]:
            r=copy.deepcopy(self.report)
            r['rows'][0][k]=v
            self.assertIsNone(self.pick(r))
        self.report['rows'].pop()
        self.assertIsNone(self.pick(self.report))
