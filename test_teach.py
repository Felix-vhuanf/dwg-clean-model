"""Synthetic regression. No customer drawings or training records shipped."""
import unittest, tempfile, math, json
from pathlib import Path
from run import CFG
from test_radio import Sheet
from radio import detect,mid
from teach import training,scan
from rf_features import Scene,topology,handle
from rf_library import rules,commit,history,active,project
from rf_match import teach
from network_check import encode_ports
from cad_data import metadata
from shapely import LineString
import base64

def draw(key,ang=.37,scale=2.25,flip=-1,broken=False,layer='绘制杂层'):
    t=rules()['模板'][key]
    def xy(p):
        x,y=p;x*=flip
        return (12500+scale*(math.cos(ang)*x-math.sin(ang)*y),5320+scale*(math.sin(ang)*x+math.cos(ang)*y))
    s=Sheet()
    w,h=(v/2 for v in t['box'])
    box=[(-w,-h),(w,-h),(w,h),(-w,h)]
    for j,(a,b) in enumerate(zip(box,box[1:]+box[:1])):
        if broken and j==0:a=(a[0]+2,a[1])
        s.line([xy(a),xy(b)],layer,4)
    for path in t['lines']:s.line([xy(p) for p in path],layer,2)
    s.text(12500,5320,'OH10-901T' if not key else 'GF2-902T')
    for i,r in enumerate(s.rows):
        if r[0]=='C':r.extend(['Continuous','50',str(i)])
    return s,[xy(p) for p in t['ports']]

