"""Model-space classifier and mm geometry. No CAD automation in this module."""
import math, re, csv
from collections import Counter,defaultdict
from pathlib import Path as Path
import numpy as np
import shapely as g
from shapely import LineString,Point,Polygon,box,STRtree
from dataclasses import dataclass, field
from output import export
from cad_data import read_rows, settings

from layers import DEV, layer, short, device
from geometry import parts as parts, merged, contours

from walls import recover_walls,hatched_profiles,wall_model
from outline import ground
from review import ReviewDraft, review_layer, select_source, transport
from radio import detect
from rf_symbols import TRAY, angle, encode_ports, mid
from routing import propose

@dataclass
class Drawing:
    lines: dict = field(default_factory=lambda: defaultdict(list))
    source: list = field(default_factory=list)
    unknown: list = field(default_factory=list)
    kept: list = field(default_factory=list)
    reviewed: dict = field(default_factory=dict)
    devices: list = field(default_factory=list)
    hatches: list = field(default_factory=list)
    labels: list = field(default_factory=list)
    signs: list = field(default_factory=list)
    recovered: set = field(default_factory=set)
    stat: Counter = field(default_factory=Counter)
    warnings: list = field(default_factory=list)


def clean(raw, out, cfg):
    cfg = settings(cfg)
    drawing, draft = Drawing(), ReviewDraft()
    window = box(*cfg['范围毫米']) if cfg['范围毫米'] else None
    rows = select_source(read_rows(raw), cfg, window, draft, drawing.stat)
    if rows[0][1] != 'Millimeters':
        drawing.warnings.append('原图未标单位，按毫米处理。')
    radio = detect(rows, cfg, window)
    classify_rows(rows, out, cfg, window, radio, drawing, draft)
    shapes, extent, mode, guess = structure(cfg, window, drawing, draft)
    cables, devices = communications(rows, cfg, window, radio, drawing, draft, extent, shapes['dm'])
    write_audit(out, cfg, drawing, radio, cables, devices)
    return export(out, cfg, shapes, cables, devices, drawing.stat, drawing.warnings,
                  mode, guess, draft=draft, flights=draft.flights)


