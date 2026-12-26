"""Checks shared by the review drawing, preflight and Max export."""
from collections import Counter
import math
from cad_data import read_rows
from model_data import assess
from layers import DEV

STRUCTURE={'wall_profile','dm','column','stair','escalator','lt_landing','elevator'}
TRACKED=STRUCTURE | set(DEV) | {'kx','rf_source','rv_source','rv_kx_branch','rv_kx_suggest','rv_kx_route','rv_wire','rv_original',*('rv_'+k for k in DEV)}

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
        if fields[0].lower() in TRACKED and fields[1]!='T':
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
    expected = (out/'建模校验.txt').read_text('ascii').split()
    if len(expected) not in (3, 4):
        raise RuntimeError('建模校验数据不完整。')
    expected_area, expected_height, wire_count = map(float, expected[:3])
    # Older preflight files have only the first three numbers.
    if len(expected) == 4:
        result = lines[-1].split()
        if len(result) != 2 or not result[1].isdigit() or int(result[1]) != int(expected[3]):
            raise RuntimeError(f'Max 对象总数与建模清单不一致，预期 {expected[3]}，回读 {lines[-1]}。')
    proof=next((x.split() for x in lines if x.startswith('FLOOR ')),None)
    if proof is None:raise RuntimeError('缺少地面实测记录。')
    area,height,paths=map(float,proof[1:])
    if not math.isclose(area,expected_area,rel_tol=.0002,abs_tol=.005) or not math.isclose(height,expected_height,abs_tol=.1):
        raise RuntimeError(f'Max 地面与审核图不一致，预期 {expected_area:.3f} ㎡ / {expected_height:g} mm，实测 {area:g} ㎡ / {height:g} mm。')
    if paths!=wire_count:raise RuntimeError(f'Max 馈线路径数异常，预期 {wire_count:g}，实测 {paths:g}。')
