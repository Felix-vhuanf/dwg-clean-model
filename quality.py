"""Checks shared by the review drawing, preflight and Max export."""
from collections import Counter
from pathlib import Path
import math
import shapely as g
from cad_data import read_rows
from geometry import parts
from layers import DEV

STRUCTURE={'wall_profile','dm','column','stair','escalator','lt_landing','elevator'}
TRACKED=STRUCTURE | set(DEV) | {'kx','rf_source','rv_kx_branch','rv_kx_suggest','rv_kx_route','rv_wire','rv_original',*('rv_'+k for k in DEV)}

def assess(shapes,flights,pads):
    """Only reject invalid geometry. Uncertain design intent stays editable."""
    flags=[]
    floor=shapes['dm']
    if floor.is_empty:
        return ['地面缺失，请先在 dm 绘制闭合外轮廓和预留洞，再使用 02。']
    if not floor.is_valid:raise ValueError('dm 无效 '+g.is_valid_reason(floor))
    islands=parts(floor)
    if len(islands)>1:
        flags.append(f'地面分为 {len(islands)} 块，请核对通道是否连续。')
    voids=g.union_all([shapes['STAIR'],shapes['ESCALATOR'],shapes['ELEVATOR'],*[p for p,_ in pads]],grid_size=.1)
    support=g.union(floor,voids,grid_size=.1).buffer(100)
    g.prepare(support)
    columns=parts(shapes['COLUMN'])
    outside=[p.centroid for p in columns if not support.covers(p.centroid)]
    if outside:
        q=outside[0]
        flags.append(f'地面外有 {len(outside)}/{len(columns)} 个柱心，首处 X={q.x:.1f} Y={q.y:.1f}，检查漏面或室外柱。')
    # A hole can be a shaft or courtyard. Report it instead of silently filling it.
    for island in islands:
        for ring in island.interiors:
            hole=g.Polygon(ring)
            if hole.area>250000 and hole.intersection(voids).area<hole.area*.5:
                pt=hole.representative_point()
                flags.append(f'独立洞口 {hole.area/1e6:.2f} ㎡  X={pt.x:.1f} Y={pt.y:.1f}，核对预留洞或旧梯口。')
    wall=shapes['WALL']
    ratio=wall.difference(support).area/max(1,wall.area)
    if ratio>.05:flags.append(f'地面未覆盖约 {ratio:.0%} 的墙体投影，请检查。')
    if floor.area/max(floor.length,1)<800 and wall.envelope.length>80000:
        flags.append('地面轮廓狭长或碎片过多，请检查开敞区域。')
    # Only use individual rings to test the outer boundary, never fill courtyards in the model.
    shell=g.union_all([g.Polygon(p.exterior) for p in islands]).buffer(2)
    polys=[f.area() for f in flights]
    tree=g.STRtree(polys)
    for i,(f,poly) in enumerate(zip(flights,polys)):
        if shell.intersection(poly).area<.2*poly.area:
            flags.append(f'{f.code} 大部分位于地面外，复核外延通道和梯口。')
        for j in tree.query(poly):
            if j>=i:continue
            ratio=poly.intersection(polys[j]).area/min(poly.area,polys[j].area)
            if ratio>.95:raise ValueError(f'{f.code} 与 {flights[j].code} 梯段几乎完全重叠，请检查重复图元。')
            if ratio>.01:flags.append(f'{f.code} 与 {flights[j].code} 梯段重叠 {ratio:.1%}，请核对。')
    return flags

def _key(layer,mode,values,meta):
    pts=list(zip(values[::2],values[1::2]))
    if mode=='1' and len(pts)>1 and math.dist(pts[0],pts[-1])<.00001:
        pts.pop()
    # Keep vertex order. Reversal changes a stair direction or an RF port.
    return layer.lower(),mode,tuple((round(x,6),round(y,6)) for x,y in pts),meta

def compare_dwg(dat,raw):
    """Check the emitted file itself. Compare multisets, not just counts or bounding boxes."""
    expected=Counter()
    actual=Counter()
    for line in dat.read_text('ascii').splitlines():
        body,_,meta=line.partition('|')
        fields=body.split()
        if fields[0].lower() in TRACKED:
            expected[_key(fields[0],fields[1],list(map(float,fields[2:])),meta)]+=1
    for row in read_rows(raw,reviewed=True)[1:-1]:
        if row[0] not in ('C','P') or row[2].lower() not in TRACKED:continue
        if row[0]=='P':
            actual[_key(row[2],'P',list(map(float,row[3:5])),'')]+=1
        else:
            actual[_key(row[2],row[3],list(map(float,row[4].split())),row[5] if len(row)>5 else '')]+=1
    if expected!=actual:
        diff=(expected-actual)+(actual-expected)
        layers=sorted({k[0] for k in diff})
        raise ValueError('DWG 回读不一致，检查坐标、数量和扩展数据。涉及图层 '+'、'.join(layers))
    return sum(actual.values())

def verify_review(dat,raw):
    from approved import read_approved
    number=compare_dwg(dat,raw)
    drawing=read_approved(raw,allow_missing_floor=True)
    alerts=assess(drawing.shapes,drawing.flights,drawing.pads)
    return f'已回读 {number} 个关键图元，坐标、顺序和扩展数据一致。',alerts

def verify_max(out):
    lines=(out/'模型回读.txt').read_text('utf-8-sig').splitlines()
    if not lines or not lines[-1].startswith('PASS '):
        raise RuntimeError('Max 已写出，但未通过重开检查，请查看模型回读.txt。')
    expected_area,expected_height,wire_count=map(float,(out/'建模校验.txt').read_text('ascii').split())
    proof=next((x.split() for x in lines if x.startswith('FLOOR ')),None)
    if proof is None:raise RuntimeError('缺少地面实测记录。')
    area,height,paths=map(float,proof[1:])
    if not math.isclose(area,expected_area,rel_tol=.0002,abs_tol=.005) or not math.isclose(height,expected_height,abs_tol=.1):
        raise RuntimeError(f'Max 地面与审核图不一致，预期 {expected_area:.3f} ㎡ / {expected_height:g} mm，实测 {area:g} ㎡ / {height:g} mm。')
    if paths!=wire_count:raise RuntimeError(f'Max 馈线路径数异常，预期 {wire_count:g}，实测 {paths:g}。')
