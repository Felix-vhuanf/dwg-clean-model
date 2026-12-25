"""Fixtures are synthetic geometry, not exported customer data."""
import unittest,math,random,tempfile
from pathlib import Path
from collections import Counter
from run import CFG
from radio import detect,mid
from plan import clean
from approved import read_approved

class Sheet:
    def __init__(self):
        self.rows=[['UNIT','Millimeters']]
    def line(self,points,layer='无线',color=7,closed=False):
        self.rows.append(['C','0',layer,str(int(closed)),' '.join(str(v) for p in points for v in p),'',str(color)])
    def text(self,x,y,s):
        self.rows.append(['T','0','0-TX',str(x),str(y),'300','0',s])
    def rect(self,w,h,ports,origin=(0,0),ang=0,scale=1,mix=False):
        def xy(pt):
            x,y=pt
            return (origin[0]+scale*(math.cos(ang)*x-math.sin(ang)*y),
                    origin[1]+scale*(math.sin(ang)*x+math.cos(ang)*y))
        pts=[(-w,-h),(w,-h),(w,h),(-w,h)]
        for j,segment in enumerate([*zip(pts,pts[1:]+pts[:1]),*ports]):
            self.line(list(map(xy,segment)),'0' if mix and j==1 else '无线')
    def gf(self,**kw):
        self.rect(320,104,[[(-200,104),(-200,344)],[(200,344),(200,104)],[(0,-104),(0,-344)]],**kw)
    def oh(self,**kw):
        self.rect(400,176,[[(-560,0),(560,0)],[(0,64),(0,336)],[(0,64),(-272,64)]],**kw)
    def antenna(self,x,y,text='ANT01',branches=True):
        pts=[(x+264*math.cos(n*math.pi/6),y+264*math.sin(n*math.pi/6)) for n in range(12)]
        for p,q in zip(pts,pts[1:]+pts[:1]):self.line([p,q])
        self.line([pts[3],pts[9]])
        if branches:
            for i in (1,5):self.line([(x,y-56),pts[i]])
        self.text(x+340,y+360,text)
    def detect(self,**cfg):return detect(self.rows,dict(CFG,**cfg))

