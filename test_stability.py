"""Offline regressions for the handoff between CAD, review and Max."""
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from run import CFG
from cad_data import settings,read_rows,metadata
from geometry import contours
from plan import clean
from approved import read_approved,build_reviewed,region
from quality import compare_dwg,verify_max,assess
from network_check import audit
from trunk import tray_segments
from test_radio import Sheet
from supply import as_devices
from shapely import LineString, box, Polygon

class Stability(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out=Path(folder.name)
        self.raw=self.out/'raw.tsv'
        self.base=['C\t0\tWALL_PROFILE\t1\t0 0 16000 0 16000 200 0 200',
                   'C\t0\tdm\t1\t0 0 16000 0 16000 12000 0 12000']

    def save(self,*body):
        self.raw.write_text('\n'.join(['UNIT\tMillimeters',*body,'END\t'+str(len(body))]),'utf8')
        return self.raw

    def test_invalid_record(self):
        for record in ['C\t0\tdm\t0\t0 0 20','C\t0\tdm\t1\t0 0 nan 12',
                       'T\t0\t灯','B\t0\tTX\t1\t天线\t10\tinf\t0','END\t4']:
            with self.subTest(record=record),self.assertRaisesRegex(ValueError,'第 2 行'):
                read_rows(self.save(record))

    def test_incomplete(self):
        self.raw.write_text('UNIT\tMillimeters\n'+'\n'.join(self.base),'utf8')
        with self.assertRaises(ValueError):read_approved(self.raw)

    def test_settings(self):
        for k,v in [('板厚',-10),('范围毫米',[1,1,1,5]),('保留馈线','false'),
                    ('梯段调整',{'LT01':{'反向':'否'}}),('图层映射',{'Tx':'tx','tx':'gf'})]:
            with self.subTest(key=k),self.assertRaises(ValueError):settings(dict(CFG,**{k:v}))

    def test_native_stair_without_xdata(self):
        a=read_approved(self.save(*self.base,'C\t0\tSTAIR\t1\t2000 1500 10000 1500 10000 3500 2000 3500 2000 1500\t\t3'))
        self.assertEqual(a.flights[0].length,8000)

    def test_invalid_metadata(self):
        for s in ['!bad',base64.b64encode(json.dumps({'id':'LT03','spans':[]}).encode()).decode()]:
            with self.assertRaisesRegex(ValueError,'STAIR 扩展数据'):
                metadata(['C','0','STAIR','1','0 0 200 100',s])

    def test_disabled_parent(self):
        raw=self.save(self.base[0].replace('WALL_PROFILE','WALL'),self.base[1],
                      'B\t0\t设备\t1\t样例\t100\t0\t0','B\t1\ttx\t2\t天线\t100\t0\t0',
                      'C\t2\tKX\t0\t0 0 200 300')
        clean(raw,self.out,dict(CFG,块名映射={'样例':'-'}))
        lines=(self.out/'work/clean.dat').read_text().splitlines()
        self.assertFalse(any(l.startswith(('tx ','KX ')) for l in lines))

    def test_actual_endpoint_not_crossing(self):
        raw=self.save(*self.base,'C\t0\ttx\t1\t5800 5300 6200 5300 6200 5700 5800 5700',
            'P\t0\ttx\t3000\t5500','C\t0\tKX\t0\t1000 5500 5800 5500',
            'C\t0\tRV_KX_ROUTE\t0\t3000 1000 3000 5500')
        build_reviewed(raw,self.out,CFG)
        data=(self.out/'清图.wbq').read_text('utf-8-sig')
        self.assertEqual(data.count(' DROP '),1)
        self.assertIn(' DROP 5800.000 5500.000',data)
        self.assertIn('D tx 3000.000 5500.000 0.000000 NONE',data)

    def test_ambiguous_end(self):
        drops={}
        q=read_approved(self.save(*self.base,'P\t0\ttx\t1000\t1000',
                'C\t0\tKX\t0\t0 0 1000 1000','C\t0\tKX\t0\t1000 1000 3000 8000'),connections=drops)
        self.assertFalse(drops)
        self.assertTrue(any('多端' in line for line in q.warnings))

    def test_splitter_input_rejects_reverse(self):
        sheet=Sheet()
        sheet.gf()
        wires=[LineString([(0,-344),(0,-6000)]),LineString([(200,344),(200,3000)])]
        self.assertEqual(audit(as_devices(sheet.detect()),wires,[(200,3000)])[0],set())

    def test_tray_detail(self):
        s=Sheet()
        for i in range(20):s.line([(10*i,0),(10*i,20)],'桥架')
        s.line([(0,0),(5000,0)],'桥架中心线')
        self.assertEqual([l.length for l in tray_segments(s.rows,CFG,None)],[5000])

    def test_duplicate_or_moved(self):
        dat=self.out/'clean.dat'
        dat.write_text('KX 0 0 0 200 0\n','ascii')
        line='C\t0\tKX\t0\t0 0 200 0\t\t1'
        self.assertEqual(compare_dwg(dat,self.save(line)),1)
        for records in [(line,line),(line.replace('200','202'),),()]:
            with self.assertRaises(ValueError):compare_dwg(dat,self.save(*records))

    def test_reverse_direction_detected(self):
        dat=self.out/'clean.dat'
        dat.write_text('oh 1 0 0 100 0 100 50 0 50|X\n','ascii')
        with self.assertRaises(ValueError):
            compare_dwg(dat,self.save('C\t0\toh\t1\t0 0 0 50 100 50 100 0\tX\t7'))

    def test_max_proof(self):
        (self.out/'建模校验.txt').write_text('222 60 2')
        proof=self.out/'模型回读.txt'
        proof.write_text('FLOOR 222 60 2\nPASS 16\n')
        verify_max(self.out)
        for row in ['200 60 2','222 0 2','222 60 1','nan 60 2']:
            proof.write_text('FLOOR '+row+'\nPASS 16\n')
            with self.assertRaises(RuntimeError):verify_max(self.out)

    def test_old_hole_is_preserved(self):
        q=read_approved(self.save(*self.base,'C\t0\tdm\t1\t1000 1500 2000 1500 2000 2500 1000 2500'))
        self.assertTrue(any('独立洞口' in s for s in assess(q.shapes,[],[])))
        self.assertEqual(q.shapes['dm'].area,191000000)

    def test_overlapping_dm(self):
        with self.assertRaises(ValueError):
            region([box(0,0,8000,4000).exterior,box(7500,500,10000,3000).exterior],'dm')

    def test_manual_review_only(self):
        src=self.save(self.base[0])
        self.assertTrue(read_approved(src,allow_missing_floor=True).shapes['dm'].is_empty)
        with self.assertRaises(ValueError):read_approved(src)

    def test_tied_snap(self):
        lines=[LineString([(0,0),(3000,0),(3000,3000),(0,3000),(0,50)]),
               LineString([(-50,0),(-3000,0)])]
        polys,bad=contours(lines,80)
        self.assertFalse(polys)
        self.assertGreater(bad,0)
