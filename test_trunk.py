import tempfile
import unittest
from pathlib import Path
from shapely import LineString, Polygon
from approved import read_approved
from radio import Symbol, Recognition
from run import CFG
from test_radio import Sheet
from trunk import suggest

def device(x,y,pin,direction,kind='oh'):
    shape=Polygon([(x-80,y-60),(x+80,y-60),(x+80,y+60),(x-80,y+60)])
    role='贯通口' if kind=='oh' else '分配口'
    return Symbol(kind,shape,(1,0),set(),set(),ports=[(pin,direction,role)])

class TrunkTests(unittest.TestCase):
    def test_l_route(self):
        s=Sheet()
        s.line([(0,0),(8000,0),(8000,6200)],'通信桥架中心线')
        radio=Recognition(symbols=[device(100,-300,(100,-175),(0,1)),
                                   device(8350,5500,(8220,5500),(-1,0),'gf')])
        lines=suggest(s.rows,radio,[],CFG)
        self.assertEqual(len(lines),1)
        self.assertEqual(list(lines[0].coords),
                         [(100,-175),(100,0),(8000,0),(8000,5500),(8220,5500)])
        occupied=LineString([(100,-175),(100,-2500)])
        self.assertFalse(suggest(s.rows,radio,[occupied],CFG))

    def test_double_line_and_dangling_feed(self):
        s=Sheet()
        for y in (-100,100):
            s.line([(0,y),(12000,y)],'0-TX',143)
        radio=Recognition(symbols=[device(11000,400,(11000,230),(0,-1))],gaps=[(500,-200)])
        self.assertEqual(list(suggest(s.rows,radio,[],CFG)[0].coords),
                         [(11000,230),(11000,0),(500,0),(500,-200)])
        self.assertFalse(suggest(s.rows,radio,[],dict(CFG,桥架双线图层与颜色=[])))

    def test_ambiguity_and_crossings(self):
        radio=Recognition(symbols=[device(100,-225,(100,-100),(0,1)),
                                   device(5000,-225,(5000,-100),(0,1),'gf')])
        # Check that two equally close device ports leave a route unresolved.
        radio.symbols[0].ports=[((100,0),(1,0),'贯通口')]
        radio.symbols[1].ports=[((5000,0),(-1,0),'分配口')]
        s=Sheet()
        s.line([(0,0),(6000,0)],'桥架中心线')
        radio.symbols.append(device(5000,225,(5000,100),(0,-1),'gf'))
        self.assertFalse(suggest(s.rows,radio,[],CFG))
        s=Sheet()
        s.line([(0,0),(6000,0)],'桥架中心线')
        s.line([(3000,-2000),(3000,2000)],'桥架中心线')
        radio.symbols=[device(100,-225,(100,-100),(0,1)),
                       device(3225,1700,(3100,1700),(-1,0))]
        self.assertFalse(suggest(s.rows,radio,[],CFG))

    def test_review_layer_promotion(self):
        content = ("UNIT\tMillimeters\nC\t0\tWALL_PROFILE\t1\t0 0 8000 0 8000 200 0 200"
                   "\nC\t0\tdm\t1\t0 0 8000 0 8000 5000 0 5000"
                   "\nC\t0\tRV_KX_SUGGEST\t0\t500 1200 4500 1200\nEND\t3")
        with tempfile.TemporaryDirectory() as d:
            raw=Path(d)/'test.tsv'
            raw.write_text(content,'utf8')
            self.assertFalse(read_approved(raw)[3])
            raw.write_text(content.replace('RV_KX_SUGGEST','KX'),'utf8')
            self.assertEqual(read_approved(raw)[3][0].length,4000)
