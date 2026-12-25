import unittest
from run import CFG
from plan import *
from output import mesh

class Check(unittest.TestCase):
    def test_layers(self):
        self.assertEqual(layer('底图$0$WALL'),'WALL')
        self.assertEqual(layer('天线-半径'),'-')
        self.assertEqual(layer('通信-专用无线'),'?kx')
        self.assertEqual(device('板状天线'),'dxtx')
        self.assertEqual(device('二功分器'),'gf')
        self.assertEqual(device('专用无线耦合器'),'oh')
    def test_rotated_and_duplicate(self):
        from shapely.affinity import rotate
        pg=rotate(box(0,0,6000,240),27)
        self.assertAlmostEqual(wall_model([pg.exterior],CFG,Counter(),False).area,pg.area,delta=800)
        a=LineString([(0,0),(6000,0)])
        b=LineString([(6000,200),(0,200)])
        self.assertEqual(wall_model([a,g.reverse(a),b],CFG,Counter(),False).area,1200000)
    def test_station_perimeter(self):
        a=LineString([(0,0),(84000,0)])
        b=LineString([(0,800),(84000,800)])
        self.assertTrue(wall_model([a],CFG,Counter(),False).is_empty)
        self.assertAlmostEqual(wall_model([a,b],CFG,Counter(),False).area,84000*800)
    def test_split_parallel(self):
        a=LineString([(0,0),(6000,0)])
        b=LineString([(0,200),(2400,200)])
        c=LineString([(2400,200),(6000,200)])
        self.assertAlmostEqual(wall_model([a,b,c],CFG,Counter(),False).area,6000*200)
    def test_recover(self):
        line=lambda y:LineString([(0,y),(5000,y)])
        self.assertEqual(list(recover_walls([line(0)],[line(200)])),[line(200)])
        self.assertFalse(list(recover_walls([line(0),line(-200)],[line(200)])))
        self.assertFalse(list(recover_walls([line(0)],[line(200),line(300)])))
        self.assertFalse(list(recover_walls([line(0)],[line(271)])))
    def test_nested(self):
        a,b,c=[box(i,i,10000-i,10000-i).exterior for i in (0,1000,2500)]
        floor,_=ground([b,c,a],box(0,0,10000,10000),Polygon(),CFG,[])
        self.assertEqual(floor.area,61000000)
        v,f=mesh(floor,60)
        edges=Counter(tuple(sorted([a,b])) for t in f for a,b in zip(t,t[1:]+t[:1]))
        self.assertEqual(set(edges.values()),{2})
        self.assertFalse(floor.contains(Point(1800,1800)))
        self.assertTrue(floor.contains(Point(5000,5000)))
    def test_snap(self):
        ls=[LineString([(0,0),(0,4000)]),LineString([(4000,4000),(4000,0)]),LineString([(0,4000),(4000,4000)]),LineString([(4000,0),(30,0)])]
        self.assertEqual(len(contours(ls,80)[0]),1)
        self.assertFalse(contours(ls,10)[0])
    def test_close_columns(self):
        lines=[box(x,0,x+600,600).exterior for x in (0,650)]
        self.assertEqual(len(contours(lines,5)[0]),2)

    def test_concave_and_old_dm(self):
        outline=merged([box(0,0,42000,6000),box(0,0,6000,46000),box(36000,0,42000,32000)])
        w=outline.boundary.buffer(100,join_style=2)
        for old in ([],[outline.convex_hull.exterior]):
            review=[]
            a,mode=ground(old,w,Polygon(),CFG,[],review)
            self.assertFalse(a.contains(Point(22000,19000)))
            self.assertTrue(a.contains(Point(3000,26500)))
            self.assertTrue(a.contains(Point(38000,26500)))
            self.assertEqual(bool(review),bool(old))
    def test_islands_and_no_floor(self):
        a=box(0,0,9000,9000);b=box(32000,0,40000,9000)
        w=merged([p.boundary.buffer(100,join_style=2) for p in [a,b]])
        self.assertEqual(len(parts(ground([],w,Polygon(),CFG,[])[0])),2)
        self.assertTrue(ground([],box(0,0,10000,200),Polygon(),CFG,[])[0].is_empty)
    def test_tread_runs(self):
        from outline import footprints
        from shapely.affinity import rotate
        ls=[rotate(LineString([(x,y),(x+1650,y)]),26,origin=(0,0)) for x in (0,2000) for y in range(0,2700,300)]
        rects,n=footprints(ls,'STAIR')
        self.assertEqual(n,2)
        self.assertTrue(all(abs(p.area-1650*2700)<.01 for p in rects))
        self.assertFalse(footprints(ls[:3],'STAIR')[0])
    def test_lift(self):
        from review import transport
        ls=defaultdict(list)
        a,b,c,d=list(box(0,0,2000,1750).exterior.coords)[:4]
        ls['STAIR']=[LineString(pair) for pair in [(a,b),(b,c),(c,d),(d,a),(a,c),(b,d)]]
        sh=transport(ls,[Point(500,850)],box(-100,-100,6000,6000),CFG,Counter(),[])
        self.assertAlmostEqual(sh['ELEVATOR'].area,3500000)
        self.assertTrue(sh['STAIR'].is_empty)
    def test_review_exclusion(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            src=d/'raw.tsv'
            src.write_text('UNIT\tMillimeters\nC\t0\tWALL\t1\t0 0 18000 0 18000 12000 0 12000 0 0\n'
                           'C\t0\tdm\t1\t0 0 18000 0 18000 12000 0 12000 0 0\n'
                           'B\t0\t通信设备\t1\t小天线\t2000\t2000\t0\nC\t1\t通信设备\t0\t1900 2000 2100 2000\n'
                           'C\t0\t通信桥架径路\t0\t2000 2000 4000 4000\nC\t0\t耦合器符号\t0\t1500 1500 1800 1800\n'
                           'C\t0\tRV_COM\t0\t1000 1200 1500 2000\nT\t0\t通信\t2000\t2000\t220\t0\tGF-05\nEND\t9','utf8')
            clean(src,d,CFG)
            data=(d/'work/clean.dat').read_text('ascii')
            for tag in ('RV_COM','RV_TRAY','RV_DEV','RV_COM T'):self.assertIn(tag,data)
            self.assertFalse((d/'清图.wbq').exists())
            self.assertIn('tx 0 ',data)

    def test_only_approved_geometry(self):
        import tempfile
        from approved import build_reviewed,read_approved
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);src=d/'raw.tsv'
            src.write_text('UNIT\tMillimeters\nC\t0\tWALL_PROFILE\t1\t0 0 18000 0 18000 200 0 200\n'
                           'C\t0\tdm\t1\t0 0 18000 0 18000 12000 0 12000\n'
                           'C\t0\tSTAIR\t1\t1000 1000 13000 1000 13000 2800 1000 2800\n'
                           'B\t0\tRV_DEV\t1\t耦合器\t2000\t2000\t0\nC\t1\toh\t0\t1900 2000 2100 2000\n'
                           'C\t0\tRV_TRAY\t0\t500 500 900 900\nP\t0\tTX\t500\t750\n'
                           'C\t0\tkx-01\t0\t500 750 2000 2000\nB\t0\tgf\t2\t旧天线\t2000\t2000\t90\n'
                           'C\t2\tTX\t0\t100 100 300 300\nEND\t10','utf8')
            build_reviewed(src,d,CFG)
            wbq=(d/'清图.wbq').read_text('utf-8-sig')
            self.assertNotIn('RV_',wbq)
            self.assertEqual(wbq.count('\nK '),1)
            self.assertEqual(wbq.count('\nD '),2)
            self.assertIn('\nD tx 500.000 750.000',wbq)
            self.assertIn('\nD gf 2000.000 2000.000 90.',wbq)
            self.assertNotIn('\nD oh ',wbq)
            self.assertIn('M JZ-LT-RAIL ',wbq)
            self.assertIn('194.40 ㎡',(d/'清图报告.txt').read_text('utf-8-sig'))
            src.write_text(src.read_text('utf8').replace('WALL_PROFILE','WALL'),'utf8')
            with self.assertRaises(ValueError):read_approved(src)

    def test_stairs_with_landings(self):
        from flights import recognize
        from steps import section
        ls=[LineString([(x,0),(x,1500)]) for start in [0,6000] for x in range(start+150,start+4800,300)]
        fs=recognize('STAIR',ls,(0,0),[])
        self.assertEqual(len(fs),1)
        f=fs[0]
        self.assertEqual(len(f.spans),2)
        self.assertAlmostEqual(f.length,10800)
        top,rail,under,count,flip=section(f,CFG)
        self.assertEqual(count,32)
        self.assertAlmostEqual(top[-1][1]-top[0][1],6000)
        self.assertIn((4800,3060),top)
        self.assertIn((6000,3060),top)
        top,_,_,_,flip=section(f,dict(CFG,梯段调整={'LT01':{'高差':-3600,'反向':True}}))
        self.assertTrue(flip)
        self.assertAlmostEqual(top[-1][1]-top[0][1],-3600)

    def test_switchback_and_escalator(self):
        from flights import Flight,connect_landings,rectangle
        from steps import components,turn_pads
        a=Flight('STAIR',(0,0),(1,0),4800,1500,[(0,4800,16)],'测试','LT01')
        b=Flight('STAIR',(0,1700),(1,0),4800,1500,[(0,4800,16)],'测试','LT02')
        connect_landings([a,b],[(Point(0,0),'下')])
        self.assertEqual((a.z1,b.z0,a.direction,b.direction),(.5,.5,-1,-1))
        pads=turn_pads([a,b],Polygon())
        self.assertEqual(len(pads),1)
        c=rectangle('ESCALATOR',list(box(0,4000,16000,6000).exterior.coords)[:-1])
        groups=components([a,b,c],pads,CFG,0,0)
        self.assertEqual(set(groups),{'JZ-LT','JZ-LT-RAIL','JZ-FT','JZ-FT-SIDE','JZ-FT-RAIL'})
        for points,faces in groups.values():
            edges=Counter(tuple(sorted((u,v))) for t in faces for u,v in zip(t,t[1:]+t[:1]))
            self.assertEqual(set(edges.values()),{2})
        self.assertGreater(len(set(z for x,y,z in groups['JZ-FT'][0])),30)

    def test_reject_broken_outline(self):
        from approved import region
        with self.assertRaises(ValueError):region([LineString([(0,0),(1000,0)])],'dm')
        a,b,c=[box(i,i,10000-i,10000-i).exterior for i in (0,1000,2500)]
        self.assertAlmostEqual(region([a,b,c],'dm').area,61000000)

if __name__=='__main__':unittest.main()
