"""Stage 02. Only geometry in the selected, edited drawing is authoritative."""
import math
import re
import zlib
from typing import NamedTuple
from cad_data import metadata, read_rows, review_scopes, settings
from collections import Counter,defaultdict
import shapely as g
from layers import DEV
from geometry import merged,contours
from flights import rectangle,default_spans
from output import export

AREAS={'wall_profile':'WALL','column':'COLUMN','dm':'dm','elevator':'ELEVATOR'}
STAIRS={'stair','escalator','lt_landing'}

def is_wire(k):
    return k=='kx' or k.startswith(('kx-','kx_'))

def region(lines,k):
    rings=[]
    opened=[]
    for l in lines:
        if not l.is_closed:
            opened.append(l)
            continue
        p=g.Polygon(l)
        if not p.is_valid:raise ValueError(k+' 存在无效轮廓 '+g.is_valid_reason(p))
        rings.append(p)
    if opened:
        extra,bad=contours(opened,.1)
        if bad or not extra:raise ValueError(k+' 存在未闭合的轮廓，请在 CAD 中闭合。')
        rings+=extra
    if not rings:return g.Polygon()
    # Even/odd nesting retains genuine voids and islands. Ignore duplicate identical loops.
    rings=list({g.normalize(p).wkb:p for p in rings}.values())
    edges=g.MultiLineString([p.exterior for p in rings])
    # Touching inner rings at T junctions may confuse build_area. Rebuild by
    # nesting parity, rejecting real overlaps and retaining the perimeter test.
    if k in AREAS:
        result=g.Polygon()
        tree=g.STRtree(rings)
        groups=defaultdict(list)
        for poly in rings:
            if len(tree.query(poly,predicate='overlaps')):
                raise ValueError(k+' 轮廓相交，请检查后重新保存。')
            groups[len(tree.query(poly,predicate='covered_by'))].append(poly)
        for level in sorted(groups):
            result=g.symmetric_difference(result,g.union_all(groups[level],grid_size=.1),grid_size=.1)
    else:
        result=g.build_area(g.set_precision(edges,.1))
    if not result.is_valid or abs(result.length-edges.length)>max(1,edges.length*1e-5):
        raise ValueError(k+' 轮廓相交或重复，请检查后重新保存。')
    return result

class ApprovedPlan(NamedTuple):
    shapes:dict
    flights:list
    pads:list
    wires:list
    devices:list
    stats:Counter
    warnings:list

def manual_code(row, line):
    """Use the CAD handle where unique, otherwise a canonical footprint identity."""
    prefix = 'LTM' if row[2].lower() == 'stair' else 'FTM'
    # The bridge only supplies the outer handle for children of an INSERT.
    handle = row[9].strip().upper() if len(row) > 9 else ''
    if row[1] == '0' and re.fullmatch('[0-9A-F]+', handle):
        return prefix + '-H' + handle
    key = g.normalize(g.set_precision(g.Polygon(line), .1)).wkb
    return f'{prefix}-G{zlib.crc32(key):08X}'