class Learning(unittest.TestCase):
    def test_compact_pins(self):
        for k in (0,1):
            for a in (.37,2.84,-1.16):
                s,pins=draw(k,a)
                d=s.detect()
                self.assertEqual([c.kind for c in d.symbols],['gf' if k else 'oh'])
                symbol=d.symbols[0]
                for p in pins:self.assertLess(min(math.dist(p,q) for q,u,v in symbol.ports),.35)
                codes=[v[-1] for v in encode_ports(symbol)['pins']]
                self.assertEqual(codes,['分配入','分配出','分配出'] if k else ['贯通口','贯通口','支路口'])
    def test_broken_duplicate(self):
        s,_=draw(1,broken=True)
        s.rows.append(s.rows[3][:])
        self.assertEqual(len(s.detect().symbols),1)
    def test_legend_and_conflicts(self):
        s,pins=draw(0,layer='图例')
        self.assertFalse(s.detect().symbols)
        s,pins=draw(1)
        s.rows[-1][7]='GF3-004T'
        self.assertFalse(s.detect().symbols)
        self.assertTrue(s.detect().refs)
    def test_distractors(self):
        for layer in ('消防','照明','给排水','暖通','空调','门窗','开关','插座','尺寸','图例','建筑填充','桥架'):
            s,_=draw(0,layer=layer)
            self.assertFalse(s.detect().symbols,layer)
    def test_architecture_near_label(self):
        for layer in ('JG外墙','离壁墙','PUB_WALL','结构柱','楼梯','电梯框','dm'):
            s,_=draw(0,layer=layer)
            d=s.detect()
            self.assertFalse(d.symbols,layer)
            self.assertFalse(d.refs,layer)
    def test_round_with_label(self):
        s=Sheet()
        s.line([(330*math.cos(j*math.pi/16),330*math.sin(j*math.pi/16)) for j in range(32)],'0',7,True)
        s.rows.append(['H','0','0','-330','-330','330','330'])
        s.text(-2100,-720,'ZRS-TXQ-903D')
        self.assertEqual([d.kind for d in s.detect().symbols],['tx'])
        s.rows.pop();self.assertFalse(s.detect().symbols)
    def test_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'test.sqlite'
            s,pins=draw(0);sc=Scene(s.rows,CFG,rules())
            t=teach(sc,set(sc.lines),'oh',pins)
            with self.assertRaises(ValueError):commit('one',[(None,t)],db=db)
            self.assertFalse(db.exists())
            key=commit('one',[(None,t)],confirmed=True,db=db)[0]
            self.assertEqual(list(active('two',db)),[])
            with self.assertRaises(ValueError):commit('two',[(key,t)],confirmed=True,db=db)
            commit('one',[(key,dict(t,negative=True))],confirmed=True,db=db)
            self.assertTrue(next(active('one',db))['negative'])
            commit('one',[(key,None)],confirmed=True,db=db)
            self.assertFalse(list(active('one',db)))
            commit('one',[(key,history(db)[-1][-1])],confirmed=True,db=db)
            self.assertFalse(next(active('one',db))['negative'])
            self.assertEqual(len(history(db)),4)
            self.assertNotEqual(project('a.dwg',CFG),project('b.dwg',CFG))
    def test_exclude_unselected(self):
        s,pins=draw(0);s.line([(12500,20),(12500,14200)],'其他',1);s.rows[-1].extend(['Continuous','25','other'])
        cmd='oh|+|'+' '.join(handle(r) for r in s.rows if r[0]=='C' and handle(r)!='other')+'|'+' '.join(str(x) for p in pins for x in p)+'|'
        batch=training(s.rows,CFG,[cmd])
        self.assertNotIn('other',batch[0][1]['source_handles'])
        self.assertEqual(len(batch[0][1]['ports']),3)
        with self.assertRaises(ValueError):training(s.rows,CFG,['oh|+|1 2||'])
    def test_negative_and_class_conflict(self):
        s,pins=draw(0);sc=Scene(s.rows,CFG,rules())
        neg=dict(teach(sc,set(sc.lines),'oh',[],True),id='negative',rev=1)
        d=s.detect(_templates=[neg])
        self.assertFalse(d.symbols)
        self.assertTrue(any('负例' in f for r in d.records for f in r['against']))
        t=dict(neg,negative=False,kind='rru',id='alternative')
        d=s.detect(_templates=[t])
        self.assertFalse(d.symbols)
        self.assertTrue(any('分类冲突' in f for r in d.records for f in r['against']))
    def test_project_only(self):
        s=Sheet();s.rect(450,230,[[(-450,0),(150,128)],[(150,128),(190,-80)]],origin=(0,0))
        sc=Scene(s.rows,CFG,rules())
        sample=dict(teach(sc,set(sc.lines),'rru',[]),id='example',rev=1)
        other=Sheet();other.rect(450,230,[[(-450,0),(150,128)],[(150,128),(190,-80)]],ang=1.04,scale=1.24,origin=(9800,10000))
        self.assertFalse(other.detect().symbols)
        self.assertEqual([c.kind for c in other.detect(_templates=[sample]).symbols],['rru'])
        self.assertFalse(other.detect().symbols)
    def test_kx_never_auto(self):
        s=Sheet();s.line([(0,0),(1000,0),(1000,200)])
        sc=Scene(s.rows,CFG,rules())
        t=dict(teach(sc,set(sc.lines),'kx',[]),id='cable',rev=1)
        res=s.detect(_templates=[t])
        self.assertFalse(res.symbols)
        self.assertEqual(res.proposals[0].state,'审核')
        self.assertEqual(res.proposals[0].wire.length,1200)
    def test_confirmed_priority(self):
        s,pins=draw(0)
        output,records=scan(s.rows,CFG)
        self.assertEqual(len(output),1)
        token,k,score,pts,payload,hold=output[0].split('|')
        s.rows.append(['C','0',k,'1',pts,payload,'7'])
        self.assertTrue(metadata(s.rows[-1])['confirmed'])
        detected=s.detect()
        self.assertEqual(len(detected.symbols),1)
        self.assertEqual(len(detected.symbols[0].ports),3)
        self.assertFalse(scan(s.rows,CFG)[0])
    def test_annotation_limits(self):
        from rf_validate import evaluate,calibrate
        pts=[('oh',10,0)]
        partial=evaluate(pts,pts+pts)
        self.assertEqual(partial['同类命中'],1)
        self.assertNotIn('正确率',partial)
        self.assertEqual(evaluate(pts,pts+pts,complete=True)['正确率'],.5)
        with self.assertRaises(ValueError):calibrate([])
    def test_history_batch_atomicity(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'db'
            s,pins=draw(0);sc=Scene(s.rows,CFG,rules())
            t=teach(sc,set(sc.lines),'oh',pins)
            with self.assertRaises(ValueError):
                commit('scope',[(None,t),(None,dict(t,kind='bad'))],db=db,confirmed=True)
            self.assertFalse(history(db))
    def test_repeated_marker(self):
        s,pins=draw(0)
        before=scan(s.rows,CFG)[0][0].split('|')[0]
        s.rows[1][4]=s.rows[1][4].replace(s.rows[1][4].split()[0],str(float(s.rows[1][4].split()[0])+.01))
        after=scan(s.rows,CFG)[0][0].split('|')[0]
        self.assertNotEqual(before,after)
    def test_topology(self):
        self.assertEqual(topology([LineString([(-1,0),(1,0)]),LineString([(0,-1),(0,1)])],1),[4,0,1,0])
if __name__=='__main__':unittest.main()