class RadioTests(unittest.TestCase):
    def test_symbols(self):
        s=Sheet()
        s.gf(origin=(1200,2300),ang=.56,scale=1.2,mix=True)
        s.oh(origin=(5200,2300),ang=-1.2,scale=.7)
        s.antenna(9200,2300)
        s.line([(1200,1000),(1200,3800)],'0-TX',4)
        s.line([(600,2100),(1800,2140)],'桥架',7)
        random.Random(12).shuffle(s.rows)
        res=s.detect()
        self.assertEqual(Counter(a.kind for a in res.symbols),{'tx':1,'oh':1,'gf':1})
        gf=next(a for a in res.symbols if a.kind=='gf')
        self.assertLess(math.dist(mid(gf.loop),(1200,2300)),.1)
        self.assertAlmostEqual(gf.loop.area,640*208*1.44,delta=100)
        self.assertEqual((len(gf.border),len(gf.detail),len(gf.marker())),(4,3,4))
        self.assertFalse(res.cables)
        self.assertEqual(Counter(role for a in res.symbols for _,_,role in a.ports),{'分配口':3,'贯通口':2,'支路口':1})

    def test_ambiguous(self):
        s=Sheet()
        s.antenna(0,0,branches=False)
        s.rect(320,104,[],origin=(2400,0))
        s.rect(400,176,[[(-560,0),(560,0)]],origin=(5000,0))
        self.assertFalse(s.detect().symbols)
        self.assertIn('RV_LINK',s.detect().labels.values())
        s=Sheet();s.gf()
        self.assertFalse(s.detect(通信符号识别=False).symbols)
        self.assertFalse(s.detect(图层映射={'无线':'-'}).symbols)

    def test_directional(self):
        s=Sheet()
        s.rect(300,130,[])
        s.text(420,250,'定向天线01')
        self.assertEqual([d.kind for d in s.detect().symbols],['dxtx'])
        s.rows[-1][-1]='ANT01'
        self.assertFalse(s.detect().symbols)

    def test_ends_only(self):
        s=Sheet();s.oh()
        s.antenna(0,2800)
        s.line([(0,2536),(0,400)],'0-TX',13)
        s.line([(0,-1800),(0,1800)],'0-TX',4)
        s.line([(2536,0),(560,0)],'无线桥架',13)
        res=s.detect()
        self.assertEqual(len(res.cables),1)
        self.assertIn((0.,336.),res.cables[0].coords)
        self.assertEqual(res.linked_pins,{(0.,336.):'支路口'})
        self.assertEqual(len(res.adjusted),1)
        self.assertFalse(s.detect(端口修正上限=0).cables)
        s.rows[-3][4]='0 2536 120 176'
        self.assertFalse(s.detect().cables)

    def test_split_and_tap(self):
        s=Sheet();s.oh()
        s.gf(origin=(0,2600))
        s.line([(0,176),(0,1210)],'0-TX',12)
        s.line([(0,1210),(0,2256)],'0-TX',12)
        res=s.detect()
        self.assertEqual(len(res.cables),1)
        self.assertEqual(list(res.cables[0].coords),[(0.,336.),(0.,1210.),(0.,2256.)])
        self.assertEqual(res.linked_pins,{(0.,336.):'支路口',(0.,2256.):'分配口'})
        s.line([(0,1210),(1500,1210)],'0-TX',12)
        self.assertFalse(s.detect().cables)

    def test_free_antenna_endpoint(self):
        for end in [(0,0),(70,85),(-130,20),(264,0),(-264,0),(0,264)]:
            s=Sheet();s.antenna(0,0);s.oh(origin=(3200,0),ang=math.pi/2)
            s.line([end,(2864,0)],'0-TX',13)
            res=s.detect()
            self.assertEqual(len(res.cables),1)
            self.assertEqual(res.cables[0].coords[0],end)
            self.assertFalse(res.missing)
        s=Sheet();s.antenna(0,0);s.oh(origin=(3200,0),ang=math.pi/2)
        s.line([(-1500,0),(2864,0)],'0-TX',13)
        self.assertFalse(s.detect().cables)

    def test_pass_through_and_wrong_layer(self):
        s=Sheet();s.antenna(0,0);s.oh(origin=(3200,0),ang=math.pi/2)
        s.line([(-1500,0),(0,0)],'0-TX',13)
        s.line([(0,0),(2864,0)],'0-TX',13)
        self.assertFalse(s.detect().cables)
        s=Sheet();s.antenna(0,0);s.oh(origin=(3200,0),ang=math.pi/2)
        s.line([(70,0),(2864,0)],'KX',13)
        self.assertFalse(s.detect().cables)

    def test_delete_and_add(self):
        s=Sheet()
        s.line([(0,0),(18000,0),(18000,12000),(0,12000),(0,0)],'WALL',7,True)
        s.line([(0,0),(18000,0),(18000,12000),(0,12000),(0,0)],'dm',7,True)
        s.gf(origin=(3000,1200))
        s.oh(origin=(6000,2500),ang=-math.pi/2)
        s.antenna(9000,2500)
        s.line([(8736,2500),(6336,2500)],'0-TX',13)
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder);raw=out/'raw.tsv'
            raw.write_text('\n'.join('\t'.join(r) for r in s.rows)+'\nEND\t30','utf8')
            clean(raw,out,CFG)
            self.assertFalse((out/'清图.wbq').exists())
            rows=[['UNIT','Millimeters']]
            data=(out/'work/clean.dat').read_text().splitlines()
            self.assertEqual(sum(r.startswith('oh 1 ') for r in data),1)
            for line in data:
                if line.startswith(('@OFF','oh ','KX ')):continue
                layer,cl,pts=line.split(' ',2)
                if cl!='T':rows.append(['C','0',layer,cl,*pts.split('|')])
            rows.append(['C','0','KX','0','810 1100 1000 1100'])
            rows.append(['P','0','TX','810','1100'])
            raw.write_text('\n'.join('\t'.join(r) for r in rows)+'\nEND\t30','utf8')
            shapes,fs,pads,wires,dev,_,_=read_approved(raw)
            self.assertEqual(Counter(d[0] for d in dev),{'tx':2,'gf':1})
            self.assertEqual(len(wires),1)
            self.assertEqual(wires[0].length,190)

if __name__=='__main__':unittest.main()
