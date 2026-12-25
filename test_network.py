import math, unittest
from shapely import LineString, box
from test_radio import Sheet
from radio import Recognition,fit_ports
from trunk import suggest,room_feeder
from supply import as_devices
from network_check import audit
from run import CFG

class NetworkTests(unittest.TestCase):
    def test_ant17_pair(self):
        sheet=Sheet()
        sheet.oh(ang=math.pi)
        sheet.oh(origin=(1580,42))
        sheet.antenna(269,-2910,'ANT17')
        model=Recognition(symbols=sheet.detect().symbols,
                          cables=[LineString([(269,-2646),(269,-176)])])
        fit_ports(model,200,350)
        self.assertLess(math.dist(model.cables[0].coords[-1],(0,-336)),.1)
        links=suggest(sheet.rows,model,model.cables,CFG)
        self.assertEqual(len(links),1)
        self.assertEqual(sorted([links[0].coords[0],links[0].coords[-1]]),[(560,0),(1020,42)])
        source=(-2000,0)
        wires=model.cables+links+[LineString([source,(-560,0)])]
        self.assertEqual(audit(as_devices(model),wires,[source]),({0,1,2},set()))

    def test_tap_cannot_feed_main(self):
        sheet=Sheet()
        sheet.oh()
        sheet.antenna(2500,0)
        cables=[LineString([(0,2000),(0,336)]),LineString([(560,0),(2500,0)])]
        self.assertFalse(audit(as_devices(sheet.detect()),cables,[(0,2000)])[0])

    def test_splitter(self):
        sheet=Sheet()
        sheet.gf()
        sheet.antenna(-2000,2200)
        sheet.antenna(2000,2200,'ANT02')
        dev=as_devices(sheet.detect())
        cables=[LineString([(0,-2000),(0,-344)])]+[LineString([(200*k,344),(2000*k,2200)]) for k in (-1,1)]
        self.assertEqual(len(audit(dev,cables,[(0,-2000)])[0]),3)
        self.assertFalse(audit(dev,[*cables[:2],LineString([(200,344),(200,2000)])],[(200,2000)])[0])
        wires=cables+[LineString([(0,-344),(0,-2400)])]
        self.assertEqual(len(audit(dev,wires,[(0,-2000)])[1]),1)

    def test_crossing(self):
        sheet=Sheet()
        sheet.antenna(0,2000)
        wires=[LineString([(-1000,0),(1000,0)]),LineString([(0,-1000),(0,2000)])]
        self.assertFalse(audit(as_devices(sheet.detect()),wires,[(-1000,0)])[0])

    def test_room_name(self):
        sheet=Sheet()
        sheet.line([(0,5000),(0,0)],'通信桥架中心线')
        sheet.line([(-2000,0),(2000,0)],'通信桥架中心线')
        area=box(-10000,-10000,10000,10000)
        sources=[]
        sheet.text(100,5100,'弱点综合设备室')
        room_feeder(sheet.rows,Recognition(),[],CFG,area,sources)
        self.assertFalse(sources)
        sheet.text(100,5100,'弱电综合设备室')
        room_feeder(sheet.rows,Recognition(),[],CFG,area,sources)
        self.assertEqual(sources,[(0,5000)])

    def test_routed_tap(self):
        from supply import extend
        sheet=Sheet()
        sheet.oh()
        sheet.antenna(5000,4800)
        sheet.line([(0,450),(0,4700),(5300,4700)],'通信桥架中心线')
        model=sheet.detect()
        area=box(-5000,-5000,8000,8000)
        source=(-2000,0)
        base=[LineString([source,(-560,0)])]
        self.assertFalse(extend(sheet.rows,model,base,[],CFG,area))
        route=extend(sheet.rows,model,base,[source],CFG,area)
        self.assertEqual(len(route),1)
        self.assertEqual(route[0].coords[0],(0,336))
        self.assertEqual(len(audit(as_devices(model),base+route,[source])[0]),2)
        self.assertFalse(extend(sheet.rows,model,base+route,[source],CFG,area))
