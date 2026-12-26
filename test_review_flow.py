"""Synthetic checks across the 01, manual-review and 02 boundaries. No Autodesk runtime."""

import base64
from copy import deepcopy
from itertools import permutations, product
import json
import math
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shapely import LineString, box
from approved import build_reviewed, read_approved
from cad_data import metadata
from network_check import audit, decode_symbol, encode_ports
from plan import clean
from quality import verify_max, verify_review
from radio import detect
from run import CFG as SETTINGS
from steps import controls
from supply import extend, first_valid_route
from teach import scan
from test_radio import Sheet

CFG = dict(
    SETTINGS,
    图层映射={},
    块名映射={},
    范围毫米=[],
    额外审核图层=[],
    梯段调整={},
    通信符号识别=True,
    保留馈线=True,
    桥架补线建议=True,
    保留设备=['tx', 'dxtx', 'oh', 'gf', 'rru', 'jd'],
    采用已确认dm=True,
    默认梯高差=6000,
    板厚=60,
    _project=None,
    _trace=None,
    _templates=[],
)


def write_rows(path, rows):
    body = ['\t'.join(r) for r in rows]
    path.write_text('\n'.join(body + [f'END\t{len(rows) - 1}']), encoding='utf8')


def room(reviewed=False):
    sheet = Sheet()
    layer = 'WALL_PROFILE' if reviewed else 'WALL'
    for y in (-8000, 7800):
        sheet.line([(-10000, y), (10000, y), (10000, y + 200), (-10000, y + 200)], layer, closed=True)
    sheet.line([(-10000, -8000), (10000, -8000), (10000, 8000), (-10000, 8000)], 'dm', closed=True)
    return sheet


def marker(sheet, kind):
    """用真实 scan 返回的数据模拟 RFAPPLY 增加的那一条确认记录。"""
    results, _ = scan(sheet.rows, dict(CFG, _scan=True))
    [reply] = [record for record in results if record.split('|')[1] == kind]
    _, _, _, points, payload, _ = reply.split('|')
    return ['C', '0', kind, '1', points, payload, '7', 'Continuous', '25', 'AB']


def bridge_subset(dat):
    """仅模拟这些样例用到的可见 C、P 记录。无曲线离散化、块展开或真实 DWG 读写。"""
    lines = dat.read_text('ascii').splitlines()
    off = {k for line in lines if line.startswith('@OFF ') for k in line.split()[1:]}
    rows = [['UNIT', 'Millimeters']]
    for line in lines:
        if line.startswith('@OFF '):
            continue
        layer, mode, rest = line.split(' ', 2)
        if layer in off or mode == 'T':
            continue
        if mode == 'P':
            rows.append(['P', '0', layer, *rest.split()])
        elif mode in ('0', '1'):
            coords, _, payload = rest.partition('|')
            rows.append(
                ['C', '0', layer, mode, coords, payload, '7', 'Continuous', '25', format(len(rows), 'X')]
            )
        else:
            raise ValueError(f'未支持的图元记录 {mode}')
    return rows