def classify_rows(rows, out, cfg, window, radio, drawing, draft):
    audit = Counter()
    stat, warnings = drawing.stat, drawing.warnings
    source, unknown, reviewed = drawing.source, drawing.unknown, drawing.reviewed
    dev, hatches, lines = drawing.devices, drawing.hatches, drawing.lines
    review, texts, labels = draft.curves, draft.texts, drawing.labels
    lm, bm = cfg['图层映射'], cfg['块名映射']
    normalized = any(x[0]=='C' and short(x[2])=='wall_profile' for x in rows)
    block_review, names, inherited = {}, {}, {}
    extras = {n.lower() for n in cfg.get('额外审核图层', [])}
    direction_blocks=defaultdict(list)
    for i,row in enumerate(rows):
        if row[0]=='C' and row[1]!='0':direction_blocks[row[1]].append((i,row))
    mixed={layername for _,layername,color in radio.styles}
    for num,row in enumerate(rows[1:-1],1):
        if num in radio.hidden:continue
        kind=row[0]
        if kind=='WARN' and len(row)>3 and row[3].endswith(' len=0'):
            stat['忽略零长线']+=1
            continue
        if kind in ['WARN','OFF','SKIP']:
            audit[row[1],kind,' '.join(row[2:])]+=1
            stat[kind]+=1
            continue
        par,ln=row[1:3]
        forced=inherited.get(par)
        cat=forced or lm.get(ln.lower(),layer(ln))
        rv=block_review.get(par) or review_layer(ln)
        if normalized and ln.upper() in ('STAIR','ESCALATOR','ELEVATOR'):rv=''
        if ln.lower() in extras and not rv:rv='RV_MISC'
        if ln.lower() in mixed and ln.lower() not in lm and kind in ('C','T') and cat not in ('KX',*DEV):
            rv='RV_OTHER'
        if cat=='KX' and TRAY.search(ln) and ln.lower() not in lm:
            rv='RV_TRAY';cat='-'
        if cat=='KX' and ln.lower()!='kx' and ln.lower() not in lm and not forced:
            rv='RV_WIRE';cat='-'
        if num in radio.refs and cat not in ('WALL','profile','dm','COLUMN','STAIR','ESCALATOR','ELEVATOR'):
            rv=radio.refs[num];cat='-'
        if kind=='P':
            if cat in DEV:dev.append((cat,*map(float,row[3:5]),0,ln+'/点'))
            continue
        if kind=='B':
            n,name=row[3:5]
            names[n]=name
            mark=review_layer(name) or rv
            if mark:block_review[n]=mark
            cat2=bm.get(name.lower()) or lm.get(ln.lower()) or ''
            if not cat2 and (device(name) or cat in DEV):
                block_review[n]='RV_DEV'
                if device(name) and len(direction_blocks[n])==1 and review_layer(ln) in ('RV_COM','RV_DEV'):
                    idx,edge=direction_blocks[n][0]
                    coords=np.fromstring(edge[4],sep=' ')
                    if idx not in radio.refs and idx not in radio.hidden and len(coords)==4 and abs(math.dist(coords[:2],coords[2:])-200)<.1:
                        cat2=device(name)
            if forced=='-' or re.search('图例|legend|半径|覆盖范围',ln+name,re.I):cat2='-'
            if not cat2 and re.search('^_fzh$|^结构柱$|^方柱$',short(name)):cat2='COLUMN'
            if mark in ('RV_COM','RV_TRAY','RV_DEV') and not cat2 and name.lower() not in bm and ln.lower() not in lm:
                inherited[n]='-'
            if not cat2 and mark in ('RV_EL','RV_ESC','RV_ST') and review_layer(name):
                cat2={'RV_EL':'ELEVATOR','RV_ESC':'ESCALATOR','RV_ST':'STAIR'}[mark]
            if cat2 in DEV:
                block_review[n]='RV_DEV'
                dev.append((cat2,*map(float,row[5:]),ln+'/'+name))
                inherited[n]='-'
            elif cat2 or forced:inherited[n]=cat2 or forced
            audit[ln,'块 '+name,cat2 or '展开']+=1
            continue
        if kind=='T':
            x,y,h,a=map(float,row[3:7]);txt=row[7]
            if window is not None and not window.covers(Point(x,y)):continue
            if txt.strip() in ('上','下') and ln.lower() not in ('rv_st','rv_esc'):drawing.signs.append((Point(x,y),txt.strip()))
            tag=radio.labels.get(num) or rv or review_layer(txt)
            if tag:texts.append((tag,x,y,h,a,txt,ln))
            if review_layer(txt)=='RV_EL' and not ln.lower().startswith('rv_'):labels.append(Point(x,y))
            continue
        if kind=='H':
            if cat=='COLUMN' or (ln.lower() not in lm and short(ln)=='pub_hatch' and not forced):
                x,y,X,Y=map(float,row[3:])
                if 300<=min(X-x,Y-y) and max(X-x,Y-y)<=3000 and max(X-x,Y-y)<=2*min(X-x,Y-y):
                    hatches.append((cat,box(x,y,X,Y)))
            audit[ln,'填充','按柱尺寸筛选' if cat=='COLUMN' or short(ln)=='pub_hatch' else '-']+=1
            continue
        audit[ln,'线',cat]+=1
        possible=not ln.lower().startswith('rv_') and par=='0' and not forced and ln.lower() not in lm and cat in ('-','zero') and not re.search('图框|标注|轴|门|窗|楼梯|家具|尺寸|填充|风管|消防|排水|图例|dim|text|axis|hatch|door|window|furn|duct|title|legend',ln,re.I)
        if rv and ln.lower() not in lm:possible=False
        if rv in ('RV_COM','RV_TRAY','RV_DEV') and not forced and ln.lower() not in lm and cat in ('WALL','COLUMN','dm','zero'):
            cat='-'
        if cat=='-' and not possible and not rv:continue
        pts=np.fromstring(row[4],sep=' ').reshape(-1,2)
        if len(pts)<2 or not np.isfinite(pts).all():continue
        if row[3]=='1' and math.dist(pts[0],pts[-1])>.01:pts=np.vstack([pts,pts[0]])
        exact=LineString(pts)
        # All recognised symbols and KX joints use the same 0.1 mm drafting grid.
        if rv=='RV_PORT':exact=g.set_precision(exact,.1)
        if rv and exact.length>.0005 and (window is None or window.covers(exact)):
            if cat!='KX' and not (not forced and short(ln) in DEV and len(pts)==2 and abs(exact.length-200)<.1):
                review.append((rv,exact,ln,names.get(par,'')))
                reviewed[id(exact)]=rv
        l=g.set_precision(exact,.1)
        if l.is_empty or l.length<1:continue
        if window is not None and not window.covers(l):continue
        if rv and id(exact) in reviewed:reviewed[id(l)]=reviewed.pop(id(exact))
        source.append((ln,par,cat,l))
        if possible:unknown.append(l)
        if cat=='-':continue
        lines[cat].append(l)
    with (out/'图层与块名.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['原图层','类型或块名','初筛去向','数量'])
        for key,v in sorted(audit.items()):w.writerow([*["'"+x if x.startswith(('=','+','-','@')) else x for x in key],v])
    if stat['WARN']:warnings.append('解析异常或外部参照 %s 项，请对照原图复核。'%stat['WARN'])


def structure(cfg, window, drawing, draft):
    lines, unknown, kept = drawing.lines, drawing.unknown, drawing.kept
    stat, warnings = drawing.stat, drawing.warnings
    review, texts = draft.curves, draft.texts
    source, reviewed = drawing.source, drawing.reviewed
    hatches = drawing.hatches
    guess=not (lines['WALL'] or lines['profile'])
    if guess:warnings.append('高风险：无专用墙层，仅推测 0 层常用厚度双线。需人工复核，禁止直接批量出模。')
    extra=list(recover_walls(lines['WALL'],unknown)) if cfg.get('跨层补墙',True) else []
    extra_ids=drawing.recovered=set(map(id,extra))
    if extra:
        lines['WALL'].extend(extra)
        lines['zero']=[l for l in lines['zero'] if id(l) not in extra_ids]
        stat['跨图层补墙']=len(extra)
        warnings.append('跨层补墙 %d 条，请在逐线归层.csv 内筛选跨层配对。'%len(extra))
    exactwalls=[];skipwall=set()
    wall_groups=defaultdict(list)
    for ln,par,cat,l in source:
        if cat=='WALL':wall_groups[ln].append(l)
    for name,group in wall_groups.items():
        profiles,skip=hatched_profiles(group)
        if not profiles:continue
        exactwalls.extend(profiles);skipwall.update(skip)
        for l in group:
            if id(l) in skip:
                review.append(('RV_HATCH',l,name,'封闭墙及内部填充参考'))
                reviewed[id(l)]='RV_HATCH'
    if exactwalls:
        mask=merged(exactwalls).buffer(1)
        for l in lines['WALL']:
            if id(l) not in skipwall and mask.covers(l):
                skipwall.add(id(l))
                review.append(('RV_HATCH',l,'WALL','墙内重叠参考'))
                reviewed[id(l)]='RV_HATCH'
    walls=wall_model([l for l in lines['zero' if guess else 'WALL'] if id(l) not in skipwall],cfg,stat,guess,kept)
    if exactwalls:
        stat['填充墙轮廓']=len(exactwalls)
        walls=merged([walls,*exactwalls])
    if lines['profile']:
        rings,dangles=contours([l for l in lines['profile'] if not l.is_ring],.2)
        rings.extend(Polygon(l) for l in lines['profile'] if l.is_ring)
        if dangles: warnings.append('现有 WALL_PROFILE 包含未闭合轮廓，请检查。')
        shell=Polygon()
        for pg in sorted(rings,key=lambda p:-p.area):shell=g.symmetric_difference(shell,pg,grid_size=.1)
        walls=merged([walls,shell])
    if walls.is_empty:raise ValueError('未找到可用墙，请查看图层与块名.csv 并在设置中映射 WALL')
    extent=walls.envelope.buffer(8000,join_style=2)
    if walls.envelope.length>2000000:raise ValueError('范围过大，请在设置中指定单层范围毫米，排除多图及远处图例。')
    cp,dangles=contours(lines['COLUMN'],5)
    cols=[p for p in cp if extent.covers(p) and p.area>9999 and max(p.envelope.exterior.length/4,0)<=3000 and max(p.bounds[2]-p.bounds[0],p.bounds[3]-p.bounds[1])<=3000]
    for cat,p in hatches:
        if not extent.covers(p) or (window is not None and not window.covers(p)):continue
        if any(q.intersects(p) for q in cols):continue
        if cat!='COLUMN' and lines['COLUMN']:continue
        cols.append(p);stat['填充推测柱']+=1
    if stat['填充推测柱']:warnings.append('含填充外框推测柱，请确认尺寸与数量。')
    stat['柱层未成环线段']=dangles
    columns=merged(cols)
    floor,mode=ground(lines['dm'],walls,columns,cfg,warnings,review)
    if floor.is_empty:
        guess=True
        x,y,X,Y=walls.bounds
        texts.append(('RV_CHECK',x,Y+600,300,0,'请先补齐 dm 地面轮廓与洞口','dm'))

    center = (floor if not floor.is_empty else walls).centroid.coords[0]
    vertical = transport(lines, drawing.labels, extent, cfg, stat, warnings,
                         center=center, signs=drawing.signs, flights=draft.flights)
    shapes = dict(WALL=walls, COLUMN=columns, dm=floor, **vertical)
    return shapes, extent, mode, guess


def communications(rows, cfg, window, radio, drawing, draft, extent, floor):
    lm, dev, lines = cfg['图层映射'], drawing.devices, drawing.lines
    source, reviewed, extra_ids = drawing.source, drawing.reviewed, drawing.recovered
    stat, warnings = drawing.stat, drawing.warnings
    review, texts = draft.curves, draft.texts
    for ln,par,cat,l in source:
        if cat in DEV:
            d=cat
            if (short(ln)==d or lm.get(ln.lower())==d) and len(l.coords)==2 and abs(l.length-200)<.1:
                (x,y),(u,v)=l.coords
                dev.append((d,(x+u)/2,(y+v)/2,math.degrees(math.atan2(v-y,u-x)),'设备方向线'))
    draft.sources = tuple(tuple(map(float, row[3:5])) for row in rows if row[0]=='P'
                          and row[2].upper()=='RF_SOURCE'
                          and (window is None or window.covers(Point(*map(float, row[3:5])))))
    confirmed = []
    for sym in radio.symbols:
        u,v=mid(sym.loop)
        key=(sym.kind,u,v)
        manual = bool(sym.border & radio.confirmed)
        meta = encode_ports(sym)
        if manual:
            meta = dict(meta or {}, confirmed=True)
        draft.markers[key] = (sym.marker(), meta)
        # Manual marks win over nearby inferred geometry and direction lines.
        dest = confirmed if manual else dev
        dest.append((*key, angle(sym.axis), '符号外框 '+sym.label))
    draft.gaps = radio.gaps
    draft.pins=[pt for sym in radio.symbols for pt,axis,role in sym.ports
                       if pt not in radio.linked_pins and role!='支路口']
    for l in radio.adjusted:
        review.append(('RV_KX_ORIG',l,'KX','端口修正前'))
    if radio.cables:
        pinned=Counter(radio.linked_pins.values())
        warnings.append('通信端口  贯通口 %d  支路口 %d  分配口 %d  待核线端 %d'%(
            pinned['贯通口'],pinned['支路口'],pinned['分配口'],len(radio.gaps)))
    placed=[]
    for d,x,y,ang,src in [*confirmed, *dev]:
        pt=Point(x,y)
        if d not in cfg['保留设备'] or not extent.covers(pt) or (window is not None and not window.covers(pt)):
            stat['范围外或未启用设备']+=1;continue
        if any(d==k and math.hypot(x-u,y-v)<5 for k,u,v,_,_ in placed):stat['重叠设备']+=1;continue
        placed.append((d,x,y,ang,src));stat[d]+=1
    if not placed and cfg['保留设备']:warnings.append('通信复核  未匹配目标器件，请查看块名映射。')
    # Confirmed wires and review-only routing are separate.
    cables = [l for l in lines['KX'] if not l.is_closed] if cfg['保留馈线'] else []
    # Coincident circuits still have distinct endpoints. Keep every occurrence.
    duplicates = len(cables) - len({g.normalize(l).wkb for l in cables})
    if duplicates:
        warnings.append(f'通信复核  另有 {duplicates} 条重合 KX，已保留，请区分重线和并行回路。')
    if radio.symbols and cfg['保留馈线']:
        for inferred in radio.cables:
            review.append(('RV_WIRE',inferred,'识别馈线','审核后改至 KX'))
        missing=[]
        for sym in radio.missing:
            if sym.label and not any(sym.loop.distance(Point(l.coords[j]))<30 for l in cables for j in (0,-1)):
                missing.append(sym.label)
        if missing:
            texts[:]=[('RV_LINK' if k=='RV_ANT' and txt in missing else k,u,v,h,a,txt,src)
                   for k,u,v,h,a,txt,src in texts]
            warnings.append('通信复核  未找到明确馈线的编号（RV_LINK）  '+'、'.join(sorted(missing)))
        warnings.append('通信识别  '+'  '.join('%s %d'%(k,n) for k,n in sorted(Counter(d[0] for d in placed).items()))+'  KX 路径 %d'%len(cables))
    propose(rows, radio, [*cables, *radio.cables], extent, window, cfg, draft, warnings)
    for ln,par,cat,l in source:
        if cat=='KX' and l.is_closed:
            review.append(('RV_COM',l,ln,'闭合线路'));reviewed[id(l)]='RV_COM'
    if placed:
        near=STRtree([Point(u,v) for d,u,v,a,s in placed])
        for ln,par,cat,l in source:
            if cat=='zero' and id(l) not in extra_ids and id(l) not in reviewed and len(near.query(l,predicate='dwithin',distance=500)):
                review.append(('RV_COM',l,ln,'设备附近的零层线'));reviewed[id(l)]='RV_COM'
    for layername,qty in Counter(k for k,*_ in review).items():stat[layername+' 审核线']=qty
    stat['审核文字']=len(texts)
    if review or texts:warnings.append('RV_ 图层仅用于人工审核，保留原符号与标注。候选补线在 RV_KX_SUGGEST、RV_KX_ROUTE、RV_KX_BRANCH，审核后改层。')
    if not cables and cfg['保留馈线']:warnings.append('没有确认的 KX 路径。需要建模的线请在 CAD 中移到 KX 层。')
    if stat['超长墙线']:warnings.append('超过长度上限的孤线已排除，仅保留高重叠、厚度合规的双长墙。')
    if cables:
        wire=STRtree(cables)
        far=sum(not len(wire.query(Point(u,v),predicate='dwithin',distance=1500)) for d,u,v,_,_ in placed if d in ('tx','dxtx'))
        if far:warnings.append('%d 个天线距离馈线超过 1500 mm，未自动跨接。'%far)
    floor_margin=floor.buffer(250)
    if any(not floor_margin.covers(Point(u,v)) for d,u,v,_,_ in placed):
        warnings.append('部分设备点位在地面范围外，请核对外延通道、图例和地面边界。')
    if stat['柱层未成环线段']:warnings.append('柱层存在未成环线段，未强行生成柱。')
    return cables, placed


def write_audit(out, cfg, drawing, radio, cables, placed):
    kept, source = drawing.kept, drawing.source
    reviewed, extra_ids = drawing.reviewed, drawing.recovered
    def key(l):return g.normalize(l).wkb
    keys={key(l) for l in kept}
    wires={key(l) for l in cables}
    with (out/'逐线归层.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['源图层','块序号','起点X','起点Y','终点X','终点Y','归层或候选','依据'])
        for ln,par,cat,l in source:
            k=key(l)
            target='排除';reason='未满足规则'
            if id(l) in extra_ids:target,reason='WALL','跨层配对'
            elif k in wires and cat=='KX':target,reason='KX','线路识别'
            elif cat in ('zero','WALL') and (k in keys or any(key(LineString([a,b])) in keys for a,b in zip(l.coords,list(l.coords)[1:]))):target,reason='WALL','墙线参与计算'
            elif id(l) in reviewed:target,reason=reviewed[id(l)],'原线审核，建模轮廓另计'
            elif cat in ('dm','STAIR','COLUMN','profile',*DEV):target,reason=cat,'轮廓或符号候选，最终以输出清单为准'
            w.writerow([("'"+ln if ln.startswith(('=','+','-','@')) else ln),par,*l.coords[0],*l.coords[-1],target,reason])
    if cfg.get('_trace'):
        from rf_score import log
        for entry in radio.records:
            if entry['state'] in ('自动','人工确认') and not any(d==entry['kind'] and math.dist((x,y),entry['xy'])<5 for d,x,y,a,desc in placed):
                entry['state']='范围外或未输出'
        for d,x,y,a,desc in placed:
            if not desc.startswith('符号外框'):
                radio.records.append(dict(state='原图标记或显式映射',kind=d,xy=[x,y],source=desc))
        for wire in radio.cables:
            radio.records.append(dict(state='审核',kind='kx',layer='RV_WIRE',path=list(wire.coords),
                                     support=['端点接触与同图笔型'],against=['未经人工确认']))
        for wire in cables:
            radio.records.append(dict(state='原图或明确映射',kind='kx',layer='KX',path=list(wire.coords)))
        log(cfg['_trace'],radio.records)
