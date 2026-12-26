import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pic2gtk.core import timing
from pic2gtk.server.guided import choose_dynamic
from pic2gtk.optimization.optimize import fit_limit
from pic2gtk.validation.worker_matrix import summarize


class P7(unittest.TestCase):
    def test_p6_export(self):
        rows=[dict(family='overlay',strategy=s,workers=n,seconds=t,l1=l,seed=127,
                   physical=2048,budget=2048,chains=24,frontier_complete=True,
                   frontier_seconds=[5],frontier_l1=[cut])
              for s,n,t,l,cut in [('independent',24,3.2,108000,108000),
                ('dynamic',6,8.4,78000,79000),('dynamic',12,5.1,85000,85000),
                ('dynamic',24,4.6,94000,94000)]]
        srv=SimpleNamespace(worker_limit=24,performance=dict(rows=rows,topology=dict(physical=12)))
        picked,trials=choose_dynamic(srv,rows[0],rows[1])
        self.assertEqual(picked['dynamic_workers'],12)
        self.assertFalse(picked['rejected'])
        self.assertGreater(picked['time_ratio'],1.5)
        self.assertLess(picked['capacity_ratio'],1)
        self.assertEqual(trials[0]['rejected'],['time'])
        rows[2]['seconds']=12.
        self.assertEqual(choose_dynamic(srv,rows[0],rows[1])[0]['dynamic_workers'],24)

    def test_limits(self):
        self.assertEqual([fit_limit(i,12) for i in range(7)],[12,12,6,0,6,0,6])
        self.assertEqual(fit_limit(2,8),4)

    def test_split(self):
        with patch.object(timing,'perf_counter_ns',side_effect=[0,10,110,130]):
            p=timing.Pipeline()
            p.enter('gtk_transport')
            p.split_child((10,20,30))
            p.exit()
            self.assertEqual(p.stages['gtk_transport'],60)
            self.assertEqual(sum(p.stages.values()),130)

    def test_older_statistics(self):
        base=dict.fromkeys(timing.P6_STAGES,0)
        data=dict(schema=timing.SCHEMA,physical=2,covered=2,ns=base,calls=base,total_ns=0)
        self.assertEqual(timing.valid(data,2)['ns']['gtk_css'],0)
        with self.assertRaises(ValueError):timing.valid(dict(data,calls={}),2)

    def test_matrix(self):
        a=dict(workers=2,seconds=4,l1=42,rate=32,chain_seconds=7,
               worker_capacity_seconds=8,physical=128,budget=128,seed=1,
               frontier_complete=True,peer_rejected=0,frontier_l1=[None,42,42,42])
        b=dict(a,seed=2,frontier_l1=[65,46,46,46])
        self.assertEqual(summarize([a,b],[2],[1,2])[0]['checkpoints'],[None,44,44,44])
        for bad in (dict(seed=1),dict(peer_rejected=1),dict(physical=2)):
            with self.assertRaises(ValueError):summarize([a,b|bad],[2],[1,2])

    def test_pixel_ownership(self):
        import numpy as np
        from pic2gtk.rendering.numeric import cairo_rgba
        pixels=np.random.default_rng(108).integers(256,size=(70,76,4),dtype=np.uint8)
        for src in (pixels,pixels[:,:70],pixels[:3,:3]):
            original=src.copy()
            result=cairo_rgba(src)
            np.testing.assert_array_equal(result,src[...,[2,1,0,3] if np.little_endian else [1,2,3,0]])
            result.fill(0)
            np.testing.assert_array_equal(src,original)