def read_approved(raw, *, allow_missing_floor=False, connections=None):
    rows=read_rows(raw,reviewed=True)
    from network_check import FeederNetwork, report
    from rf_symbols import Symbol, decode_symbol
    symbols=[];indices=[]
    sources=[]
    shapes=defaultdict(list)
    flights=[];pads=[];devices=[];wires=[];skip=set();stat=Counter();warnings=[]
    for row, review in review_scopes(rows[1:]):
        tag=row[0]
        if tag=='END':break
        if tag in ('OFF','WARN','SKIP'):
            k=row[1].lower()
            if k in AREAS or k in STAIRS or k in DEV or is_wire(k):
                raise ValueError('建模层存在关闭、冻结或无法读取的对象，请先检查 '+' '.join(row))
            continue
        parent,k=row[1],row[2].strip().lower()
        if parent in skip or review is not None:
            if tag=='B':skip.add(row[3])
            stat['未参与建模的审核图元']+=1
            continue
        if tag=='B':
            if k in DEV:
                skip.add(row[3])
                devices.append((k,*map(float,row[5:8]),row[2]+'/'+row[4]))
            continue
        if tag=='P' and k=='rf_source':
            sources.append(tuple(map(float,row[3:5])))
            continue
        if tag=='P' and k in DEV:
            devices.append((k,*map(float,row[3:5]),0,row[2]+'/点'))
            continue
        if tag=='H' and (k in AREAS or k in STAIRS):
            raise ValueError(k+' 使用了填充对象，请将外框和内洞转为闭合多段线。')
        if tag!='C' or not (k in DEV or k in AREAS or k in STAIRS or is_wire(k)):continue
        vals=list(map(float,row[4].split()))
        pts=list(zip(vals[::2],vals[1::2]))
        if row[3]=='1' and pts[0]!=pts[-1]:pts.append(pts[0])
        l=g.LineString(pts)
        if l.length<.01:raise ValueError(f'{k} 出现零长度轮廓，检查起点 {pts[0]}')
        if k in AREAS:shapes[k].append(l)
        elif k in STAIRS:
            if not l.is_ring:raise ValueError(k+' 外框须为无自交的闭合多段线')
            meta=metadata(row)
            if k=='lt_landing':
                if not meta:raise ValueError('折返平台缺少所属梯段编号，请保留原始平台。')
                pads.append((g.Polygon(l),meta['id']))
            else:
                f=rectangle(k.upper(),pts[:-1],meta)
                if not f.code:f.code=manual_code(row,l)
                default_spans(f)
                flights.append(f)
        elif is_wire(k):wires.append(l)
        else:
            if l.is_ring and k in ('gf','oh','tx','dxtx'):
                meta=metadata(row)
                symbols.append(decode_symbol(k,pts,meta))
                indices.append(len(devices))
                if k in ('gf','oh') and not symbols[-1].ports:
                    pt=l.centroid
                    warnings.append(f'{k} 缺少端口数据  X={pt.x:.1f}  Y={pt.y:.1f}，请人工核线。')
            # One marker, point or block per device. No classification by block name or proximity.
            x,y,X,Y=l.bounds
            a=0 if l.is_closed else math.degrees(math.atan2(pts[-1][1]-pts[0][1],pts[-1][0]-pts[0][0]))
            if k in ('gf','oh','dxtx') and l.is_ring and len(pts)==5:
                # First edge of a recognised rectangle is its longitudinal axis.
                a=math.degrees(math.atan2(pts[1][1]-pts[0][1],pts[1][0]-pts[0][0]))
            devices.append((k,(x+X)/2,(y+Y)/2,a,row[2]+'/图元'))
    areas={v:region(shapes[k],k) for k,v in AREAS.items()}
    if areas['WALL'].is_empty or (areas['dm'].is_empty and not allow_missing_floor):
        raise ValueError('缺少 WALL_PROFILE 或 dm 闭合轮廓，请选择审核保存后的底图，或先补齐地面。')
    for key,n in Counter((k,round(x,1),round(y,1)) for k,x,y,_,_ in devices).items():
        if n>1:warnings.append(f'同位置设备 {key[0]} 共 {n} 个，X={key[1]} Y={key[2]}，请核对重复标记。')
    seen=set()
    for wire in wires:
        pos=wire.coords[0]
        tag=g.normalize(g.set_precision(wire,.01)).wkb
        if tag in seen:warnings.append(f'重复 KX  X={pos[0]:.1f} Y={pos[1]:.1f}，请核对是否为并行回路。')
        if wire.is_closed:warnings.append(f'闭合 KX  X={pos[0]:.1f} Y={pos[1]:.1f}，请核对起终点。')
        seen.add(tag)
    ids={f.code for f in flights}
    if len(ids)!=len(flights):raise ValueError('梯段编号重复。新增梯段请绘制新的矩形，避免复制原编号。')
    if any(code not in ids for _,code in pads) or any(f.turn and f.turn not in ids for f in flights):
        raise ValueError('折返楼梯缺少对应梯段，请检查 LT_LANDING 和 STAIR。')
    for kind in ['STAIR','ESCALATOR']:
        areas[kind]=merged([f.area() for f in flights if f.kind==kind])
    # A point, direction line or block carries its insertion position only.
    manual=0
    marked=set(indices)
    for i,(kind,x,y,rotation,origin) in enumerate(devices):
        if i not in marked and kind in ('tx','dxtx'):
            indices.append(i)
            symbols.append(Symbol(kind,g.Point(x,y).buffer(2),(1,0),set(),set()))
            manual+=1
    network = FeederNetwork(symbols, wires)
    drops = network.drops(indices, warnings)
    if connections is not None:connections.update(drops)
    warnings.append(f'天线下弯  {len(drops)} 处，按审核 KX 唯一端点计算。')
    if manual:warnings.append(f'{manual} 个天线没有闭合外框，按标记中心 2 mm 匹配端点。')
    assessment = network.audit(sources) if sources else None
    warnings.extend(report(symbols,wires,sources,assessment=assessment))
    extra=sum(d[0] in ('tx','oh','gf','dxtx') for d in devices)-len(symbols)
    if extra:warnings.append(f'另有 {extra} 个独立点、块或方向线需人工核查接线。')
    return ApprovedPlan(areas,flights,pads,wires,devices,stat,warnings)

def build_reviewed(raw,out,cfg):
    cfg=settings(cfg)
    drops={}
    shapes,flights,pads,cables,placed,stat,warnings=read_approved(raw,connections=drops)
    ids = {f.code for f in flights}
    for code in cfg.get('梯段调整', {}):
        if code in ids or not re.fullmatch(r'(?:LT|FT)M(?:[0-9]+|-[HG][0-9A-F]+)', code):
            continue
        current = []
        for flight in flights:
            if flight.code.startswith(code[:3] + '-'):
                center = flight.area().centroid
                current.append(f'{flight.code} (X={center.x:.1f}, Y={center.y:.1f})')
        if current:
            raise ValueError(f'手绘梯段 {code} 无法安全匹配。请按审核图中心坐标复核新编号 '
                             + '、'.join(sorted(current)) + '，再更改设置.json 中的梯段调整。')
    return export(out,cfg,shapes,cables,placed,stat,warnings,'审核底图 dm',False,
                  flights=flights,pads=pads,drops=drops)
