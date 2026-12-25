import unittest
from run import CFG
import shapely as g
from shapely.affinity import rotate
from outline import platform,ground
from repair import rebuild

class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.wall=g.union_all([g.box(l,y,r,y+600) for l,r,b in [(0,10000,12000),(10000,130000,9500),(130000,140000,12000)] for y in (-b,b-600)])
        self.cols=g.union_all([g.box(x,-250,x+500,250) for x in range(5000,140000,10000)])
    def test_segments(self):
        slab=platform(self.wall,self.cols)
        self.assertAlmostEqual(slab.area,2.76e9)
        self.assertFalse(slab.contains(g.Point(50000,11000)))
        self.assertTrue(slab.contains(g.Point(5000,11000)))
        self.assertAlmostEqual(ground([],self.wall,self.cols,CFG,[])[0].area,2.76e9)
        self.assertAlmostEqual(platform(*[rotate(x,32,origin=(0,0)) for x in (self.wall,self.cols)]).area,2.76e9,delta=50000)
    def test_no_single_side(self):
        self.assertTrue(platform(self.wall.intersection(g.box(0,0,140000,12000)),self.cols).is_empty)
    def test_preserve_holes(self):
        pit=g.box(2000,-500,4000,500)
        stairs=g.box(30000,1000,34000,2000)
        old=g.union(g.box(0,-2000,5000,2000).difference(pit),g.box(91000,-500,92000,500))
        a=dict(dm=old,WALL=self.wall,COLUMN=self.cols,STAIR=stairs,ESCALATOR=g.Polygon(),ELEVATOR=g.Polygon())
        slab=rebuild(a,[])
        self.assertEqual(slab.intersection(pit.union(stairs)).area,0)