class Contracts(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.raw = self.path / 'raw.tsv'

    def pipeline(self, sheet, **changes):
        write_rows(self.raw, sheet.rows)
        clean(self.raw, self.path, dict(CFG, **changes))
        dat = self.path / 'work' / 'clean.dat'
        rows = bridge_subset(dat)
        write_rows(self.raw, rows)
        verify_review(dat, self.raw)
        drops = {}
        result = read_approved(self.raw, connections=drops)
        return result, rows, drops

    def check_roles(self, kind, origin, endpoint):
        failed = []
        for order in permutations(range(3)):
            symbol = Sheet()
            getattr(symbol, kind)()
            details = symbol.rows[-3:]
            symbol.rows[-3:] = [details[j] for j in order]
            sheet = room()
            sheet.rows.extend(symbol.rows[1:])
            sheet.rows.append(marker(symbol, kind))
            sheet.rows.append(['P', '0', 'RF_SOURCE', *map(str, origin)])
            sheet.line([origin, endpoint], 'KX')
            dev, _, _ = self.pipeline(sheet)
            reach = next((w for w in dev.warnings if w.startswith('从信源可达')), '')
            if f'{kind} 1/1' not in reach:
                failed.append(order)
        self.assertFalse(failed, f'{kind} 从原输入端不再可达，失败排列 {len(failed)}/6，{failed}')

    def test_gf_confirmed_roles(self):
        self.check_roles('gf', (0, -2000), (0, -344))

    def test_oh_confirmed_roles(self):
        # 两个贯通口都应能接入。选择右端来检测其被误当作支路口的情况。
        self.check_roles('oh', (2000, 0), (560, 0))

    def test_port_geometry_invariant(self):
        def signature(sym):
            ring = sym.marker()
            decoded = decode_symbol(sym.kind, ring + [ring[0]], encode_ports(sym))
            roles = sorted((round(x, 1), round(y, 1), role) for (x, y), _, role in decoded.ports)
            a, b = ring[:2]
            return roles, math.atan2(b[1] - a[1], b[0] - a[0])

        for kind, theta, mirror, order in product(
            ('gf', 'oh'), (0, math.pi / 2, 0.37, -1.16, 2.84), (False, True), permutations(range(3))
        ):
            with self.subTest(kind=kind, theta=theta, mirror=mirror, order=order):
                sheet = Sheet()
                getattr(sheet, kind)(origin=(3600, 2200), ang=theta)
                details = sheet.rows[-3:]
                sheet.rows[-3:] = [details[i] for i in order]
                if mirror:
                    for row in sheet.rows[1:]:
                        row[4] = ' '.join(
                            str(-float(v)) if i % 2 == 0 else v for i, v in enumerate(row[4].split())
                        )
                [before] = detect(sheet.rows, CFG).symbols
                sheet.rows.append(marker(sheet, kind))
                [after] = detect(sheet.rows, CFG).symbols
                ports, a = signature(before)
                decoded, b = signature(after)
                self.assertEqual(ports, decoded)
                self.assertLess(abs(math.remainder(a - b, math.tau)), 0.005)

    def test_formal_kx_cannot_be_reclassified(self):
        sheet = room()
        symbol = Sheet()
        symbol.gf()
        for row in symbol.rows[1:]:
            row[2] = 'KX'
            sheet.rows.append(row)
        result, _, _ = self.pipeline(sheet)
        self.assertEqual(len(result.wires), 7)
        self.assertFalse(result.devices)

    def test_manual_device_independent_of_detection(self):
        symbol = Sheet()
        symbol.gf()
        sheet = room()
        sheet.rows.append(marker(symbol, 'gf'))
        result, _, _ = self.pipeline(sheet, 通信符号识别=False)
        self.assertEqual([d[0] for d in result.devices], ['gf'], '关闭自动识别后，人工确认的 GF 应保留')

    def test_review_parent_blocks_children_in_01(self):
        sheet = room()
        sheet.rows.extend(
            [
                ['B', '0', 'RV_KX_ROUTE', '1', '候选块', '0', '0', '0'],
                ['C', '1', 'KX', '0', '0 5000 5000 5000', '', '7'],
                ['P', '1', 'tx', '5000', '5000'],
            ]
        )
        result, _, drops = self.pipeline(sheet)
        self.assertEqual(
            (len(result.wires), len(result.devices), len(drops)),
            (0, 0, 0),
            '审核块的子图元不能自动变成正式线、设备和下弯',
        )

    def test_inferred_source_is_not_confirmed(self):
        sheet = room()
        sheet.line([(0, 5000), (0, 0)], '通信桥架中心线')
        sheet.line([(-2000, 0), (2000, 0)], '通信桥架中心线')
        sheet.text(100, 5100, '弱电综合设备室')
        sheet.antenna(5000, 5000)
        sheet.line([(0, 5000), (5000, 5000)], 'KX')
        result, rows, _ = self.pipeline(sheet)
        self.assertTrue(any(r[:3] == ['P', '0', 'RV_SOURCE'] for r in rows))
        self.assertFalse(any(r[:3] == ['P', '0', 'RF_SOURCE'] for r in rows))
        self.assertFalse(
            any(w.startswith('从信源可达') for w in result.warnings),
            f'未标信源时应区分推测和正式结论，当前报告 {result.warnings}',
        )

    def test_duplicate_wires_do_not_authorize_drop(self):
        sheet = room()
        sheet.line([(0, 5000), (5000, 5000)], 'KX')
        sheet.line([(5000, 5000), (0, 5000)], 'KX')
        sheet.rows.append(['P', '0', 'tx', '5000', '5000'])
        result, _, drops = self.pipeline(sheet)
        self.assertEqual(len(result.wires), 2)
        self.assertFalse(drops, f'两条重合馈线需人工判断，输出 {len(result.wires)} 条并出现下弯 {drops}')

    def test_stair_override_is_order_invariant(self):
        stairs = [
            [
                'C',
                '0',
                'STAIR',
                '1',
                f'1000 {y} 9000 {y} 9000 {y + 1500} 1000 {y + 1500}',
                '',
                '3',
                'Continuous',
                '25',
                handle,
            ]
            for y, handle in [(2000, 'A1'), (5000, 'B2')]
        ]
        cfg = dict(CFG, 梯段调整={'LTM01': {'高差': 3000}})

        def heights(order):
            write_rows(self.raw, room(True).rows + order)
            fs = read_approved(self.raw).flights
            return {f.area().centroid.y: controls(f, cfg)[0] for f in fs}

        self.assertEqual(heights(stairs), heights(stairs[::-1]))
        with self.assertRaisesRegex(ValueError, 'LTM01.*LTM-HA1.*X=5000.0, Y=2750.0.*LTM-HB2'):
            build_reviewed(self.raw, self.path, cfg)
        cfg = dict(CFG, 梯段调整={'LTM-HA1': {'高差': 3000}})
        for order in (stairs, stairs[::-1]):
            self.assertEqual(heights(order), {2750: 3000, 5750: 6000})

    def test_explicit_source_control(self):
        sheet = room()
        sheet.rows.append(['P', '0', 'RF_SOURCE', '0', '5000'])
        sheet.antenna(5000, 5000)
        sheet.line([(0, 5000), (5000, 5000)], 'KX')
        result, _, drops = self.pipeline(sheet)
        self.assertTrue(any('tx 1/1' in w for w in result.warnings))
        self.assertEqual(len(drops), 1)

    def test_review_parent_control_in_02(self):
        sheet = room(True)
        sheet.rows.extend(
            [
                ['B', '0', 'RV_KX_ROUTE', '1', '候选块', '0', '0', '0'],
                ['C', '1', 'KX', '0', '0 5000 5000 5000', '', '7'],
                ['P', '1', 'tx', '5000', '5000'],
            ]
        )
        write_rows(self.raw, sheet.rows)
        model = read_approved(self.raw)
        self.assertFalse(model.devices or model.wires)

    def test_duplicate_control_in_02(self):
        sheet = room(True)
        sheet.line([(0, 5000), (5000, 5000)], 'KX')
        sheet.line([(5000, 5000), (0, 5000)], 'KX')
        sheet.rows.append(['P', '0', 'tx', '5000', '5000'])
        write_rows(self.raw, sheet.rows)
        drops = {}
        result = read_approved(self.raw, connections=drops)
        self.assertEqual(len(result.wires), 2)
        self.assertFalse(drops)
        self.assertTrue(any('重复 KX' in w for w in result.warnings))

    def test_nested_reference_and_override(self):
        sheet = room()
        sheet.rows += [
            ['B', '0', 'rv_MISC', '10', '外层', '0', '0', '0'],
            ['B', '10', '普通', '11', '原图块', '0', '0', '0'],
            ['C', '11', '干线', '0', '0 5000 5000 5000', '', '7'],
            ['P', '11', 'RF_SOURCE', '0', '5000'],
            ['P', '11', 'tx', '5000', '5000'],
            ['P', '0', 'tx', '7000', '5000'],
        ]
        result, rows, _ = self.pipeline(sheet, 图层映射={'干线': 'KX'}, 块名映射={'原图块': 'gf'})
        self.assertFalse(result.wires)
        self.assertEqual([(d[0], d[1]) for d in result.devices], [('tx', 7000)])
        self.assertFalse(any(r[:3] == ['P', '0', 'RF_SOURCE'] for r in rows))
        self.assertTrue(any(r[:3] == ['C', '0', 'RV_MISC'] for r in rows))

    def test_confirmed_respects_exclusion_window_and_type_filter(self):
        symbol = Sheet()
        symbol.oh()
        sheet = room()
        sheet.rows.append(marker(symbol, 'oh'))
        for settings in ({'图层映射': {'oh': '-'}}, {'保留设备': ['tx']}):
            self.assertFalse(self.pipeline(sheet, **settings)[0].devices)
        self.assertFalse(detect(sheet.rows, CFG, box(2000, 0, 4000, 2000)).symbols)

    def test_invalid_roles(self):
        s = Sheet()
        s.gf()
        row = marker(s, 'gf')
        meta = metadata(row)
        for p in meta['pins']:
            p[2] = '分配出'
        row[5] = base64.b64encode(json.dumps(meta).encode()).decode()
        with self.assertRaisesRegex(ValueError, '扩展数据'):
            metadata(row)

    def test_coincident_confirmed_pins(self):
        s = Sheet()
        s.oh()
        row = marker(s, 'oh')
        data = metadata(row)
        first, second = [p for p in data['pins'] if p[2] == '贯通口']
        first[:2] = second[:2]
        row[5] = base64.b64encode(json.dumps(data).encode()).decode()
        with self.assertRaisesRegex(ValueError, 'oh 扩展数据损坏'):
            detect([row], CFG)

    def test_no_configuration_leak(self):
        cfg = deepcopy(CFG)
        sheet = room()
        sheet.antenna(0, 2000)
        sheet.rows.append(['P', '0', 'RF_SOURCE', '500', '1000'])
        write_rows(self.raw, sheet.rows)
        clean(self.raw, self.path, cfg)
        self.assertEqual(CFG, cfg)
        write_rows(self.raw, room().rows)
        clean(self.raw, self.path, cfg)
        rows = bridge_subset(self.path / 'work' / 'clean.dat')
        write_rows(self.raw, rows)
        other = read_approved(self.raw)
        self.assertEqual(CFG, cfg)
        self.assertFalse(other.devices)
        self.assertFalse(any(r[0] == 'P' and r[2] == 'RF_SOURCE' for r in rows))

    def test_model_proof_and_optional_preview(self):
        sheet = room(True)
        sheet.line([(0, 0), (2000, 0), (2000, 2000), (0, 2000)], 'ELEVATOR', closed=True)
        sheet.line([(0, 5000), (5000, 5000)], 'KX')
        sheet.rows.append(['P', '0', 'tx', '5000', '5000'])
        write_rows(self.raw, sheet.rows)
        with patch('output.ImageFont.truetype', side_effect=OSError('font')):
            build_reviewed(self.raw, self.path, CFG)
        report = (self.path / '清图报告.txt').read_text('utf-8-sig')
        self.assertIn('预览未生成', report)
        self.assertIn('316.00 ㎡', report)
        self.assertTrue((self.path / '清图.wbq').is_file())
        # Three wall meshes, slab, lift, antenna and one KX spline object.
        proof = self.path / '模型回读.txt'
        proof.write_text('FLOOR 316 60 2\nPASS 7\n')
        verify_max(self.path)
        proof.write_text('FLOOR 316 60 2\nPASS 6\n')
        with self.assertRaisesRegex(RuntimeError, '对象总数'):
            verify_max(self.path)

    def test_geometry_fallback_id(self):
        sheet = room(True)
        sheet.line([(0, 0), (8000, 0), (8000, 2000), (0, 2000)], 'STAIR', closed=True)
        write_rows(self.raw, sheet.rows)
        code = read_approved(self.raw).flights[0].code
        self.assertTrue(code.startswith('LTM-G'))
        sheet.rows[-1][4] = '8000 2000 8000 0 0 0 0 2000'
        write_rows(self.raw, sheet.rows)
        self.assertEqual(code, read_approved(self.raw).flights[0].code)


class Routing(unittest.TestCase):
    def test_audit_only_contenders(self):
        sheet = Sheet()
        count = 8
        for j in range(count):
            x = j * 15000
            sheet.oh(origin=(x, 0))
            sheet.antenna(x + 5000, 4800, f'ANT{j + 1:02}')
            sheet.line([(x, 450), (x, 4700), (x + 5300, 4700)], '通信桥架中心线')
        radio = detect(sheet.rows, CFG)
        area = box(-5000, -5000, count * 15000 + 6000, 8000)
        sources = [(j * 15000 - 2000, 0) for j in range(count)]
        base = [LineString([p, (j * 15000 - 560, 0)]) for j, p in enumerate(sources)]
        cfg = dict(CFG, 桥架建议最大长度=10000)
        with patch('supply.audit', wraps=audit) as check:
            paths = extend(sheet.rows, radio, base, sources, cfg, area)
        self.assertEqual(len(paths), count)
        self.assertLessEqual(check.call_count, count + 1)
        self.assertEqual(audit(radio.symbols, base + paths, sources), (set(range(2 * count)), set()))

    def test_lazy_selection_matches_exhaustive_selection(self):
        rng = random.Random(332)

        def competing(p, q, a, b):
            return (p, q) != (a, b) and (p == a or q == b)

        for _ in range(100):
            # Deterministic mock networks cover invalid rivals, near ties and new conflicts.
            proposals = [(rng.randrange(900, 4500), i, j, (i, j)) for i in range(4) for j in range(4)]
            results = {
                pair: rng.choice([({0}, set()), ({0, 1}, {2}), ({0, 1}, set())]) for *_, pair in proposals
            }
            valid = [r for r in sorted(proposals) if results[r[3]] == ({0, 1}, set())]
            expected = next(
                (
                    pair
                    for cost, p, q, pair in valid
                    if not any(
                        competing(p, q, a, b) and abs(cost - d) < max(120, cost * 0.04)
                        for d, a, b, _ in valid
                    )
                ),
                None,
            )
            with patch('supply.audit', side_effect=lambda syms, wires, src: results[wires[-1]]):
                chosen = first_valid_route(proposals, competing, [], [], [], {0}, set())
            self.assertEqual(chosen[0] if chosen else None, expected)
