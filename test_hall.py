import unittest
from run import CFG
import shapely as g
from plan import hatched_profiles
from outline import hall_floor
from approved import region

class HallTests(unittest.TestCase):
    def test_hatch(self):
        shell=g.box(0,0,20000,800).exterior
        strokes=[g.LineString([(x,0),(x+800,800)]) for x in range(0,18000,300)]
        profiles,skip=hatched_profiles([shell,*strokes])
        self.assertEqual(len(skip),len(strokes)+1)
        self.assertEqual(profiles[0].area,16000000)
        self.assertFalse(hatched_profiles(strokes)[0])
    def test_hall(self):
        w=g.box(0,0,100000,20000).difference(g.box(500,500,99500,19500)).difference(g.box(46000,-100,52000,800))
        w=g.union_all([w,g.box(21500,0,22000,20000),g.box(80000,0,80500,20000)])
        base=g.union(g.box(0,0,22000,20000),g.box(80000,0,100000,20000))
        cols=g.union_all([g.box(i,10000,i+600,10600) for i in range(25000,80000,6000)])
        self.assertTrue(hall_floor(w,g.Polygon(),base).is_empty)
        self.assertTrue(hall_floor(w,cols,base).covers(g.Point(50000,10000)))
    def test_wall_parity(self):
        a,b,c=[g.box(i,i,1000-i,1000-i) for i in (0,100,200)]
        self.assertEqual(region([x.exterior for x in (c,a,b)],'wall_profile').area,a.area-b.area+c.area)
        with self.assertRaises(ValueError):region([a.exterior,g.box(500,500,1200,1300).exterior],'wall_profile')
